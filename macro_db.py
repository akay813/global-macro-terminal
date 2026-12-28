import sqlite3
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

DB_PATH = "macro_intel.db"
IST = timezone(timedelta(hours=5, minutes=30))

# Core Phase 1 Market & Cross-Border Indicators (100% Free, No API Key Required)
YF_INDICATORS = [
    ("US_10Y", "US 10Y Treasury Yield (%)", "USA", "Rates & Curve", "^TNX", True, 0.1),
    ("US_3M", "US 3M T-Bill Yield (%)", "USA", "Rates & Curve", "^IRX", True, 0.1),
    ("DXY", "US Dollar Index (DXY)", "Global", "FX & Flows", "DX-Y.NYB", True, 1.0),
    ("USD_INR", "USD / INR Exchange Rate", "India", "FX & Flows", "INR=X", True, 1.0),
    ("USD_JPY", "USD / JPY Exchange Rate", "Japan", "FX & Flows", "JPY=X", True, 1.0),
    ("USD_CNY", "USD / CNY Exchange Rate", "China", "FX & Flows", "CNY=X", True, 1.0),
    ("EUR_USD", "EUR / USD Exchange Rate", "Eurozone", "FX & Flows", "EURUSD=X", False, 1.0),
    ("BRENT", "Brent Crude Oil ($/bbl)", "Global", "Commodities", "BZ=F", True, 1.0),
    ("GOLD", "Gold Futures ($/oz)", "Global", "Commodities", "GC=F", False, 1.0),
    ("COPPER", "Copper Futures ($/lb)", "Global", "Commodities", "HG=F", False, 1.0),
    ("VIX", "CBOE VIX Volatility Index", "USA", "Risk & Structure", "^VIX", True, 1.0),
    ("SP500", "S&P 500 Index", "USA", "Equities", "^GSPC", False, 1.0),
    ("NIFTY50", "Nifty 50 Index", "India", "Equities", "^NSEI", False, 1.0),
    ("SP500_EQ", "S&P 500 Equal Weight (RSP)", "USA", "Risk & Structure", "RSP", False, 1.0),
]

