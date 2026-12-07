# Newsletter Digest Bot

An automated bot that reads newsletters from your Gmail inbox, extracts key insights using a free LLM (Groq), and sends a formatted daily digest to your Telegram.

Built to run for free on [Render](https://render.com) with [cron-job.org](https://cron-job.org) for daily scheduling.

## How it works

1. **Gmail reader** connects via IMAP and fetches unread emails from configured senders (last 24 hours by default)
2. **LLM processor** sends the email content to Groq's free API, which extracts key points and drafts a concise summary
3. **Telegram sender** formats the digest and delivers it to your Telegram chat
4. **Web dashboard** lets you monitor runs, manage senders, and trigger manual digests

The bot processes each sender's newsletters with custom instructions (e.g. "focus on Africa/Namibia relevance") and groups related senders together (e.g. two TotalEnergies addresses become one digest section).

## Features

- Daily automated digests via cron-job.org
- Web dashboard with dark theme for managing senders and settings
- Per-sender custom LLM instructions for tailored summaries
- Sender grouping (multiple email addresses combined into one section)
- Email deduplication using SHA256 hashing (avoids re-processing the same email)
- Run log showing per-email status (processed, skipped, error, no messages)
- Stop button to halt a running digest mid-process
- Auto-retry with content truncation for oversized newsletters (handles Groq's token limits)
- Two-step LLM processing: extraction at low temperature, then draft generation at higher temperature

## Project structure

```
newsletter-bot/
├── server.py              # Flask web server, dashboard routes, API endpoints
├── main.py                # Main orchestration — ties Gmail, LLM, and Telegram together
├── gmail_reader.py        # IMAP email fetching with dedup integration
├── llm_processor.py       # Groq LLM calls with content capping and 413 retry
├── telegram_sender.py     # Telegram Bot API message delivery
├── dedup.py               # Email deduplication (SHA256 hash, 30-day retention)
├── config.json            # Sender list and bot settings
├── requirements.txt       # Python dependencies
├── Procfile               # Render start command
├── render.yaml            # Render service configuration
├── Dockerfile             # Container build (alternative to native Python on Render)
└── templates/
    ├── base.html          # Shared layout (dark theme)
    ├── dashboard.html     # Main dashboard with run status and log
    ├── senders.html       # Sender list view
    ├── sender_form.html   # Add/edit sender form
    └── settings.html      # Bot settings page
```

## Setup

### Prerequisites

- A Gmail account with an [App Password](https://support.google.com/accounts/answer/185833) (not your regular password)
- A [Groq API key](https://console.groq.com) (free tier)
- A [Telegram bot token](https://core.telegram.org/bots#how-do-i-create-a-bot) and your chat ID
- A [Render](https://render.com) account (free tier)
- A [cron-job.org](https://cron-job.org) account (free)

### Environment variables

Set these in Render's dashboard under your service's Environment tab:

| Variable | Description |
|---|---|
| `GMAIL_ADDRESS` | Your Gmail address |
| `GMAIL_APP_PASSWORD` | Gmail App Password (not your regular password) |
| `GROQ_API_KEY` | API key from console.groq.com |
| `GROQ_MODEL` | Model ID, e.g. `openai/gpt-oss-120b` |
| `TELEGRAM_BOT_TOKEN` | Bot token from BotFather |
| `TELEGRAM_CHAT_ID` | Your Telegram chat ID |
| `PYTHONUNBUFFERED` | Set to `1` (for real-time Render logs) |

### Deploy to Render

1. Push this repo to GitHub
2. Create a new Web Service on Render, connect your GitHub repo
3. Render auto-detects the `render.yaml` or `Procfile` and deploys
4. Add your environment variables in the Render dashboard

### Set up cron-job.org

1. Create a free account at [cron-job.org](https://cron-job.org)
2. Add a new cron job:
   - **URL:** `https://your-app.onrender.com/cron`
   - **Schedule:** daily at your preferred time (e.g. 05:00 UTC)
   - **Method:** GET
3. (Recommended) Add a second cron job hitting `/api/status` every 14 minutes to keep Render's free tier from spinning down

### Local development

```bash
# Clone the repo
git clone https://github.com/your-username/newsletter-bot-website.git
cd newsletter-bot-website

# Create a .env file with your credentials
cp .env.example .env  # then fill in your values

# Install dependencies
pip install -r requirements.txt

# Run the server
python server.py
```

The dashboard will be available at `http://localhost:5000`.

## Configuration

Senders are configured in `config.json`:

```json
{
    "drafts_count": 2,
    "check_hours_back": 24,
    "senders": [
        {
            "email": "newsletter@example.com",
            "name": "Example Newsletter",
            "group": "Optional Group Name",
            "custom_instructions": "Focus on topics relevant to your interests."
        }
    ]
}
```

- **`drafts_count`** — number of summary drafts the LLM generates (best one is sent)
- **`check_hours_back`** — how far back to look for emails (hours)
- **`group`** — optional; senders with the same group are combined into one digest section
- **`custom_instructions`** — optional; tells the LLM what to focus on for this sender

**Important:** On Render's free tier, the filesystem is ephemeral. Senders added through the dashboard will be lost on the next restart. To permanently add senders, edit `config.json` in your Git repo and push.

## API endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/` | GET | Web dashboard |
| `/cron` | GET | Trigger digest (for cron-job.org) |
| `/run` | POST | Trigger digest (from dashboard button) |
| `/stop` | POST | Stop a running digest |
| `/api/status` | GET | JSON status of current/last run |
| `/api/run` | POST | Trigger digest (JSON API) |
| `/senders` | GET | Manage senders page |
| `/settings` | GET | Bot settings page |

## Tech stack

- **Python 3.11** with Flask
- **Groq API** (free tier) for LLM processing
- **Gmail IMAP** with App Password for email access
- **Telegram Bot API** for message delivery
- **Render** (free tier) for hosting
- **cron-job.org** for daily scheduling

## Known limitations

- **Ephemeral filesystem on Render free tier** — config changes made through the dashboard and the dedup state (`processed_emails.json`) reset on every deploy/restart. Add senders by editing `config.json` in Git.
- **Groq free tier token limits** — very large newsletters (e.g. mega-digests with dozens of items) may hit the ~8,000 tokens-per-minute limit. The bot auto-retries with truncated content, but some detail may be lost.
- **Render spin-down** — free tier services spin down after 15 minutes of inactivity. Use a keep-alive cron job on `/api/status` to prevent this.

## License

MIT
