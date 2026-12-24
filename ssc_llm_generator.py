"""
Resilient Gemini API generator for SSC CGL 4-option (A-D) MCQs + live RSS grounding.
Mirrors Skill Radar's fallback chain:
- primary model -> fallback model -> dynamic /v1beta/models discovery
- exponential backoff on HTTP 429 / 503
- strict JSON validation matching Telegram sendPoll character limits
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional


def _make_id(stem: str) -> str:
    return hashlib.sha256(stem.strip().lower().encode("utf-8")).hexdigest()[:12]


def _truncate(text: str, limit: int) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def fetch_rss_headlines(rss_feeds: List[Dict]) -> List[str]:
    """Fetch recent Indian national/PIB/sports headlines using stdlib only."""
    headlines: List[str] = []
    for feed in rss_feeds:
        url = feed.get("url", "")
        name = feed.get("name", "RSS")
        max_items = int(feed.get("max_items", 5))
        if not url:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 SSC-CGL-Radar/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read()
            root = ET.fromstring(data)
            items = root.findall(".//item")[:max_items]
            for item in items:
                title_el = item.find("title")
                if title_el is not None and title_el.text:
                    headlines.append(f"[{name}] {title_el.text.strip()}")
        except Exception as exc:
            print(f"[RSS WARN] Could not fetch {name}: {exc}")
    return headlines


def _discover_flash_model(api_key: str) -> Optional[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for m in payload.get("models", []):
            name = m.get("name", "").replace("models/", "")
            methods = m.get("supportedGenerationMethods", [])
            if "generateContent" in methods and "flash" in name and "vision" not in name:
                return name
    except Exception:
        return None
    return None


def _call_gemini_json(
    prompt: str,
    api_key: str,
    gemini_cfg: Dict,
) -> List[Dict]:
    primary = gemini_cfg.get("primary_model", "gemini-flash-latest")
    fallback = gemini_cfg.get("fallback_model", "gemini-flash-lite-latest")
    max_retries = int(gemini_cfg.get("max_retries", 3))
    backoff = int(gemini_cfg.get("retry_backoff_seconds", 5))
    temperature = float(gemini_cfg.get("temperature", 0.4))

    models = [primary, fallback]
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")

    last_error = None
    for idx, model in enumerate(models):
        for attempt in range(max_retries):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                text = (
                    raw.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "[]")
                )
                parsed = json.loads(text)
                if isinstance(parsed, dict) and "questions" in parsed:
                    parsed = parsed["questions"]
                if isinstance(parsed, list):
                    return parsed
            except urllib.error.HTTPError as e:
                last_error = f"HTTP {e.code} on {model}: {e.reason}"
                if e.code in (429, 500, 503):
                    print(f"[GEMINI WARN] HTTP {e.code} on {model} (attempt {attempt + 1}/{max_retries})", flush=True)
                    if attempt + 1 < max_retries:
                        time.sleep(backoff * (attempt + 1))
                    continue
                if e.code == 404 and idx == len(models) - 1:
                    discovered = _discover_flash_model(api_key)
                    if discovered and discovered not in models:
                        models.append(discovered)
                break
            except Exception as e:
                last_error = f"{model} error: {e}"
                time.sleep(backoff)
    raise RuntimeError(f"Gemini generation failed after fallbacks: {last_error}")


def _validate_items(
    raw_items: List[Dict],
    subject_key: str,
    telegram_cfg: Dict,
    seen_ids: set,
) -> List[Dict]:
    max_q = int(telegram_cfg.get("max_question_chars", 295))
    max_opt = int(telegram_cfg.get("max_option_chars", 98))
    max_exp = int(telegram_cfg.get("max_explanation_chars", 195))

    valid: List[Dict] = []
    for item in raw_items:
        q = item.get("question", "")
        opts = item.get("options", [])
        ans_idx = item.get("correct_option_id")
        exp = item.get("explanation", "")
        subtopic = item.get("subtopic", subject_key)

        if not q or not isinstance(opts, list) or len(opts) != 4:
            continue
        if not isinstance(ans_idx, int) or ans_idx not in (0, 1, 2, 3):
            continue

        q_clean = _truncate(q, max_q)
        qid = _make_id(q_clean)
        if qid in seen_ids:
            continue
        seen_ids.add(qid)

        valid.append(
            {
                "id": qid,
                "subject": subject_key,
                "subtopic": str(subtopic)[:40],
                "question": q_clean,
                "options": [_truncate(o, max_opt) for o in opts],
                "correct_option_id": ans_idx,
                "explanation": _truncate(exp, max_exp),
                "image_path": None,
                "source": "gemini_rss" if subject_key == "general_awareness" else "gemini",
            }
        )
    return valid


def _build_prompt(
    subject_key: str,
    topic_focus: str,
    difficulty: str,
    batch_count: int,
    headlines: Optional[List[str]] = None,
) -> str:
    news_block = ""
    if headlines:
        joined = "\n".join(f"- {h}" for h in headlines[:15])
        news_block = (
            "\n\nGrounding Current Affairs Headlines (use ~25% of questions from these; "
            "keep ~75% high-yield Static GK & NCERT Science):\n" + joined
        )

    subject_instructions = {
        "english_ssc": (
            "Focus strictly on SSC CGL English pillars: Idioms & Phrases, One-Word Substitution, "
            "Active/Passive Voice, Direct/Indirect Narration, Error Spotting, Synonyms/Antonyms, Spelling Check."
        ),
        "general_awareness": (
            "Follow SSC CGL GA mix: 75% Static GK / Polity Articles / History / Geography / NCERT Science "
            "and 25% recent Indian Current Affairs strictly grounded in the headlines provided."
        ),
        "computer_tier2": (
            "Focus on SSC CGL Tier 2 Computer Knowledge: CPU/Memory, Networking/Protocols, Cyber Security, "
            "MS Word/Excel formulas & shortcuts, Email/Internet basics."
        ),
        "quant_maths": (
            "Generate clean SSC CGL Arithmetic word problems (Percentages, Ratio, Time-Speed-Distance, Average, "
            "Mixtures) with exact double-checked arithmetic and 4 unique numeric options."
        ),
        "reasoning_gi": (
            "Generate SSC CGL Verbal Reasoning MCQs: Analogy, Odd-One-Out, Number/Letter Series, "
            "Coding-Decoding, Blood Relations, Syllogisms."
        ),
    }.get(subject_key, "Generate SSC CGL Tier 1/Tier 2 standard MCQs.")

    return f"""You are an expert SSC CGL exam paper setter.
