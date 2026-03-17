# AI-News-from-X

Automation that fetches latest AI news posts from X.com and emails a digest at:
- **9:00 AM IST**
- **1:30 PM IST**
- **10:00 PM IST**

Each email includes:
- A short, easy-to-understand summary for each update
- Key points in bullet format
- Direct link to the original X post

## 1) Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Update `.env` with:
- `X_BEARER_TOKEN` (X API v2 bearer token)
- SMTP credentials (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`)
- Sender/receiver emails (`FROM_EMAIL`, `TO_EMAIL`)

## 2) Run

```bash
python ai_news_automation.py
```

The scheduler runs continuously and triggers at IST times above.

### Optional immediate run
Set `RUN_ON_START=true` in `.env` to send one digest immediately when the app starts.

## 3) How it works

1. Calls X API recent search endpoint for AI-related posts.
2. Filters duplicates and cleans tweet text.
3. Generates simple-language summaries + key bullet points.
4. Sends an HTML email digest.
5. Stores `since_id` in `.ai_news_state.json` so the next cycle only fetches newer posts.

## 4) Notes

- The automation uses **X API v2 Recent Search**, so your X developer plan must allow this endpoint.
- For Gmail, use an **App Password** with 2FA enabled.
- You can customize query terms using `X_SEARCH_QUERY`.
