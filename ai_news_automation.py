#!/usr/bin/env python3
"""Automation to fetch AI news from X and send concise email digests."""

from __future__ import annotations

import html
import json
import logging
import os
import re
import smtplib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

import requests
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv

IST = timezone(timedelta(hours=5, minutes=30))
STATE_FILE = Path(".ai_news_state.json")


@dataclass
class NewsItem:
    id: str
    created_at: str
    author_name: str
    author_username: str
    text: str
    summary: str
    key_points: list[str]
    url: str


class XNewsDigestAutomation:
    """Collect AI tweets from X and send easy-to-read email summaries."""

    def __init__(self) -> None:
        load_dotenv()
        self.x_bearer_token = self._required_env("X_BEARER_TOKEN")
        self.smtp_host = self._required_env("SMTP_HOST")
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_username = self._required_env("SMTP_USERNAME")
        self.smtp_password = self._required_env("SMTP_PASSWORD")
        self.from_email = self._required_env("FROM_EMAIL")
        self.to_email = self._required_env("TO_EMAIL")

        self.max_posts = int(os.getenv("MAX_POSTS", "12"))
        self.query = os.getenv(
            "X_SEARCH_QUERY",
            '(AI OR "artificial intelligence" OR LLM OR "machine learning" '
            'OR "generative AI" OR OpenAI OR Anthropic OR Gemini) '
            'lang:en -is:retweet',
        )

    @staticmethod
    def _required_env(name: str) -> str:
        value = os.getenv(name)
        if not value:
            raise ValueError(f"Missing required environment variable: {name}")
        return value

    def _load_state(self) -> dict[str, Any]:
        if not STATE_FILE.exists():
            return {}
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))

    def _save_state(self, state: dict[str, Any]) -> None:
        STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def _fetch_posts(self) -> list[dict[str, Any]]:
        state = self._load_state()
        params: dict[str, Any] = {
            "query": self.query,
            "max_results": min(self.max_posts * 2, 100),
            "tweet.fields": "created_at,author_id,public_metrics,lang",
            "expansions": "author_id",
            "user.fields": "name,username,verified",
            "sort_order": "recency",
        }
        if state.get("since_id"):
            params["since_id"] = state["since_id"]

        response = requests.get(
            "https://api.twitter.com/2/tweets/search/recent",
            headers={"Authorization": f"Bearer {self.x_bearer_token}"},
            params=params,
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()

        includes = payload.get("includes", {})
        users = {u["id"]: u for u in includes.get("users", [])}
        posts: list[dict[str, Any]] = []
        for tweet in payload.get("data", []):
            user = users.get(tweet["author_id"], {})
            tweet["author_name"] = user.get("name", "Unknown")
            tweet["author_username"] = user.get("username", "unknown")
            posts.append(tweet)

        if posts:
            highest_id = max(posts, key=lambda p: int(p["id"]))["id"]
            state["since_id"] = highest_id
            state["last_checked_utc"] = datetime.now(timezone.utc).isoformat()
            self._save_state(state)

        return posts

    @staticmethod
    def _clean_text(text: str) -> str:
        text = re.sub(r"https?://\S+", "", text)
        text = re.sub(r"@[A-Za-z0-9_]+", "", text)
        text = re.sub(r"#", "", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    def _to_easy_summary(self, text: str) -> tuple[str, list[str]]:
        clean = self._clean_text(text)
        if not clean:
            return "A new AI update was posted.", ["Details were not available in the post text."]

        fragments = re.split(r"(?<=[.!?])\s+|\s+-\s+", clean)
        fragments = [f.strip(" .") for f in fragments if len(f.strip()) > 20]
        if not fragments:
            fragments = [clean]

        summary = fragments[0]
        jargon_map = {
            "LLM": "large language model",
            "SOTA": "state-of-the-art",
            "benchmark": "performance test",
            "inference": "model response generation",
            "fine-tuning": "extra training",
        }
        for jargon, simple in jargon_map.items():
            summary = re.sub(rf"\b{re.escape(jargon)}\b", simple, summary, flags=re.IGNORECASE)

        key_points = []
        for fragment in fragments[:3]:
            point = fragment[0].upper() + fragment[1:]
            if len(point) > 160:
                point = point[:157].rstrip() + "..."
            key_points.append(point)

        return summary, key_points

    def _build_news_items(self, posts: list[dict[str, Any]]) -> list[NewsItem]:
        seen_texts: set[str] = set()
        news_items: list[NewsItem] = []
        for post in posts:
            clean = self._clean_text(post.get("text", ""))
            normalized = clean.lower()
            if not normalized or normalized in seen_texts:
                continue
            seen_texts.add(normalized)

            summary, key_points = self._to_easy_summary(clean)
            news_items.append(
                NewsItem(
                    id=post["id"],
                    created_at=post["created_at"],
                    author_name=post["author_name"],
                    author_username=post["author_username"],
                    text=clean,
                    summary=summary,
                    key_points=key_points,
                    url=f"https://x.com/{post['author_username']}/status/{post['id']}",
                )
            )

        news_items.sort(key=lambda item: item.created_at, reverse=True)
        return news_items[: self.max_posts]

    def _compose_email_html(self, items: list[NewsItem]) -> str:
        if not items:
            return """
            <h2>AI News Digest</h2>
            <p>No new AI posts were found in this cycle.</p>
            """

        cards = []
        for item in items:
            points_html = "".join(f"<li>{html.escape(point)}</li>" for point in item.key_points)
            cards.append(
                f"""
                <div style='border:1px solid #ddd;padding:12px;margin-bottom:10px;border-radius:8px;'>
                    <p><b>{html.escape(item.author_name)}</b> (@{html.escape(item.author_username)})</p>
                    <p><b>Simple summary:</b> {html.escape(item.summary)}</p>
                    <ul>{points_html}</ul>
                    <p><a href='{item.url}'>View post on X</a></p>
                </div>
                """
            )

        return f"""
        <h2>Latest AI News from X</h2>
        <p>Top {len(items)} updates in easy language.</p>
        {''.join(cards)}
        """

    def _send_email(self, subject: str, html_body: str) -> None:
        message = MIMEMultipart("alternative")
        message["Subject"] = subject
        message["From"] = self.from_email
        message["To"] = self.to_email
        message.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(self.smtp_username, self.smtp_password)
            smtp.sendmail(self.from_email, [self.to_email], message.as_string())

    def run_cycle(self) -> None:
        logging.info("Starting AI news cycle...")
        posts = self._fetch_posts()
        items = self._build_news_items(posts)
        now_ist = datetime.now(IST).strftime("%Y-%m-%d %I:%M %p IST")
        subject = f"AI News Digest from X — {now_ist}"
        html_body = self._compose_email_html(items)
        self._send_email(subject, html_body)
        logging.info("AI news digest sent with %s items.", len(items))



def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    automation = XNewsDigestAutomation()

    scheduler = BlockingScheduler(timezone="Asia/Kolkata")
    times = [(9, 0), (13, 30), (22, 0)]
    for hour, minute in times:
        scheduler.add_job(
            automation.run_cycle,
            CronTrigger(hour=hour, minute=minute, timezone="Asia/Kolkata"),
            id=f"ai-news-{hour}-{minute}",
            replace_existing=True,
        )

    if os.getenv("RUN_ON_START", "false").lower() == "true":
        automation.run_cycle()

    logging.info("Scheduler started for 9:00 AM, 1:30 PM, and 10:00 PM IST.")
    scheduler.start()


if __name__ == "__main__":
    main()
