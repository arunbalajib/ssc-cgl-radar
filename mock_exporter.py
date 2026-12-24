"""
Exports generated SSC CGL question sets into docs/latest_mock.json
for the zero-cost GitHub Pages CBT timed mock-test simulator.
Clears stale PNGs in docs/assets/ before copying the current mock's diagrams.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
from typing import Dict, List


def export_mock_for_pages(
    questions: List[Dict],
    title: str,
    phase: str,
    target_date: dt.date,
    docs_dir: str = "docs",
    tier: str = "tier1",
) -> str:
    """Write docs/latest_mock.json + refresh diagram images in docs/assets/."""
    assets_dir = os.path.join(docs_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)

    # Clear stale diagram images from previous runs to prevent repo bloat
    for existing in os.listdir(assets_dir):
        if existing.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            try:
                os.remove(os.path.join(assets_dir, existing))
            except OSError:
                pass

    if tier == "tier2":
        marks_pos, marks_neg, duration_min = 3.0, 1.0, 60
        mode_label = "Tier 2 (+3 / -1.00)"
    else:
        marks_pos, marks_neg, duration_min = 2.0, 0.5, 60
        mode_label = "Tier 1 (+2 / -0.50)"

    exported_qs: List[Dict] = []
    for idx, q in enumerate(questions, 1):
        img_rel = None
        img_path = q.get("image_path")
        if img_path and os.path.exists(img_path):
            fname = os.path.basename(img_path)
            dest = os.path.join(assets_dir, fname)
            shutil.copy2(img_path, dest)
            img_rel = f"assets/{fname}"

        exported_qs.append(
            {
                "num": idx,
                "id": q.get("id", f"q-{idx}"),
                "subject": q.get("subject", "general"),
                "subtopic": q.get("subtopic", "Mixed"),
                "question": q.get("question", ""),
                "options": q.get("options", [])[:4],
                "correct_option_id": int(q.get("correct_option_id", 0)),
                "explanation": q.get("explanation", ""),
                "image": img_rel,
            }
        )

    payload = {
        "title": title,
        "date": target_date.isoformat(),
        "phase": phase,
        "default_tier": tier,
        "mode_label": mode_label,
        "marks_positive": marks_pos,
        "marks_negative": marks_neg,
        "duration_minutes": duration_min,
        "total_questions": len(exported_qs),
        "questions": exported_qs,
    }

    out_path = os.path.join(docs_dir, "latest_mock.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return out_path