# Core Phase 1 FRED Indicators (Activated automatically when FRED_API_KEY is added)
FRED_INDICATORS = [
    ("FED_BS", "Fed Balance Sheet Total Assets ($M)", "USA", "US Plumbing", "WALCL", False),
    ("FRED_TGA", "Treasury General Account ($M)", "USA", "US Plumbing", "WTREGEN", True),
    ("FRED_RRP", "Overnight Reverse Repo ($B)", "USA", "US Plumbing", "RRPONTSYD", True),
    ("HY_OAS", "US High-Yield Credit Spread (OAS %)", "USA", "Credit & Stress", "BAMLH0A0HYM2", True),
    ("BREAKEVEN_5Y5Y", "5Y5Y Forward Inflation Expectation (%)", "USA", "Inflation", "T5YIFR", True),
    ("NFCI", "Chicago Fed Financial Conditions (NFCI)", "USA", "Credit & Stress", "NFCI", True),
    ("JOLTS_QUITS", "US JOLTS Quits Rate (%)", "USA", "US Labor", "JTSQUR", True),
    ("US_UNRATE", "US Unemployment Rate (%)", "USA", "US Labor", "UNRATE", False),
    ("CORE_PCE", "US Core PCE Price Index", "USA", "Inflation", "PCEPILFE", True),
]


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS indicators_meta (
            indicator_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            country TEXT NOT NULL,
            category TEXT NOT NULL,
            source_api TEXT NOT NULL,
            series_code TEXT NOT NULL,
            higher_is_hawkish INTEGER DEFAULT 0,
            last_updated TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS macro_observations (
            indicator_id TEXT NOT NULL,
            obs_date TEXT NOT NULL,
            release_date TEXT NOT NULL,
            value REAL NOT NULL,
            z_score_5y REAL,
            PRIMARY KEY (indicator_id, obs_date)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS policy_news_log (
            news_id TEXT PRIMARY KEY,
            published_at TEXT NOT NULL,
            source TEXT NOT NULL,
            headline TEXT NOT NULL,
            url TEXT NOT NULL,
            summary TEXT,
            event_type TEXT,
            countries TEXT,
            macro_regime TEXT,
            transmission_channel TEXT,
            bullish_sectors TEXT,
            bearish_sectors TEXT,
            urgency INTEGER DEFAULT 2
        )
    """)
    conn.commit()
    conn.close()


def _upsert_series(conn, ind_id, name, country, category, source_api, series_code, higher_is_hawkish, df_vals: pd.DataFrame):
    if df_vals is None or df_vals.empty:
        return 0
    df_vals = df_vals.dropna(subset=["value"]).sort_values("obs_date").drop_duplicates("obs_date", keep="last")
    if df_vals.empty:
        return 0

    # Compute rolling 5-year (approx 1260 trading days or available window) Z-score
    s = df_vals["value"].astype(float)
    win = min(len(s), 1260)
    roll_mean = s.rolling(window=win, min_periods=min(20, len(s))).mean()
    roll_std = s.rolling(window=win, min_periods=min(20, len(s))).std().replace(0, np.nan)
    df_vals["z_score_5y"] = ((s - roll_mean) / roll_std).round(2)

    now_str = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.cursor()
    cur.execute("""
        INSERT OR REPLACE INTO indicators_meta
        (indicator_id, name, country, category, source_api, series_code, higher_is_hawkish, last_updated)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (ind_id, name, country, category, source_api, series_code, int(higher_is_hawkish), now_str))

    rows = [
        (ind_id, str(r["obs_date"])[:10], now_str[:10], float(r["value"]), None if pd.isna(r["z_score_5y"]) else float(r["z_score_5y"]))
        for _, r in df_vals.iterrows()
    ]
    cur.executemany("""
        INSERT OR REPLACE INTO macro_observations
        (indicator_id, obs_date, release_date, value, z_score_5y)
        VALUES (?, ?, ?, ?, ?)
    """, rows)
    conn.commit()
    return len(rows)


def sync_yfinance_data(years: int = 5) -> dict:
    init_db()
    conn = get_conn()
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=365 * years)
    stats = {"updated": 0, "errors": []}

    tickers = [x[4] for x in YF_INDICATORS]
    try:
        raw = yf.download(tickers, start=start_dt.strftime("%Y-%m-%d"), progress=False, auto_adjust=True)
        close_df = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw
    except Exception as e:
        conn.close()
        return {"updated": 0, "errors": [f"yfinance batch error: {e}"]}

    series_cache = {}
    for ind_id, name, country, category, ticker, hawkish, scale in YF_INDICATORS:
        try:
            if ticker in close_df.columns:
                s = close_df[ticker].dropna() * scale
                # ^TNX and ^IRX from yfinance are already in % (e.g. 4.25), only scale if > 20
                if ticker in ("^TNX", "^IRX") and len(s) > 0 and s.iloc[-1] < 1.0:
                    s = s * 10.0
                df_v = pd.DataFrame({"obs_date": s.index.strftime("%Y-%m-%d"), "value": s.values})
                _upsert_series(conn, ind_id, name, country, category, "yfinance", ticker, hawkish, df_v)
                series_cache[ind_id] = s
                stats["updated"] += 1
        except Exception as e:
            stats["errors"].append(f"{ind_id}: {e}")

    # Derived Institutional Ratios
    try:
        if "COPPER" in series_cache and "GOLD" in series_cache:
            cg = (series_cache["COPPER"] / series_cache["GOLD"] * 1000.0).dropna()
            df_cg = pd.DataFrame({"obs_date": cg.index.strftime("%Y-%m-%d"), "value": cg.values})
            _upsert_series(conn, "COPPER_GOLD", "Copper / Gold Ratio (x1000)", "Global", "Commodities", "Derived", "HG/GC", False, df_cg)
            stats["updated"] += 1
    except Exception:
        pass

    try:
        if "US_10Y" in series_cache and "US_3M" in series_cache:
            yc = (series_cache["US_10Y"] - series_cache["US_3M"]).dropna()
            df_yc = pd.DataFrame({"obs_date": yc.index.strftime("%Y-%m-%d"), "value": yc.values})
            _upsert_series(conn, "US_10Y_3M", "US 10Y − 3M Yield Curve (%)", "USA", "Rates & Curve", "Derived", "10Y-3M", False, df_yc)
            stats["updated"] += 1
    except Exception:
        pass

    conn.close()
    return stats


def sync_treasury_tga(days: int = 1095) -> int:
    """Fetches daily US Treasury General Account (TGA) balance directly from US Treasury Fiscal Data API (Free, No Key)."""
    init_db()
    start_str = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    url = (
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
        f"?filter=record_date:gte:{start_str}&page[size]=5000&sort=record_date"
    )
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        data = resp.json().get("data", [])
        rows = []
        for r in data:
            acct = str(r.get("account_type", "")).lower()
            if "closing balance" in acct or "treasury general account" in acct:
                bal = r.get("close_today_bal") or r.get("open_today_bal")
                if bal and bal != "null":
                    rows.append({"obs_date": r["record_date"], "value": float(bal) / 1000.0})  # Convert $M to $B
        if not rows:
            return 0
        df_v = pd.DataFrame(rows).drop_duplicates("obs_date", keep="last")
        conn = get_conn()
        cnt = _upsert_series(
            conn, "US_TGA_DAILY", "US Treasury General Account ($B)", "USA", "US Plumbing",
            "US Treasury DTS", "operating_cash_balance", True, df_v
        )
        conn.close()
        return cnt
    except Exception:
        return 0


