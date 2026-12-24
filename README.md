# SSC CGL Prep Radar

Zero-cost, automated SSC CGL (Tier 1 & Tier 2) practice engine that posts **native 4-option (A–D) tappable Quiz Polls** into subject-wise **Telegram Forum Topics** on an IST schedule using **GitHub Actions + Python + Gemini**.

## Repository Layout
- `config.json` — Delivery mode (`balanced` or `deep_dive`), Telegram Forum Topic IDs, Gemini model fallbacks, RSS feeds, and pacing.
- `syllabus_calendar.json` — Date-triggered micro-topics across Foundation (Days 1–30), PYQ Speed (Days 31–60), and Tier 2 Level (Days 61–90).
- `quant_advance_engine.py` — Python-verified Arithmetic + Advance Maths (`sympy` + `matplotlib` right-triangle diagrams).
- `nonverbal_engine.py` — Programmatic Non-Verbal Reasoning visuals (3×3 Missing Number Grids & Dice Opposite Faces).
- `ssc_llm_generator.py` — Resilient Gemini JSON MCQ generator (`gemini-flash-latest` → `gemini-flash-lite-latest` fallback) + live PIB/National/Sports RSS grounding.
- `telegram_publisher.py` — Rate-limit-safe Telegram Bot API sender (`sendMessage`, `sendPhoto`, `sendPoll`, and Revision PDF via `sendDocument`).
- `main.py` — CLI and GitHub Actions orchestrator.
- `.github/workflows/ssc_radar.yml` — Automated IST schedules + manual `workflow_dispatch`.

## Quick Setup (10 Minutes)
1. **Create Telegram Bot:** Message `@BotFather` → `/newbot` → copy `TELEGRAM_BOT_TOKEN`.
2. **Create Private Supergroup + Topics:**
   - Create a group with you, your wife, and your bot (make the bot **Admin**).
   - Enable **Topics** in Group Settings.
   - Create 6 topics matching `config.json`: Quant & Advance Maths, Reasoning & GI, English (SSC), General Awareness & CA, Computer (Tier 2), Mocks & Revision PDFs.
   - Copy the group's `TELEGRAM_CHAT_ID` (starts with `-100...`) and each topic's `message_thread_id` (visible in `https://t.me/c/<chat_id>/<thread_id>` or via `getUpdates`).
   - Paste the 6 numeric `message_thread_id` values into `config.json`.
3. **Add GitHub Actions Secrets** in your private `ssc-cgl-radar` repo:
   - `GEMINI_API_KEY`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
4. **Run the 10-Question Pilot:**
   - Go to **Actions → SSC CGL Prep Radar → Run workflow** → choose `slot: pilot`.
   - Confirm the Geometry triangle diagram, Dice visual, 4-option polls, and Revision PDF look great on mobile.

## Local Dry Run
```bash
pip install -r requirements.txt
python main.py --slot pilot --dry-run
```

## Timed CBT Mock Test (GitHub Pages)
- Enable **Settings → Pages → Source: Deploy from a branch → `main` / `/docs`**.
- **Important (GitHub Free Plan):** GitHub Pages requires a **Public** repository on free accounts. This is safe because `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, and `TELEGRAM_CHAT_ID` live strictly in **GitHub Actions Secrets** (never in code).
- Paste your live Pages URL into `github_pages_url` in `config.json` so every Sunday mock posts the timed test link directly into `#mocks-and-revision`.
