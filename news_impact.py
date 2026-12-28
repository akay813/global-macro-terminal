import hashlib
import json
from datetime import datetime, timezone
import feedparser
import pandas as pd
from macro_db import get_conn, init_db

RSS_FEEDS = [
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("RBI India", "https://www.rbi.org.in/pressreleases_rss.xml"),
    ("ECB Eurozone", "https://www.ecb.europa.eu/rss/press.html"),
    ("Global Macro Wires", "https://news.google.com/rss/search?q=(Federal+Reserve+OR+RBI+OR+US+Treasury+OR+tariffs+OR+inflation+OR+yields)+when:3d&hl=en-US&gl=US&ceid=US:en"),
    ("India Macro & Policy", "https://news.google.com/rss/search?q=(RBI+liquidity+OR+India+GDP+OR+USD+INR+OR+FII+flows+OR+India+tariffs)+when:3d&hl=en-IN&gl=IN&ceid=IN:en"),
]


def _rule_based_classify(headline: str, source: str) -> dict:
    h = headline.lower()
    countries = []
    if any(k in h for k in ("fed", "fomc", "treasury", "us ", "u.s.", "dollar", "powell", "cpi", "pce")):
        countries.append("USA")
    if any(k in h for k in ("rbi", "india", "rupee", "inr", "fii", "sebi", "nifty", "gst")):
        countries.append("India")
    if any(k in h for k in ("ecb", "euro", "germany", "france")):
        countries.append("Eurozone")
    if any(k in h for k in ("boj", "japan", "yen", "jgb")):
        countries.append("Japan")
    if any(k in h for k in ("china", "pboc", "yuan", "beijing")):
        countries.append("China")
    if not countries:
        countries = ["Global"]

    if any(k in h for k in ("tariff", "section 301", "trade war", "sanction", "export control", "duty")):
        return {
            "event_type": "Tariff & Trade",
            "countries": ", ".join(countries),
            "macro_regime": "Trade Friction / Cost-Push",
            "transmission_channel": "Cross-border margins & FX volatility",
            "bullish_sectors": "Domestic Industrials, Defense, Generic Pharma",
            "bearish_sectors": "Export Chemicals, Textiles, Global Auto Supply",
            "urgency": 4,
            "summary": "Trade policy headline with direct sector margin dispersion.",
        }
    if any(k in h for k in ("hike", "hawkish", "tighten", "inflation", "yield", "hotter", "deficit")):
        return {
            "event_type": "Monetary Policy",
            "countries": ", ".join(countries),
            "macro_regime": "Liquidity Tightening / Hawkish",
            "transmission_channel": "Real yields up, DXY stronger, EM FX pressure",
            "bullish_sectors": "Energy, Cash-Rich Financials, USD Earners",
            "bearish_sectors": "Long-Duration Tech, NBFCs, Real Estate",
            "urgency": 4,
            "summary": "Hawkish rate or inflation signal pressuring duration multiples.",
        }
    if any(k in h for k in ("cut", "dovish", "stimulus", "liquidity", "omo", "easing", "injection")):
        return {
            "event_type": "Monetary Policy",
            "countries": ", ".join(countries),
            "macro_regime": "Liquidity Easing / Risk-On",
            "transmission_channel": "Discount rates lower, credit spreads tighter",
            "bullish_sectors": "US Tech, Indian Financials, Growth Equities, Gold",
            "bearish_sectors": "Short-Duration Cash Proxies",
            "urgency": 4,
            "summary": "Supportive liquidity or easing signal for risk assets.",
        }
    if any(k in h for k in ("oil", "crude", "opec", "energy", "gulf", "shipping")):
        return {
            "event_type": "Commodities & Energy",
            "countries": ", ".join(countries),
            "macro_regime": "Energy Shock Watch",
            "transmission_channel": "Brent crude -> India CAD & global headline CPI",
            "bullish_sectors": "Upstream Energy, Defense, Shipping",
            "bearish_sectors": "Airlines, Paints, OMCs, European Chemicals",
            "urgency": 3,
            "summary": "Energy supply/price development impacting inflation and CAD.",
        }
    return {
        "event_type": "Macro Update",
        "countries": ", ".join(countries),
        "macro_regime": "Neutral / Monitoring",
        "transmission_channel": "General macro sentiment",
        "bullish_sectors": "Quality Large-Caps",
        "bearish_sectors": "None Immediate",
        "urgency": 2,
        "summary": f"Official/wire release from {source}.",
    }