Generate exactly {batch_count} original, non-repetitive 4-option MCQs.

Subject: {subject_key}
Date Topic Focus: {topic_focus}
Difficulty Phase: {difficulty}
Instructions: {subject_instructions}{news_block}

STRICT OUTPUT FORMAT (JSON array only, no markdown fences):
[
  {{
    "subtopic": "Short subtopic name",
    "question": "Clear exam-style question (max 270 chars)",
    "options": ["Option A", "Option B", "Option C", "Option D"],
    "correct_option_id": 0,
    "explanation": "Concise shortcut trick or fact (max 185 chars)"
  }}
]
Rules:
- Exactly 4 options per question; do NOT prefix options with 'A)', 'B)', etc.
- `correct_option_id` must be an integer 0, 1, 2, or 3.
- Zero ambiguity; one indisputably correct answer per question.
"""


def generate_llm_questions(
    subject_key: str,
    topic_focus: str,
    difficulty: str,
    count: int,
    config: Dict,
    seen_ids: set,
    headlines: Optional[List[str]] = None,
) -> List[Dict]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise EnvironmentError("Missing GEMINI_API_KEY environment variable.")

    gemini_cfg = config.get("gemini", {})
    telegram_cfg = config.get("telegram", {})
    chunk_size = int(gemini_cfg.get("chunk_size", 10))

    collected: List[Dict] = []
    max_rounds = (count // max(chunk_size, 1)) + 3
    rounds = 0
    while len(collected) < count and rounds < max_rounds:
        rounds += 1
        needed = min(chunk_size, count - len(collected))
        prompt = _build_prompt(subject_key, topic_focus, difficulty, needed, headlines=headlines)
        raw = _call_gemini_json(prompt, api_key, gemini_cfg)
        collected.extend(_validate_items(raw, subject_key, telegram_cfg, seen_ids))
    return collected[:count]
