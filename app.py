from datetime import datetime, timedelta, timezone
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from macro_db import (
    init_db,
    load_indicator_history,
    load_latest_snapshot,
    sync_fred_data,
    sync_treasury_tga,
    sync_yfinance_data,
)
from news_impact import fetch_and_score_news, load_news_feed

IST = timezone(timedelta(hours=5, minutes=30))

st.set_page_config(
    page_title="Global Macro Intelligence Terminal",
    page_icon="🌐",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Institutional Dark Fintech CSS
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    }
    .stApp {
        background: radial-gradient(circle at 12% 0%, rgba(56, 189, 248, 0.08), transparent 35%),
                    radial-gradient(circle at 88% 10%, rgba(16, 185, 129, 0.07), transparent 35%),
                    #070b14;
        color: #f1f5f9;
    }
    .block-container {
        padding-top: 1.4rem;
        padding-bottom: 2.5rem;
        max-width: 1280px;
    }
    header[data-testid="stHeader"] {
        background: transparent;
    }
    .hero-banner {
        background: linear-gradient(135deg, rgba(17, 24, 39, 0.92) 0%, rgba(15, 23, 42, 0.85) 100%);
        border: 1px solid rgba(148, 163, 184, 0.14);
        border-radius: 20px;
        padding: 24px 28px;
        margin-bottom: 20px;
        box-shadow: 0 20px 45px rgba(0, 0, 0, 0.45);
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 16px;
    }
    .hero-title {
        font-size: 1.65rem;
        font-weight: 800;
        letter-spacing: -0.025em;
        color: #f8fafc;
        margin: 0;
    }
    .hero-sub {
        font-size: 0.88rem;
        color: #94a3b8;
        margin-top: 4px;
    }
    .regime-badge {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 8px 16px;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 700;
        letter-spacing: 0.06em;
        text-transform: uppercase;
    }
    .regime-riskon {
        background: rgba(16, 185, 129, 0.14);
        border: 1px solid rgba(16, 185, 129, 0.4);
        color: #34d399;
    }
    .regime-caution {
        background: rgba(245, 158, 11, 0.14);
        border: 1px solid rgba(245, 158, 11, 0.4);
        color: #fbbf24;
    }
    .regime-stress {
        background: rgba(239, 68, 68, 0.14);
        border: 1px solid rgba(239, 68, 68, 0.4);
        color: #f87171;
    }
    .kpi-card {
        background: linear-gradient(155deg, rgba(30, 41, 59, 0.65), rgba(15, 23, 42, 0.85));
        border: 1px solid rgba(148, 163, 184, 0.12);
        border-radius: 16px;
        padding: 18px 20px;
        margin-bottom: 14px;
        transition: border-color 0.2s ease, transform 0.2s ease;
    }
    .kpi-card:hover {
        border-color: rgba(56, 189, 248, 0.35);
    }
    .kpi-top {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 8px;
    }
    .kpi-name {
        font-size: 0.74rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        color: #94a3b8;
    }
    .z-pill {
        font-size: 0.7rem;
        font-weight: 700;
        padding: 2px 8px;
        border-radius: 999px;
        background: rgba(148, 163, 184, 0.14);
        color: #cbd5e1;
    }
    .z-hot { background: rgba(239, 68, 68, 0.18); color: #f87171; }
    .z-cool { background: rgba(16, 185, 129, 0.18); color: #34d399; }
    .kpi-val {
        font-size: 1.75rem;
        font-weight: 800;
        color: #f8fafc;
        font-variant-numeric: tabular-nums;
        line-height: 1.1;
    }
    .kpi-foot {
        margin-top: 8px;
        font-size: 0.78rem;
        color: #94a3b8;
        font-variant-numeric: tabular-nums;
    }
    .pos { color: #34d399; font-weight: 600; }
    .neg { color: #f87171; font-weight: 600; }
    .news-card {
        background: linear-gradient(155deg, rgba(17, 24, 39, 0.85), rgba(15, 23, 42, 0.92));
        border: 1px solid rgba(148, 163, 184, 0.13);
        border-left: 4px solid #38bdf8;
        border-radius: 14px;
        padding: 18px 20px;
        margin-bottom: 14px;
    }
    .news-urgent { border-left-color: #ef4444; }
    .news-med { border-left-color: #f59e0b; }
    .news-meta {
        font-size: 0.74rem;
        color: #94a3b8;
        margin-bottom: 6px;
        display: flex;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 8px;
    }
    .news-title {
        font-size: 1.02rem;
        font-weight: 700;
        color: #f8fafc;
        margin-bottom: 8px;
        line-height: 1.35;
    }
    .news-title a {
        color: #f8fafc;
        text-decoration: none;
    }
    .news-title a:hover {
        color: #38bdf8;
    }
    .pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 10px;
    }
    .tag-bull {
        background: rgba(16, 185, 129, 0.14);
        border: 1px solid rgba(16, 185, 129, 0.3);
        color: #34d399;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.74rem;
        font-weight: 600;
    }
    .tag-bear {
        background: rgba(239, 68, 68, 0.14);
        border: 1px solid rgba(239, 68, 68, 0.3);
        color: #f87171;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.74rem;
        font-weight: 600;
    }
    .tag-info {
        background: rgba(56, 189, 248, 0.14);
        border: 1px solid rgba(56, 189, 248, 0.3);
        color: #7dd3fc;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.74rem;
        font-weight: 600;
    }
    .section-hdr {
        font-size: 0.82rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.09em;
        color: #64748b;
        margin: 18px 0 10px 0;
    }
</style>
""", unsafe_allow_html=True)

init_db()

# Read optional API keys from Streamlit Secrets
FRED_KEY = st.secrets.get("FRED_API_KEY", "")
GEMINI_KEY = st.secrets.get("GEMINI_API_KEY", "")

# Sidebar Controls
with st.sidebar:
    st.markdown("### ⚙️ Data & Engine Controls")
    st.caption("Market & US Treasury TGA data work with zero keys. Add free FRED & Gemini keys in Streamlit Secrets for full plumbing + AI news scoring.")
    st.write(f"**FRED API:** {'🟢 Connected' if FRED_KEY else '⚪ Optional (Add in Secrets)'}")
    st.write(f"**Gemini AI:** {'🟢 Connected' if GEMINI_KEY else '⚪ Rule-Based Fallback'}")
    st.divider()
    if st.button("🔄 Sync All Macro Data Now", use_container_width=True, type="primary"):
        with st.spinner("Syncing Markets, US Treasury TGA & FRED..."):
            sync_yfinance_data(years=5)
            sync_treasury_tga(days=1095)
            if FRED_KEY:
                sync_fred_data(FRED_KEY, years=5)
        st.success("Database synced!")
        st.rerun()

    if st.button("📰 Fetch & Score Live News", use_container_width=True):
        with st.spinner("Fetching official central bank & macro wires..."):
            added = fetch_and_score_news(GEMINI_KEY)
        st.success(f"Processed {added} new macro wires!")
        st.rerun()

# Auto-seed database on very first launch
snap_df = load_latest_snapshot()
if snap_df.empty:
    with st.spinner("Initializing 5-year Global Macro Database (first-time setup)..."):
        sync_yfinance_data(years=5)
        sync_treasury_tga(days=1095)
        if FRED_KEY:
            sync_fred_data(FRED_KEY, years=5)
        fetch_and_score_news(GEMINI_KEY)
    snap_df = load_latest_snapshot()

news_df = load_news_feed(limit=60)

# Compute Overall Macro Regime Badge
vix_val = snap_df.loc[snap_df["indicator_id"] == "VIX", "Latest Value"].values
dxy_z = snap_df.loc[snap_df["indicator_id"] == "DXY", "5Y Z-Score"].values
vix_num = float(vix_val[0]) if len(vix_val) else 15.0
dxy_z_num = float(dxy_z[0]) if len(dxy_z) and pd.notna(dxy_z[0]) else 0.0

if vix_num >= 24 or dxy_z_num >= 1.5:
    regime_cls, regime_txt = "regime-stress", "🔴 RISK-OFF / LIQUIDITY STRESS"
elif vix_num >= 18 or dxy_z_num >= 0.8:
    regime_cls, regime_txt = "regime-caution", "🟡 CAUTION / TIGHTENING BIAS"
else:
    regime_cls, regime_txt = "regime-riskon", "🟢 CONSTRUCTIVE / RISK-ON"

now_ist = datetime.now(IST).strftime("%d %b %Y • %H:%M IST")

# Top Hero Banner
st.markdown(f"""
<div class="hero-banner">
    <div>
        <div class="hero-title">Global Macro Intelligence Terminal</div>
        <div class="hero-sub">US Plumbing • India & Global FX • Commodities • Live Policy-to-Sector Impact Engine &nbsp;|&nbsp; {now_ist}</div>
    </div>
    <div class="regime-badge {regime_cls}">{regime_txt}</div>
</div>
""", unsafe_allow_html=True)

# Top Action Bar
act1, act2, act3 = st.columns([6, 2, 2])
with act2:
    if st.button("🔄 Refresh Markets", use_container_width=True):
        with st.spinner("Updating..."):
            sync_yfinance_data(years=5)
            sync_treasury_tga(days=1095)
            if FRED_KEY:
                sync_fred_data(FRED_KEY, years=5)
        st.rerun()
with act3:
    if st.button("📰 Refresh News", use_container_width=True):
        with st.spinner("Scanning wires..."):
            fetch_and_score_news(GEMINI_KEY)
        st.rerun()

tab_cmd, tab_db, tab_news, tab_port = st.tabs([
    "📊 Command Center",
    "🗄️ Historical Database & Z-Scores",
    "⚡ Live News & Impact Engine",
    "🧭 Portfolio Exposure Overlay",
])

# ─── TAB 1: COMMAND CENTER ────────────────────────────────────────────────────
with tab_cmd:
    st.markdown('<div class="section-hdr">Core Cross-Border Pulse</div>', unsafe_allow_html=True)
    priority_ids = ["US_10Y", "DXY", "USD_INR", "BRENT", "VIX", "COPPER_GOLD", "US_TGA_DAILY", "US_NET_LIQ"]
    cards_df = snap_df[snap_df["indicator_id"].isin(priority_ids)].copy()
    cards_df["sort_idx"] = cards_df["indicator_id"].apply(lambda x: priority_ids.index(x))
    cards_df = cards_df.sort_values("sort_idx")

    cols = st.columns(4)
    for idx, (_, row) in enumerate(cards_df.iterrows()):
        with cols[idx % 4]:
            z = row["5Y Z-Score"]
            z_str = f"Z: {z:+.2f}" if pd.notna(z) else "Z: —"
            z_cls = "z-hot" if (pd.notna(z) and abs(z) >= 1.5) else ("z-cool" if (pd.notna(z) and abs(z) < 0.5) else "")
            c1m = row["1M Chg (%)"]
            c1m_cls = "pos" if c1m >= 0 else "neg"
            st.markdown(f"""
            <div class="kpi-card">
                <div class="kpi-top">
                    <span class="kpi-name">{row['Indicator']}</span>
                    <span class="z-pill {z_cls}">{z_str}</span>
                </div>
                <div class="kpi-val">{row['Latest Value']:,.2f}</div>
                <div class="kpi-foot">1M: <span class="{c1m_cls}">{c1m:+.2f}%</span> &nbsp;•&nbsp; 1Y: {row['1Y Chg (%)']:+.1f}%</div>
            </div>
            """, unsafe_allow_html=True)

    st.markdown('<div class="section-hdr">Multi-Asset Regime Comparison (Indexed = 100)</div>', unsafe_allow_html=True)
    avail_map = dict(zip(snap_df["Indicator"], snap_df["indicator_id"]))
    default_picks = [k for k in ["US Dollar Index (DXY)", "USD / INR Exchange Rate", "Brent Crude Oil ($/bbl)", "S&P 500 Index", "Nifty 50 Index"] if k in avail_map]
    selected_names = st.multiselect("Compare Series", options=list(avail_map.keys()), default=default_picks[:4], label_visibility="collapsed")

    if selected_names:
        sel_ids = [avail_map[n] for n in selected_names]
        hist_df = load_indicator_history(sel_ids)
        if not hist_df.empty:
            piv = hist_df.pivot(index="obs_date", columns="indicator_id", values="value").ffill().dropna()
            piv = piv.tail(252)  # Last 1 year
            norm = (piv / piv.iloc[0]) * 100.0
            fig = go.Figure()
            palette = ["#38bdf8", "#34d399", "#fbbf24", "#f472b6", "#a78bfa"]
            id_to_name = {v: k for k, v in avail_map.items()}
            for i, col in enumerate(norm.columns):
                fig.add_trace(go.Scatter(
                    x=norm.index, y=norm[col], mode="lines",
                    name=id_to_name.get(col, col),
                    line=dict(width=2.4, color=palette[i % len(palette)]),
                ))
            fig.update_layout(
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(15,23,42,0.55)",
                height=380,
                margin=dict(l=10, r=10, t=20, b=10),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
                yaxis_title="Indexed (1Y Start = 100)",
            )
            st.plotly_chart(fig, use_container_width=True)

# ─── TAB 2: HISTORICAL DATABASE & Z-SCORES ───────────────────────────────────
with tab_db:
    f1, f2 = st.columns(2)
    with f1:
        countries = ["All"] + sorted(snap_df["Country"].unique().tolist())
        sel_country = st.selectbox("Filter by Region", countries)
    with f2:
        cats = ["All"] + sorted(snap_df["Category"].unique().tolist())
        sel_cat = st.selectbox("Filter by Pillar", cats)

    filtered = snap_df.copy()
    if sel_country != "All":
        filtered = filtered[filtered["Country"] == sel_country]
    if sel_cat != "All":
        filtered = filtered[filtered["Category"] == sel_cat]

    disp_cols = ["Indicator", "Country", "Category", "Latest Date", "Latest Value", "1M Chg (%)", "1Y Chg (%)", "5Y Z-Score", "Source"]
    st.dataframe(filtered[disp_cols], use_container_width=True, hide_index=True)

    st.download_button(
        "⬇️ Export Snapshot CSV",
        data=filtered[disp_cols].to_csv(index=False).encode("utf-8"),
        file_name=f"macro_snapshot_{datetime.now(IST).strftime('%Y%m%d')}.csv",
        mime="text/csv",
    )

    st.markdown('<div class="section-hdr">Deep-Dive Single Indicator History</div>', unsafe_allow_html=True)
    pick_one = st.selectbox("Select Indicator to Inspect", options=filtered["Indicator"].tolist() if not filtered.empty else snap_df["Indicator"].tolist())
    if pick_one:
        pid = avail_map[pick_one]
        h1 = load_indicator_history([pid])
        if not h1.empty:
            fig2 = go.Figure()
            fig2.add_trace(go.Scatter(
                x=h1["obs_date"], y=h1["value"], mode="lines",
                name=pick_one, line=dict(color="#38bdf8", width=2.2),
                fill="tozeroy", fillcolor="rgba(56, 189, 248, 0.08)",
            ))
            fig2.update_layout(
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(15,23,42,0.55)",
                height=340,
                margin=dict(l=10, r=10, t=20, b=10),
            )
            st.plotly_chart(fig2, use_container_width=True)

# ─── TAB 3: LIVE NEWS & IMPACT ENGINE ────────────────────────────────────────
with tab_news:
    n1, n2 = st.columns([2, 1])
    with n1:
        region_filter = st.multiselect("Filter Countries", ["USA", "India", "Eurozone", "Japan", "China", "Global"], default=[])
    with n2:
        min_urg = st.slider("Minimum Urgency", 1, 5, 2)

    ndf = news_df.copy()
    if not ndf.empty:
        ndf = ndf[ndf["urgency"] >= min_urg]
        if region_filter:
            ndf = ndf[ndf["countries"].apply(lambda c: any(r in str(c) for r in region_filter))]

    if ndf.empty:
        st.info("No matching wires yet. Tap 'Refresh News' above to scan live central bank and macro feeds.")
    else:
        for _, r in ndf.iterrows():
            u = int(r["urgency"])
            card_cls = "news-urgent" if u >= 4 else ("news-med" if u == 3 else "")
            st.markdown(f"""
            <div class="news-card {card_cls}">
                <div class="news-meta">
                    <span><strong>{r['source']}</strong> &nbsp;•&nbsp; {r['published_at']}</span>
                    <span>Urgency: <strong>{u}/5</strong> &nbsp;•&nbsp; {r['countries']}</span>
                </div>
                <div class="news-title"><a href="{r['url']}" target="_blank">{r['headline']}</a></div>
                <div style="font-size:0.86rem; color:#cbd5e1; margin-bottom:6px;">{r['summary']}</div>
                <div style="font-size:0.8rem; color:#94a3b8;"><strong>Transmission:</strong> {r['transmission_channel']}</div>
                <div class="pill-row">
                    <span class="tag-info">{r['macro_regime']}</span>
                    <span class="tag-bull">▲ {r['bullish_sectors']}</span>
                    <span class="tag-bear">▼ {r['bearish_sectors']}</span>
                </div>
            </div>
            """, unsafe_allow_html=True)

# ─── TAB 4: PORTFOLIO EXPOSURE OVERLAY ───────────────────────────────────────
with tab_port:
    st.markdown('<div class="section-hdr">Map Live Macro Alerts to Your Mandate</div>', unsafe_allow_html=True)
    p1, p2, p3, p4 = st.columns(4)
    w_us = p1.slider("USA Allocation (%)", 0, 100, 50)
    w_in = p2.slider("India Allocation (%)", 0, 100, 30)
    w_eu = p3.slider("Eurozone / UK (%)", 0, 100, 10)
    w_as = p4.slider("Japan / China / EM (%)", 0, 100, 10)

    total_w = w_us + w_in + w_eu + w_as
    if total_w != 100:
        st.warning(f"Current allocation sums to {total_w}%. Adjust to 100% for exact weighting.")

    if not news_df.empty:
        high_alerts = news_df[news_df["urgency"] >= 4].head(8)
        st.markdown('<div class="section-hdr">High-Urgency Wires Affecting Your Core Regions</div>', unsafe_allow_html=True)
        if high_alerts.empty:
            st.success("No Urgency 4–5 macro shocks detected in the latest scan.")
        else:
            st.dataframe(
                high_alerts[["published_at", "countries", "macro_regime", "headline", "bullish_sectors", "bearish_sectors"]],
                use_container_width=True,
                hide_index=True,
            )
