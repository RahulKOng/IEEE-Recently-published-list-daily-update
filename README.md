# IEEE Xplore Daily Conference Tracker

Automatically scrapes [IEEE Xplore Recently Published Conferences](https://ieeexplore.ieee.org/recentlypublished/conferences) every day at **5:55 AM IST** (`00:25 UTC`) using Playwright in GitHub Actions and sends a daily digest to Telegram.

## Repository Structure

```text
.
├── .github/
│   └── workflows/
│       └── ieee_daily.yml   # Daily 5:55 AM IST cron + manual trigger
├── .gitignore
├── requirements.txt         # playwright, requests
├── scraper.py               # Headless Chromium scraper & Telegram notifier
└── README.md
```

## Setup Guide

### 1. Create a Telegram Bot and Get Your Chat ID

1. Open Telegram and message **[@BotFather](https://t.me/BotFather)**.
2. Send `/newbot`, follow the prompts, and copy the **Bot Token**.
3. Open a chat with your new bot and click **Start** (Telegram bots cannot message you until you initiate a chat).
4. Get your numeric **Chat ID** by messaging **[@userinfobot](https://t.me/userinfobot)**, or by opening:
   `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates` in a browser after sending a message to your bot.

### 2. Push This Repository to GitHub

1. Create a new repository on GitHub (public or private).
2. Unzip `ieee-conference-tracker.zip` and push the contents to your repository's `main` branch (make sure the hidden `.github/workflows/ieee_daily.yml` file is included).

### 3. Add GitHub Secrets (and Optional Variables)

In your GitHub repository, go to **Settings → Secrets and variables → Actions**:

- Under **Secrets → New repository secret**, add:
  - `TELEGRAM_BOT_TOKEN`: Your BotFather token
  - `TELEGRAM_CHAT_ID`: Your numeric Telegram chat ID
- *(Optional)* Under **Variables → New repository variable**, add:
  - `KEYWORDS`: Comma-separated filter keywords (for example, `biomedical, ecg, machine learning, healthcare`). Leave unset to receive all recently published conferences.
  - `MAX_ITEMS`: Maximum conferences per daily digest (default: `25`).

### 4. Test Manually

1. Go to the **Actions** tab in your GitHub repository.
2. Select **IEEE Daily Conference Tracker** on the left.
3. Click **Run workflow** (leave **Send full list even if conferences were already seen** checked for your first test).
4. Check your Telegram chat for the digest.

## Notes

- **Deduplication**: Seen conference URLs are persisted across runs using GitHub Actions Cache (`seen_conferences.json`), so daily scheduled runs only notify you about newly added conferences.
- **Schedule timing**: GitHub Actions scheduled workflows (`cron: '25 0 * * *'`) run in UTC (`00:25 UTC` = `05:55 AM IST`) and may occasionally start a few minutes late during peak GitHub queue times.
- **Local dry run**: Run `python scraper.py --dry-run` locally after `pip install -r requirements.txt && playwright install chromium` to preview output without sending a Telegram message.
