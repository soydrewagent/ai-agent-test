import re
import smtplib
import logging
from datetime import date, datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

_OUTER_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Stock Digest &mdash; {DATE}</title>
</head>
<body style="margin:0;padding:20px;background:#f0f2f5;font-family:Arial,Helvetica,sans-serif;">
  <div style="max-width:700px;margin:0 auto;background:#ffffff;border-radius:10px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,0.12);">

    <!-- Header -->
    <div style="background:#0d1b2a;color:#ffffff;padding:28px 36px;">
      <h1 style="margin:0;font-size:26px;letter-spacing:-0.5px;">Stock News Digest</h1>
      <p style="margin:6px 0 0;opacity:0.65;font-size:13px;">
        {DATE} &bull; {TOTAL} articles &bull; Sources: {SOURCES}
      </p>
    </div>

    <!-- Content -->
    <div style="padding:28px 36px;">
      {SECTIONS}
    </div>

    <!-- Footer -->
    <div style="background:#f0f2f5;padding:16px 36px;text-align:center;font-size:12px;color:#999;border-top:1px solid #dde1e7;">
      Powered by NewsAPI &bull; Alpha Vantage &bull; Yahoo Finance &bull; Bloomberg RSS &bull; Claude AI<br>
      Generated {TIMESTAMP} UTC
    </div>

  </div>
</body>
</html>"""

_TICKER_SECTION = """\
<div style="margin-bottom:32px;border-left:4px solid #0057d8;padding-left:18px;">
  <h2 style="margin:0 0 8px;color:#0057d8;font-size:20px;">{TICKER}</h2>
  <p style="margin:0 0 14px;color:#222;line-height:1.65;font-size:15px;">{SUMMARY}</p>
  <ul style="margin:0;padding-left:18px;">
    {LINKS}
  </ul>
</div>"""

_MARKET_SECTION = """\
<div style="background:#f8f9fb;border-radius:8px;padding:22px;margin-top:8px;">
  <h2 style="margin:0 0 10px;color:#333;font-size:18px;">Market Overview</h2>
  <p style="margin:0 0 14px;color:#444;line-height:1.65;">{SUMMARY}</p>
  <ul style="margin:0;padding-left:18px;">
    {LINKS}
  </ul>
</div>"""

_LINK_ITEM = """\
<li style="margin-bottom:6px;font-size:13px;">
  <a href="{URL}" style="color:#0057d8;text-decoration:none;">{TITLE}</a>
  <span style="color:#888;"> &mdash; {SOURCE} &mdash; {AGO}</span>
</li>"""


def _time_ago(published_at):
    now = datetime.now(timezone.utc)
    diff = now - published_at
    hours = int(diff.total_seconds() // 3600)
    if hours < 1:
        mins = int(diff.total_seconds() // 60)
        return f"{mins}m ago"
    return f"{hours}h ago"


def _extract_summary(section_html, class_name="ai-summary"):
    """Pull the text inside <p class="ai-summary">...</p>."""
    match = re.search(
        rf'<p[^>]*class="{re.escape(class_name)}"[^>]*>(.*?)</p>',
        section_html,
        re.DOTALL,
    )
    return match.group(1).strip() if match else section_html.strip()


def _build_links(articles):
    items = []
    for a in articles[:10]:  # cap at 10 links per ticker
        items.append(_LINK_ITEM.format(
            URL=a["url"],
            TITLE=a["title"],
            SOURCE=a["source"],
            AGO=_time_ago(a["published_at"]),
        ))
    return "\n    ".join(items) if items else "<li style='color:#888;font-size:13px;'>No direct links.</li>"


def build_html(ai_html, by_ticker, metadata):
    """Combine Claude's HTML output with article links into a full email."""
    now_utc = datetime.now(timezone.utc)
    today_str = date.today().strftime("%B %d, %Y")
    timestamp_str = now_utc.strftime("%Y-%m-%d %H:%M")

    # Parse Claude's output into per-ticker sections
    # Split on <section ...> tags
    raw_sections = re.split(r"(?=<section\s)", ai_html.strip())
    ticker_summaries = {}   # ticker -> summary text
    market_summary = ""

    for chunk in raw_sections:
        chunk = chunk.strip()
        if not chunk:
            continue
        if 'class="market-overview"' in chunk:
            market_summary = _extract_summary(chunk)
        elif 'class="ticker-section"' in chunk:
            ticker_match = re.search(r'class="ticker-symbol"[^>]*>(.*?)</h2>', chunk, re.DOTALL)
            if ticker_match:
                ticker = ticker_match.group(1).strip()
                ticker_summaries[ticker] = _extract_summary(chunk)

    # Build rendered sections
    sections_html = []

    # Ticker sections (watchlist order, excluding MARKET)
    for ticker, articles in by_ticker.items():
        if ticker == "MARKET":
            continue
        summary = ticker_summaries.get(ticker, "No summary available.")
        links = _build_links(articles)
        sections_html.append(_TICKER_SECTION.format(
            TICKER=ticker,
            SUMMARY=summary,
            LINKS=links,
        ))

    # Market overview last
    market_articles = by_ticker.get("MARKET", [])
    sections_html.append(_MARKET_SECTION.format(
        SUMMARY=market_summary or "General market news is shown in the links below.",
        LINKS=_build_links(market_articles),
    ))

    html = _OUTER_TEMPLATE.format(
        DATE=today_str,
        TOTAL=metadata.get("total_articles", 0),
        SOURCES=", ".join(metadata.get("sources", [])),
        SECTIONS="\n".join(sections_html),
        TIMESTAMP=timestamp_str,
    )
    return html


def send_digest(config, html_body):
    email_cfg = config["email"]
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"{email_cfg['subject_prefix']} — {date.today().strftime('%B %d, %Y')}"
    msg["From"] = email_cfg["sender_address"]
    msg["To"] = email_cfg["recipient_address"]
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(email_cfg["smtp_host"], email_cfg["smtp_port"]) as server:
        server.ehlo()
        server.starttls()
        server.login(email_cfg["sender_address"], email_cfg["sender_app_password"])
        server.sendmail(
            email_cfg["sender_address"],
            email_cfg["recipient_address"],
            msg.as_string(),
        )
    logger.info(f"Email sent to {email_cfg['recipient_address']}")