def _gemini_classify_batch(items: list[dict], api_key: str) -> dict[str, dict]:
    if not api_key or not items:
        return {}
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        lines = [f"[{i['news_id']}] ({i['source']}) {i['headline']}" for i in items]
        prompt = (
            "You are a Chief Macro Strategist for a $30bn US-India-Global fund. "
            "Analyze each headline and return a JSON array of objects with exact keys: "
            "news_id, event_type, countries, macro_regime, transmission_channel, "
            "bullish_sectors, bearish_sectors, urgency (integer 1-5), summary (1 crisp sentence).\n\n"
            + "\n".join(lines)
        )
        schema = {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "news_id": {"type": "STRING"},
                    "event_type": {"type": "STRING"},
                    "countries": {"type": "STRING"},
                    "macro_regime": {"type": "STRING"},
                    "transmission_channel": {"type": "STRING"},
                    "bullish_sectors": {"type": "STRING"},
                    "bearish_sectors": {"type": "STRING"},
                    "urgency": {"type": "INTEGER"},
                    "summary": {"type": "STRING"},
                },
                "required": [
                    "news_id", "event_type", "countries", "macro_regime",
                    "transmission_channel", "bullish_sectors", "bearish_sectors",
                    "urgency", "summary"
                ],
            },
        }
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.1,
            ),
        )
        parsed = json.loads(resp.text)
        return {str(x["news_id"]): x for x in parsed}
    except Exception:
        return {}


def fetch_and_score_news(gemini_api_key: str = "", max_per_feed: int = 8) -> int:
    init_db()
    conn = get_conn()
    existing_ids = set(r[0] for r in conn.execute("SELECT news_id FROM policy_news_log").fetchall())

    new_items = []
    seen_titles = set()
    for source, url in RSS_FEEDS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:max_per_feed]:
                title = str(entry.get("title", "")).strip()
                link = str(entry.get("link", "")).strip()
                if not title or title.lower() in seen_titles:
                    continue
                seen_titles.add(title.lower())
                nid = hashlib.md5(title.lower().encode("utf-8")).hexdigest()[:12]
                if nid in existing_ids:
                    continue
                pub = entry.get("published", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))
                new_items.append({
                    "news_id": nid,
                    "published_at": str(pub)[:25],
                    "source": source,
                    "headline": title,
                    "url": link,
                })
        except Exception:
            continue

    if not new_items:
        conn.close()
        return 0

    ai_map = _gemini_classify_batch(new_items[:20], gemini_api_key) if gemini_api_key else {}

    rows = []
    for item in new_items:
        meta = ai_map.get(item["news_id"]) or _rule_based_classify(item["headline"], item["source"])
        rows.append((
            item["news_id"],
            item["published_at"],
            item["source"],
            item["headline"],
            item["url"],
            meta.get("summary", ""),
            meta.get("event_type", "Macro Update"),
            meta.get("countries", "Global"),
            meta.get("macro_regime", "Neutral"),
            meta.get("transmission_channel", ""),
            meta.get("bullish_sectors", ""),
            meta.get("bearish_sectors", ""),
            int(meta.get("urgency", 2)),
        ))

    conn.executemany("""
        INSERT OR REPLACE INTO policy_news_log
        (news_id, published_at, source, headline, url, summary, event_type, countries,
         macro_regime, transmission_channel, bullish_sectors, bearish_sectors, urgency)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, rows)
    conn.commit()
    conn.close()
    return len(rows)


def load_news_feed(limit: int = 50) -> pd.DataFrame:
    init_db()
    conn = get_conn()
    df = pd.read_sql_query(
        "SELECT * FROM policy_news_log ORDER BY urgency DESC, published_at DESC LIMIT ?",
        conn,
        params=(limit,),
    )
    conn.close()
    return df
