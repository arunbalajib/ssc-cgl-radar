"""
Telegram Bot API publisher for Forum Topics (Supergroup with Topics enabled).
Supports:
- Native 4-option Quiz Polls (sendPoll, type='quiz')
- Diagram photos (sendPhoto) posted directly above linked math/reasoning polls
- 3.5s rate-limit pacing with automatic HTTP 429 retry_after handling
- Auto-generated Daily Revision PDF (or Markdown fallback) uploaded via sendDocument
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Dict, List, Optional

try:
    from reportlab.lib.pagesizes import A4  # type: ignore
    from reportlab.lib.styles import getSampleStyleSheet  # type: ignore
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer  # type: ignore
except ImportError:
    SimpleDocTemplate = None


class TelegramPublisher:
    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        poll_delay_seconds: float = 3.5,
        dry_run: bool = False,
    ) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.poll_delay = poll_delay_seconds
        self.dry_run = dry_run
        self.base_url = f"https://api.telegram.org/bot{bot_token}"

    def _post_json(self, method: str, payload: Dict) -> Optional[Dict]:
        if self.dry_run:
            print(f"[DRY RUN] {method}: {json.dumps(payload, ensure_ascii=False)[:180]}")
            return {"ok": True, "dry_run": True}

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")
                if e.code == 429:
                    retry_after = 5
                    try:
                        retry_after = int(json.loads(body).get("parameters", {}).get("retry_after", 5))
                    except Exception:
                        pass
                    print(f"[TELEGRAM 429] Sleeping {retry_after + 1}s before retry...")
                    time.sleep(retry_after + 1)
                    continue
                msg = f"[TELEGRAM ERROR] {method} HTTP {e.code}: {body[:200]}"
                print(msg)
                raise RuntimeError(msg) from e
            except Exception as exc:
                print(f"[TELEGRAM ERROR] {method} attempt {attempt + 1}: {exc}")
                time.sleep(3)
        return None

    def _post_multipart(self, method: str, fields: Dict[str, str], file_field: str, file_path: str) -> Optional[Dict]:
        if self.dry_run:
            print(f"[DRY RUN] {method} upload={file_path} fields={fields}")
            return {"ok": True, "dry_run": True}

        boundary = f"----SSCRadarBoundary{uuid.uuid4().hex}"
        chunks: List[bytes] = []
        for k, v in fields.items():
            chunks.append(f"--{boundary}\r\n".encode())
            chunks.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
            chunks.append(f"{v}\r\n".encode())

        filename = os.path.basename(file_path)
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        with open(file_path, "rb") as f:
            file_bytes = f.read()

        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'.encode())
        chunks.append(f"Content-Type: {ctype}\r\n\r\n".encode())
        chunks.append(file_bytes)
        chunks.append(f"\r\n--{boundary}--\r\n".encode())

        body = b"".join(chunks)
        req = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            print(f"[TELEGRAM UPLOAD ERROR] {method}: {exc}")
            return None

    def send_topic_header(self, thread_id: int, text: str) -> None:
        payload: Dict = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
        }
        if thread_id > 0:
            payload["message_thread_id"] = thread_id
        self._post_json("sendMessage", payload)

    def send_quiz_poll(self, thread_id: int, item: Dict, number: int, total: int) -> None:
        img_path = item.get("image_path")
        if img_path and os.path.exists(img_path):
            fields = {
                "chat_id": str(self.chat_id),
                "caption": f"Diagram for Q{number}/{total} ({item.get('subtopic', 'Visual')})",
            }
            if thread_id > 0:
                fields["message_thread_id"] = str(thread_id)
            self._post_multipart("sendPhoto", fields, "photo", img_path)
            if not self.dry_run:
                time.sleep(1.5)

        q_text = f"Q{number}. {item['question']}"[:300]
        payload: Dict = {
            "chat_id": self.chat_id,
            "question": q_text,
            "options": [str(o)[:100] for o in item["options"][:4]],
            "type": "quiz",
            "correct_option_id": int(item["correct_option_id"]),
            "explanation": str(item.get("explanation", ""))[:200],
            "is_anonymous": False,
        }
        if thread_id > 0:
            payload["message_thread_id"] = thread_id
        self._post_json("sendPoll", payload)
        if not self.dry_run:
            time.sleep(self.poll_delay)

    def publish_set(self, thread_id: int, title: str, topic_focus: str, questions: List[Dict]) -> None:
        header = (
            f"<b>{title}</b>\n"
            f"Topic: {topic_focus}\n"
            f"Questions: {len(questions)} (SSC CGL 4-option format)"
        )
        self.send_topic_header(thread_id, header)
        for idx, q in enumerate(questions, 1):
            self.send_quiz_poll(thread_id, q, idx, len(questions))

    def send_revision_file(self, thread_id: int, title: str, questions: List[Dict], output_dir: str) -> Optional[str]:
        os.makedirs(output_dir, exist_ok=True)
        letters = ["A", "B", "C", "D"]
        safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in title)[:40]

        if SimpleDocTemplate is not None:
            out_path = os.path.join(output_dir, f"{safe_title}.pdf")
            doc = SimpleDocTemplate(out_path, pagesize=A4)
            styles = getSampleStyleSheet()
            story = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
            for idx, q in enumerate(questions, 1):
                ans_idx = int(q["correct_option_id"])
                ans_letter = letters[ans_idx]
                story.append(Paragraph(f"<b>Q{idx}. [{q.get('subtopic', '')}]</b> {q['question']}", styles["Normal"]))
                story.append(Paragraph(f"<b>Answer:</b> {ans_letter}) {q['options'][ans_idx]}", styles["Normal"]))
                story.append(Paragraph(f"<i>Trick/Note:</i> {q.get('explanation', '')}", styles["Normal"]))
                story.append(Spacer(1, 8))
            doc.build(story)
        else:
            out_path = os.path.join(output_dir, f"{safe_title}.md")
            lines = [f"# {title}\n"]
            for idx, q in enumerate(questions, 1):
                ans_idx = int(q["correct_option_id"])
                lines.append(f"### Q{idx}. [{q.get('subtopic', '')}] {q['question']}")
                lines.append(f"- **Answer:** {letters[ans_idx]}) {q['options'][ans_idx]}")
                lines.append(f"- **Note:** {q.get('explanation', '')}\n")
            with open(out_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))

        fields = {
            "chat_id": str(self.chat_id),
            "caption": f"Answer Key & Shortcut Sheet — {title}",
        }
        if thread_id > 0:
            fields["message_thread_id"] = str(thread_id)
        self._post_multipart("sendDocument", fields, "document", out_path)
        return out_path
