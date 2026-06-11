import json
import logging
import google.generativeai as genai

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a financial news analyst. You will receive a JSON object mapping stock tickers to lists of news articles (each with a title and description).

For each ticker, write a 3-5 sentence summary covering:
- Key themes in the news
- Overall sentiment (bullish, bearish, or neutral)
- Any notable events or announcements

Then write one overall market summary paragraph for the MARKET bucket (general news).

Output ONLY valid HTML using EXACTLY this structure — no extra text outside the tags:

<section class="ticker-section">
  <h2 class="ticker-symbol">TICKER</h2>
  <p class="ai-summary">Your summary here.</p>
</section>

Repeat a <section class="ticker-section"> block for every ticker key present in the input JSON.
If a MARKET key is present, output it last as:

<section class="market-overview">
  <h2>Market Overview</h2>
  <p class="ai-summary">Your overall summary here.</p>
</section>"""


def summarize(config, by_ticker):
    """Call Gemini to summarize articles grouped by ticker. Returns HTML string."""
    # Build trimmed input (title + description only, description capped at 300 chars)
    trimmed = {}
    for ticker, articles in by_ticker.items():
        trimmed[ticker] = [
            {
                "title": a["title"],
                "description": a["description"][:300],
            }
            for a in articles
        ]

    if not trimmed:
        logger.warning("No articles to summarize")
        return "<p>No articles found for today.</p>"

    user_message = (
        "Here are today's articles for the watchlist. Please summarize them.\n\n"
        f"<articles>\n{json.dumps(trimmed, indent=2)}\n</articles>"
    )

    genai.configure(api_key=config["api_keys"]["gemini"])
    model = genai.GenerativeModel(
        model_name=config["gemini"]["model"],
        system_instruction=SYSTEM_PROMPT,
    )
    response = model.generate_content(
        user_message,
        generation_config=genai.GenerationConfig(
            max_output_tokens=config["gemini"]["max_tokens"],
        ),
    )
    return response.text
