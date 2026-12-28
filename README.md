# SignalPulse — Real-Time AI, Cyber, Robotics & Quantum Sentinel Agent

SignalPulse is a fast, low-latency news-monitoring agent built to catch breaking **Cybersecurity, AI, Robotics, Quantum, and Big Tech** news straight from primary sources — without wasting tokens on 24/7 LLM browsing.

## What it does
- **Primary-source tiered polling:**
  - **Fast (every 2 min):** BleepingComputer, The Hacker News, SecurityWeek, Krebs on Security, Dark Reading, GitHub Security Advisories API, CISA KEV Catalog, Hacker News API
  - **Medium (every 10 min):** OpenAI News, Google DeepMind, NVIDIA Blog, IEEE Spectrum Robotics, The Quantum Insider, Ars Technica, TechCrunch, The Verge, MIT Technology Review, Times of India Tech, YouTube channel Atom feeds (Two Minute Papers, Fireship)
  - **Slow (every 4 hrs):** Hugging Face Daily Papers API, arXiv RSS (`cs.AI`, `cs.CR`, `cs.RO`, `quant-ph`)
- **Deduplication & Story Clustering:** Normalizes URLs, matches CVEs, and clusters similar headlines so one breaking event (e.g., a major hack) produces **one alert** updated with all corroborating source links.
- **Green → Yellow → Red Severity Triage:** Scores every story 0–100 based on zero-day/RCE/breach/rogue-AI signals, platform importance, source authority, and corroboration count.
- **Click-to-Summarize (Zero-Hallucination):** Lazily fetches article text only when you click an alert. Works with **zero API keys** (grounded extractive summary) or auto-upgrades when you set `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY` in `.env`.
- **Every Notification Channel Built In:**
  - Live Web Notification Center + Browser OS Notifications (SSE)
  - **ntfy.sh** mobile push (UTF-8 JSON API, urgent/default/low priority + source link on tap)
  - **Telegram Bot** (instant push + inline **Summarize & Sources** button)
  - **Discord Webhook** (native Green / Yellow / Red embed sidebars)

## Quick Start

### Windows (Silent Background Mode — Zero Black Window!)
- **One-time setup:** Run `install_autostart.bat` (via double-click or `cmd`). It creates:
  1. A silent **`SignalPulse`** shortcut on your **Desktop**
  2. A silent auto-start entry so SignalPulse runs in the background every time Windows boots
- **Manual silent launch:** Run `start_silent.vbs` (`wscript start_silent.vbs`) — opens `http://localhost:8080` with no console window and logs to `data\signalpulse.log`.
- **Stop background server:** Run `stop_signalpulse.bat`.
- **Visible console mode (debugging):** Run `start.bat`.

### Mac / Linux
```bash
pip install -r requirements.txt
cp .env.example .env   # optional — works out of the box with zero keys!
./start.sh
```

Open `http://localhost:8080`.

## Adding YouTube Channels or Custom RSS Feeds
Click **Sources** in the top bar:
- Paste any RSS/Atom URL, **or**
- Paste a raw YouTube Channel ID (starting with `UC...`) — SignalPulse converts it to the official free YouTube Atom feed automatically.

## Enabling Mobile Push
Click **Channels** in the top bar:
1. **Easiest (30 seconds):** Install the free **ntfy** app on your phone, subscribe to a private topic name, paste it into SignalPulse, and click **Test ntfy** (auto-saves before testing).
2. **Telegram (click-to-summarize on phone):** Create a bot via `@BotFather`, enter the bot token + your numeric chat ID, and click **Test Telegram**.
3. **Discord:** Paste a channel webhook URL and click **Test Discord**.

## Optional AI Upgrade (`.env`)
Set any one key in `.env` (leave the others blank):
- `GEMINI_API_KEY=...` (recommended free tier, uses `gemini-2.0-flash`)
- `OPENAI_API_KEY=...` (`gpt-4o-mini`)
- `ANTHROPIC_API_KEY=...` (`claude-3-5-haiku-latest`)
