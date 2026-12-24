"""
Main orchestrator for SSC CGL Prep Radar.
Runs via GitHub Actions cron (IST slots) or manual workflow_dispatch.

Examples:
  python main.py --slot pilot --dry-run
  python main.py --slot morning
  python main.py --slot midday --count 20
  python main.py --slot evening
  python main.py --slot sunday
  python main.py --slot deep_dive
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from typing import Dict, List
from zoneinfo import ZoneInfo

from mock_exporter import export_mock_for_pages
from nonverbal_engine import generate_nonverbal_questions
from quant_advance_engine import generate_verified_quant_questions
from ssc_llm_generator import fetch_rss_headlines, generate_llm_questions
from telegram_publisher import TelegramPublisher


def _load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_json(path: str, payload) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def _get_phase_difficulty(syllabus: Dict, target_date: dt.date) -> tuple[str, int]:
    start_str = syllabus.get("start_date", target_date.isoformat())
    start_dt = dt.date.fromisoformat(start_str)
    day_num = max(1, (target_date - start_dt).days + 1)
    for phase in syllabus.get("phases", []):
        lo, hi = phase.get("day_range", [1, 90])
        if lo <= day_num <= hi:
            return f"Day {day_num} — {phase['name']} ({phase['difficulty']})", day_num
    return f"Day {day_num} — Tier 2 Revision", day_num


def _get_topic_focus(syllabus: Dict, target_date: dt.date, topic_key: str) -> str:
    date_str = target_date.isoformat()
    exact = syllabus.get("exact_dates", {}).get(date_str, {})
    if topic_key in exact:
        return exact[topic_key]
    weekday = target_date.strftime("%A")
    defaults = syllabus.get("weekday_defaults", {}).get(weekday, {})
    return defaults.get(topic_key, f"SSC CGL Mixed Practice ({topic_key})")


def _resolve_tasks(config: Dict, slot: str, target_date: dt.date, count_override: int | None, topic_override: str | None = None) -> List[Dict]:
    weekday = target_date.strftime("%A")
    mode = config.get("delivery_mode", "balanced")

    if slot == "pilot":
        return [
            {"topic_key": "quant_maths", "count": 5, "source": "quant_hybrid"},
            {"topic_key": "reasoning_gi", "count": 5, "source": "reasoning_hybrid"},
        ]

    if slot == "on_demand":
        source_map = {
            "quant_maths": ("quant_hybrid", 20),
            "reasoning_gi": ("reasoning_hybrid", 20),
            "english_ssc": ("llm", 20),
            "general_awareness": ("llm_plus_rss", 20),
            "computer_tier2": ("llm", 15),
            "mocks_and_revision": ("sunday_mixed", 60),
        }
        t_key = topic_override if topic_override in source_map else "mocks_and_revision"
        src_kind, default_cnt = source_map[t_key]
        return [{"topic_key": t_key, "count": count_override or default_cnt, "source": src_kind}]

    # Guard: in deep_dive mode, only fire once/day (morning cron, sunday, or explicit deep_dive)
    if mode == "deep_dive" and slot in ("midday", "evening"):
        print(f"[SSC RADAR] Skipping slot='{slot}' because delivery_mode='deep_dive' runs once daily.")
        return []

    if slot == "deep_dive" or (mode == "deep_dive" and slot in ("morning", "sunday")):
        task = dict(
            config.get("deep_dive_rotation", {}).get(
                weekday,
                {"topic_key": "quant_maths", "count": 50, "source": "quant_hybrid"},
            )
        )
        if count_override:
            task["count"] = count_override
        return [task]

    balanced = config.get("balanced_schedule", {})
    if slot == "morning":
        tasks = [dict(t) for t in balanced.get("morning", [])]
    elif slot == "midday":
        mid = balanced.get("midday", {})
        if weekday in ("Monday", "Wednesday", "Friday"):
            tasks = [dict(t) for t in mid.get("mon_wed_fri", [])]
        else:
            tasks = [dict(t) for t in mid.get("tue_thu_sat", [])]
    elif slot == "evening":
        tasks = [dict(t) for t in balanced.get("evening", [])]
    elif slot == "sunday":
        tasks = [dict(t) for t in balanced.get("sunday", [])]
    else:
        raise ValueError(f"Unknown slot: {slot}")

    if count_override and tasks:
        tasks[0]["count"] = count_override
    return tasks


def _sunday_blueprint(total_count: int, day_num: int) -> Dict[str, int]:
    """Return balanced Tier 1 (Days 1-60) or Tier 2 (Days 61-90) Sunday question counts."""
    if day_num >= 61:
        # Tier 2 ratio: 25% Quant, 25% Reasoning, 25% English, 17% GA, 8% Computer
        weights = [
            ("quant_maths", 0.25),
            ("reasoning_gi", 0.25),
            ("english_ssc", 0.25),
            ("general_awareness", 0.17),
            ("computer_tier2", 0.08),
        ]
    else:
        # Tier 1 ratio: 25% Quant, 25% Reasoning, 25% English, 25% GA
        weights = [
            ("quant_maths", 0.25),
            ("reasoning_gi", 0.25),
            ("english_ssc", 0.25),
            ("general_awareness", 0.25),
        ]

    alloc = {k: int(round(total_count * w)) for k, w in weights}
    diff = total_count - sum(alloc.values())
    if diff != 0:
        alloc["quant_maths"] = max(1, alloc["quant_maths"] + diff)
    return alloc


def _build_questions_for_task(
    task: Dict,
    config: Dict,
    syllabus: Dict,
    target_date: dt.date,
    difficulty: str,
    day_num: int,
    seen_ids: set,
    dry_run: bool,
) -> List[Dict]:
    topic_key = task["topic_key"]
    count = int(task["count"])
    source = task["source"]
    output_dir = config.get("output_dir", "generated_assets")
    topic_focus = _get_topic_focus(syllabus, target_date, topic_key)
    has_gemini = bool(os.environ.get("GEMINI_API_KEY", "").strip())

    if source == "quant_hybrid":
        py_count = count if (dry_run and not has_gemini) else max(1, count // 2)
        qs = generate_verified_quant_questions(py_count, output_dir=output_dir, seen_ids=seen_ids)
        remaining = count - len(qs)
        if remaining > 0 and has_gemini:
            qs.extend(generate_llm_questions("quant_maths", topic_focus, difficulty, remaining, config, seen_ids))
        return qs

    if source == "reasoning_hybrid":
        nv_count = min(count, 5) if has_gemini else count
        qs = generate_nonverbal_questions(nv_count, output_dir=output_dir, seen_ids=seen_ids)
        remaining = count - len(qs)
        if remaining > 0 and has_gemini:
            qs.extend(generate_llm_questions("reasoning_gi", topic_focus, difficulty, remaining, config, seen_ids))
        return qs

    if source == "sunday_mixed":
        alloc = _sunday_blueprint(count, day_num)
        qs: List[Dict] = []

        # 1. Quant (half Python-verified + half LLM Arithmetic/Advance)
        q_total = alloc.get("quant_maths", 0)
        q_py = q_total if not has_gemini else max(1, q_total // 2)
        q_items = generate_verified_quant_questions(q_py, output_dir=output_dir, seen_ids=seen_ids)
        qs.extend(q_items)
        if has_gemini and q_total - len(q_items) > 0:
            qs.extend(
                generate_llm_questions(
                    "quant_maths",
                    _get_topic_focus(syllabus, target_date, "quant_maths"),
                    difficulty,
                    q_total - len(q_items),
                    config,
                    seen_ids,
                )
            )

        # 2. Reasoning (4 Visual Python + rest Verbal LLM)
        r_total = alloc.get("reasoning_gi", 0)
        r_nv = min(r_total, 4) if has_gemini else r_total
        r_items = generate_nonverbal_questions(r_nv, output_dir=output_dir, seen_ids=seen_ids)
        qs.extend(r_items)
        if has_gemini and r_total - len(r_items) > 0:
            qs.extend(
                generate_llm_questions(
                    "reasoning_gi",
                    _get_topic_focus(syllabus, target_date, "reasoning_gi"),
                    difficulty,
                    r_total - len(r_items),
                    config,
                    seen_ids,
                )
            )

        # 3. English, GA (+RSS), and Tier 2 Computer
        if has_gemini:
            headlines = fetch_rss_headlines(config.get("rss_feeds", []))
            for subj, news in [
                ("english_ssc", None),
                ("general_awareness", headlines),
                ("computer_tier2", None),
            ]:
                cnt = alloc.get(subj, 0)
                if cnt > 0:
                    qs.extend(
                        generate_llm_questions(
                            subj,
                            _get_topic_focus(syllabus, target_date, subj),
                            difficulty,
                            cnt,
                            config,
                            seen_ids,
                            headlines=news,
                        )
                    )
        return qs

    if source == "llm_plus_rss":
        headlines = fetch_rss_headlines(config.get("rss_feeds", []))
        return generate_llm_questions(topic_key, topic_focus, difficulty, count, config, seen_ids, headlines=headlines)

    return generate_llm_questions(topic_key, topic_focus, difficulty, count, config, seen_ids)


def _strip_transient(q: Dict) -> Dict:
    """Keep compact question record for daily_cache.json (used in 8:30 PM full-day PDF)."""
    return {
        "id": q.get("id", ""),
        "subject": q.get("subject", ""),
        "subtopic": q.get("subtopic", ""),
        "question": q.get("question", ""),
        "options": q.get("options", [])[:4],
        "correct_option_id": int(q.get("correct_option_id", 0)),
        "explanation": q.get("explanation", ""),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="SSC CGL Prep Radar Orchestrator")
    parser.add_argument("--slot", default="morning", choices=["morning", "midday", "evening", "sunday", "deep_dive", "pilot", "on_demand"])
    parser.add_argument("--topic", default=None, help="Optional subject topic_key for on_demand slot")
    parser.add_argument("--count", type=int, default=None, help="Override question count for first task")
    parser.add_argument("--date", default=None, help="Override IST date (YYYY-MM-DD)")
    parser.add_argument("--dry-run", action="store_true", help="Print payloads instead of calling Telegram API")
    args = parser.parse_args()

    config = _load_json("config.json", {})
    syllabus = _load_json("syllabus_calendar.json", {})
    history_path = config.get("history_file", "history.json")
    daily_cache_path = config.get("daily_cache_file", "daily_cache.json")
    history = _load_json(history_path, {"seen_ids": [], "runs": []})
    seen_ids = set(history.get("seen_ids", []))

    tz = ZoneInfo(config.get("timezone", "Asia/Kolkata"))
    target_date = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(tz).date()
    date_str = target_date.isoformat()
    difficulty, day_num = _get_phase_difficulty(syllabus, target_date)

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "DRY_RUN_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "0")
    tg_cfg = config.get("telegram", {})
    publisher = TelegramPublisher(
        bot_token=bot_token,
        chat_id=chat_id,
        poll_delay_seconds=float(tg_cfg.get("poll_delay_seconds", 3.5)),
        dry_run=args.dry_run,
    )

    tasks = _resolve_tasks(config, args.slot, target_date, args.count, topic_override=args.topic)
    if not tasks:
        print(f"[SSC RADAR] Date={date_str} | Slot={args.slot} | No tasks scheduled for this slot.")
        return

    all_delivered: List[Dict] = []
    topics_cfg = tg_cfg.get("topics", {})

    print(f"[SSC RADAR] Date={date_str} | Slot={args.slot} | {difficulty} | Tasks={len(tasks)} | dry_run={args.dry_run}")

    for task in tasks:
        t_key = task["topic_key"]
        t_info = topics_cfg.get(t_key, {"label": t_key, "message_thread_id": 0})
        thread_id = int(t_info.get("message_thread_id", 0))
        topic_focus = _get_topic_focus(syllabus, target_date, t_key)

        questions = _build_questions_for_task(task, config, syllabus, target_date, difficulty, day_num, seen_ids, args.dry_run)
        if not questions:
            print(f"[WARN] No questions generated for {t_key}")
            continue

        title = f"SSC CGL Day {day_num} — {t_info['label']} ({args.slot.title()})"
        publisher.publish_set(thread_id, title, topic_focus, questions)
        all_delivered.extend(questions)

    # Accumulate today's questions across morning/midday/evening for the full-day 8:30 PM Revision PDF
    daily_cache = _load_json(daily_cache_path, {"date": date_str, "questions": []})
    if daily_cache.get("date") != date_str:
        daily_cache = {"date": date_str, "questions": []}
    existing_ids = {q.get("id") for q in daily_cache["questions"]}
    for q in all_delivered:
        if q.get("id") not in existing_ids:
            daily_cache["questions"].append(_strip_transient(q))
            existing_ids.add(q.get("id"))

    if all_delivered and tg_cfg.get("send_daily_pdf", True) and args.slot in ("evening", "sunday", "deep_dive", "pilot", "on_demand"):
        rev_info = topics_cfg.get("mocks_and_revision", {"message_thread_id": 0})
        rev_thread = int(rev_info.get("message_thread_id", 0))
        pdf_questions = daily_cache["questions"] if args.slot == "evening" else all_delivered
        pdf_title = f"SSC_CGL_Day{day_num}_{date_str}_{'Full_Day' if args.slot == 'evening' else args.slot}"
        publisher.send_revision_file(rev_thread, pdf_title, pdf_questions, config.get("output_dir", "generated_assets"))

    if all_delivered and config.get("export_mock_to_pages", True) and (args.slot in ("sunday", "deep_dive", "pilot") or (args.slot == "on_demand" and args.topic == "mocks_and_revision")):
        tier = "tier2" if day_num >= 61 else "tier1"
        mock_title = f"SSC CGL Day {day_num} — {args.slot.title()} Timed Mock"
        export_mock_for_pages(all_delivered, mock_title, difficulty, target_date, docs_dir="docs", tier=tier)
        pages_url = config.get("github_pages_url", "").strip()
        if pages_url:
            rev_info = topics_cfg.get("mocks_and_revision", {"message_thread_id": 0})
            publisher.send_topic_header(
                int(rev_info.get("message_thread_id", 0)),
                f"<b>Timed CBT Mock Live ({tier.upper()}):</b>\n{pages_url}",
            )

    if not args.dry_run:
        history["seen_ids"] = sorted(list(seen_ids))[-5000:]
        history.setdefault("runs", []).append({
            "date": date_str,
            "slot": args.slot,
            "questions_sent": len(all_delivered),
        })
        history["runs"] = history["runs"][-120:]
        _save_json(history_path, history)
        _save_json(daily_cache_path, daily_cache)

    print(f"[SSC RADAR] Completed. Slot questions={len(all_delivered)} | Full-day cached={len(daily_cache['questions'])}")


if __name__ == "__main__":
    main()