def sync_fred_data(fred_api_key: str, years: int = 5) -> dict:
    if not fred_api_key:
        return {"updated": 0, "errors": ["No FRED API key provided"]}
    init_db()
    conn = get_conn()
    start_str = (datetime.now() - timedelta(days=365 * years)).strftime("%Y-%m-%d")
    stats = {"updated": 0, "errors": []}
    fred_cache = {}

    for ind_id, name, country, category, series_id, hawkish in FRED_INDICATORS:
        try:
            url = (
                f"https://api.stlouisfed.org/fred/series/observations"
                f"?series_id={series_id}&api_key={fred_api_key}&file_type=json&observation_start={start_str}"
            )
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            obs = resp.json().get("observations", [])
            rows = [
                {"obs_date": o["date"], "value": float(o["value"])}
                for o in obs if o.get("value") not in (".", None, "")
            ]
            if rows:
                df_v = pd.DataFrame(rows)
                _upsert_series(conn, ind_id, name, country, category, "FRED", series_id, hawkish, df_v)
                fred_cache[ind_id] = df_v.set_index("obs_date")["value"]
                stats["updated"] += 1
        except Exception as e:
            stats["errors"].append(f"{ind_id}: {e}")

    # Derived: US Net Liquidity = Fed Balance Sheet ($B) - TGA ($B) - ON RRP ($B)
    try:
        if all(k in fred_cache for k in ("FED_BS", "FRED_TGA", "FRED_RRP")):
            df_m = pd.concat([
                fred_cache["FED_BS"] / 1000.0,
                fred_cache["FRED_TGA"] / 1000.0,
                fred_cache["FRED_RRP"],
            ], axis=1, keys=["bs", "tga", "rrp"]).sort_index().ffill().dropna()
            net_liq = (df_m["bs"] - df_m["tga"] - df_m["rrp"]).dropna()
            df_nl = pd.DataFrame({"obs_date": net_liq.index, "value": net_liq.values})
            _upsert_series(conn, "US_NET_LIQ", "US Net Liquidity ($B)", "USA", "US Plumbing", "Derived (FRED)", "WALCL-TGA-RRP", False, df_nl)
            stats["updated"] += 1
    except Exception:
        pass

    conn.close()
    return stats


def load_latest_snapshot() -> pd.DataFrame:
    init_db()
    conn = get_conn()
    meta = pd.read_sql_query("SELECT * FROM indicators_meta", conn)
    if meta.empty:
        conn.close()
        return pd.DataFrame()

    obs = pd.read_sql_query("SELECT indicator_id, obs_date, value, z_score_5y FROM macro_observations ORDER BY obs_date", conn)
    conn.close()
    if obs.empty:
        return pd.DataFrame()

    rows = []
    for _, m in meta.iterrows():
        sub = obs[obs["indicator_id"] == m["indicator_id"]]
        if sub.empty:
            continue
        latest = sub.iloc[-1]
        val_now = float(latest["value"])
        # Approximate 1M (~21 obs) and 1Y (~252 obs) lookback
        val_1m = float(sub.iloc[-22]["value"]) if len(sub) > 22 else float(sub.iloc[0]["value"])
        val_1y = float(sub.iloc[-252]["value"]) if len(sub) > 252 else float(sub.iloc[0]["value"])
        chg_1m = ((val_now - val_1m) / abs(val_1m) * 100.0) if abs(val_1m) > 1e-9 else 0.0
        chg_1y = ((val_now - val_1y) / abs(val_1y) * 100.0) if abs(val_1y) > 1e-9 else 0.0

        rows.append({
            "indicator_id": m["indicator_id"],
            "Indicator": m["name"],
            "Country": m["country"],
            "Category": m["category"],
            "Source": m["source_api"],
            "Latest Date": latest["obs_date"],
            "Latest Value": round(val_now, 2),
            "1M Chg (%)": round(chg_1m, 2),
            "1Y Chg (%)": round(chg_1y, 2),
            "5Y Z-Score": None if pd.isna(latest["z_score_5y"]) else round(float(latest["z_score_5y"]), 2),
            "higher_is_hawkish": bool(m["higher_is_hawkish"]),
        })
    return pd.DataFrame(rows)


def load_indicator_history(indicator_ids: list[str]) -> pd.DataFrame:
    if not indicator_ids:
        return pd.DataFrame()
    conn = get_conn()
    placeholders = ",".join(["?"] * len(indicator_ids))
    df = pd.read_sql_query(
        f"SELECT indicator_id, obs_date, value, z_score_5y FROM macro_observations WHERE indicator_id IN ({placeholders}) ORDER BY obs_date",
        conn,
        params=indicator_ids,
    )
    conn.close()
    return df
