"""
Aktien-Scanner v2: Suche nach Firmennamen, Watchlist (bleibt im Browser gespeichert),
Karten-Übersicht und dunkles Design.
Score = grobes Ranking aus Trend, Insider-Käufen und News. Keine Prognose, keine Anlageberatung.
"""
import hashlib
import html
import json

import pandas as pd
import streamlit as st
import yfinance as yf
from streamlit_js_eval import streamlit_js_eval

st.set_page_config(page_title="Scanner", page_icon="📈", layout="centered")

# ---------- Design ----------
st.markdown(
    """
<style>
header[data-testid="stHeader"], footer, #MainMenu {visibility:hidden; height:0;}
.stApp {background: radial-gradient(1200px 600px at 10% -10%, #1b2440 0%, #0b0f19 55%);}
.block-container {padding-top: 1.2rem; max-width: 560px;}
.stApp, .stApp p, .stApp label, .stApp span, .stApp li, .stApp h1, .stApp h2, .stApp h3 {color:#e6e9f0;}
.stApp [data-testid="stCaptionContainer"] p {color:#8b93a7;}
.hero {margin: 0 0 14px 0;}
.hero h1 {font-size: 1.9rem; margin:0; letter-spacing:-0.5px;}
.hero p {color:#8b93a7; margin:2px 0 0 0; font-size:.9rem;}
.card {background: linear-gradient(145deg,#161c2e,#11162a); border:1px solid #232b45; border-radius:18px; padding:14px 16px; margin:10px 0 2px 0;}
.row {display:flex; justify-content:space-between; align-items:center; gap:10px;}
.name {font-weight:650; font-size:1.02rem; line-height:1.2;}
.tick {color:#8b93a7; font-size:.8rem; margin-top:2px;}
.price {font-size:1.35rem; font-weight:700; margin-top:10px;}
.chg {font-size:.9rem; font-weight:600;}
.badge {min-width:42px; text-align:center; padding:6px 10px; border-radius:12px; font-weight:800; color:#0b0f19;}
.pill {display:inline-block; background:#1b2340; border:1px solid #2a3558; border-radius:999px; padding:3px 10px; margin:4px 6px 0 0; font-size:.78rem; color:#c8cee0;}
.top {background: linear-gradient(135deg,#1f3a2f,#14202e); border:1px solid #2c5a45; border-radius:18px; padding:14px 16px; margin-bottom:6px;}
.top small {color:#8fd5b0; letter-spacing:.08em; font-size:.7rem; font-weight:700;}
.stat {background:#11162a; border:1px solid #232b45; border-radius:14px; padding:10px 12px; flex:1;}
.stat b {display:block; font-size:1.15rem;}
.stat span {color:#8b93a7; font-size:.75rem;}
.stTabs [data-baseweb="tab-list"] {gap:6px;}
.stTabs [data-baseweb="tab"] {background:#11162a; border-radius:12px; padding:8px 16px; border:1px solid #232b45;}
.stTabs [aria-selected="true"] {background:#2a3a6b !important;}
div.stButton > button {border-radius:12px; border:1px solid #2a3558; background:#1b2340; color:#e6e9f0;}
div.stButton > button:hover {border-color:#5b7cff; color:#fff;}
div[data-testid="stExpander"] {border:1px solid #232b45; border-radius:14px; background:#0f1424;}
.stTextInput input {background:#11162a; color:#e6e9f0; border-radius:12px; border:1px solid #232b45;}
</style>
""",
    unsafe_allow_html=True,
)

GREEN, RED, AMBER = "#37d67a", "#ff5c6c", "#ffc247"
POS = ["beat", "surge", "record", "upgrade", "growth", "profit", "raises", "strong", "wins"]
NEG = ["miss", "plunge", "downgrade", "lawsuit", "probe", "cuts", "weak", "loss", "recall"]
EXAMPLE = [
    {"symbol": "AAPL", "name": "Apple"},
    {"symbol": "NVDA", "name": "NVIDIA"},
    {"symbol": "SAP.DE", "name": "SAP"},
    {"symbol": "ASML.AS", "name": "ASML"},
    {"symbol": "MSFT", "name": "Microsoft"},
]

# ---------- Watchlist (im Browser gespeichert) ----------
if "wl" not in st.session_state:
    stored = streamlit_js_eval(
        js_expressions="localStorage.getItem('scanner_wl') || '[]'", key="ls_get"
    )
    if stored is None:
        st.caption("Lade deine Watchlist ...")
        st.stop()
    try:
        st.session_state["wl"] = json.loads(stored)
    except Exception:
        st.session_state["wl"] = []


def add(sym, name):
    if sym not in [w["symbol"] for w in st.session_state["wl"]]:
        st.session_state["wl"].append({"symbol": sym, "name": name})


def remove(sym):
    st.session_state["wl"] = [w for w in st.session_state["wl"] if w["symbol"] != sym]


def load_example():
    st.session_state["wl"] = list(EXAMPLE)


# ---------- Analyse ----------
def clip(x, lo=-1.0, hi=1.0):
    return max(lo, min(hi, x))


def headlines(tk, n=8):
    out = []
    try:
        for item in (tk.news or [])[:n]:
            t = item.get("content", {}).get("title") or item.get("title") or ""
            if t:
                out.append(t)
    except Exception:
        pass
    return out


def insider(tk, days=90):
    try:
        df = tk.insider_transactions
        if df is None or df.empty:
            return 0.0, 0
        df = df.copy()
        df["Start Date"] = pd.to_datetime(df["Start Date"], errors="coerce")
        df = df[df["Start Date"] >= pd.Timestamp.now() - pd.Timedelta(days=days)]
        text = df["Text"].fillna("").str.lower()
        b, s = text.str.contains("purchase").sum(), text.str.contains("sale").sum()
        return (clip((b - s) / (b + s)) if b + s else 0.0), int(b - s)
    except Exception:
        return 0.0, 0


@st.cache_data(ttl=900, show_spinner=False)
def analyze(sym):
    tk = yf.Ticker(sym)
    hist = tk.history(period="1y")
    close = hist["Close"].dropna() if not hist.empty else pd.Series(dtype=float)
    if len(close) < 5:
        return None
    price = float(close.iloc[-1])
    day = (price / float(close.iloc[-2]) - 1) * 100
    if len(close) >= 200:
        ma50, ma200 = close.tail(50).mean(), close.tail(200).mean()
        mom = price / close.iloc[-63] - 1
        trend = clip((0.4 if price > ma50 else -0.4) + (0.3 if ma50 > ma200 else -0.3) + clip(mom * 2) * 0.3)
    else:
        mom, trend = 0.0, 0.0
    ins, net = insider(tk)
    titles = headlines(tk)
    news = 0.0
    if titles:
        s = sum(sum(w in t.lower() for w in POS) - sum(w in t.lower() for w in NEG) for t in titles)
        news = clip(s / len(titles))
    score = round((0.5 * trend + 0.3 * ins + 0.2 * news + 1) * 50)
    try:
        cur = tk.fast_info.get("currency") or ""
    except Exception:
        cur = ""
    return {
        "price": price, "day": day, "mom": mom * 100, "trend": trend, "insider": ins,
        "net": net, "news": news, "score": score, "titles": titles, "cur": cur,
        "close": close,
    }


def spark(vals, color):
    v = list(vals)[-40:]
    lo, hi = min(v), max(v)
    span = (hi - lo) or 1
    pts = " ".join(f"{i * 120 / (len(v) - 1):.1f},{34 - (x - lo) / span * 30:.1f}" for i, x in enumerate(v))
    return (f'<svg width="120" height="36" viewBox="0 0 120 36"><polyline fill="none" stroke="{color}" '
            f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="{pts}"/></svg>')


def badge_color(score):
    return GREEN if score >= 65 else AMBER if score >= 45 else RED


def label(score):
    return "Stark" if score >= 65 else "Neutral" if score >= 45 else "Schwach"


def card(item, d):
    c = GREEN if d["day"] >= 0 else RED
    arrow = "▲" if d["day"] >= 0 else "▼"
    return (
        f'<div class="card"><div class="row"><div><div class="name">{html.escape(item["name"])}</div>'
        f'<div class="tick">{html.escape(item["symbol"])}</div></div>'
        f'<div class="badge" style="background:{badge_color(d["score"])}">{d["score"]}</div></div>'
        f'<div class="row"><div><div class="price">{d["price"]:,.2f} {html.escape(d["cur"])}</div>'
        f'<div class="chg" style="color:{c}">{arrow} {abs(d["day"]):.2f}% heute</div></div>'
        f'{spark(d["close"], c)}</div></div>'
    )


# ---------- UI ----------
st.markdown(
    '<div class="hero"><h1>📈 Scanner</h1><p>Deine Watchlist, Trend, Insider &amp; News auf einen Blick</p></div>',
    unsafe_allow_html=True,
)
tab_watch, tab_search = st.tabs(["⭐ Watchlist", "🔍 Suche"])

with tab_watch:
    wl = st.session_state["wl"]
    if not wl:
        st.info("Deine Watchlist ist noch leer. Suche im Tab „Suche“ nach Firmen oder starte mit ein paar Beispielen.")
        st.button("Beispiel-Liste laden", on_click=load_example, use_container_width=True)
    else:
        with st.spinner("Lade Daten ..."):
            data = [(w, analyze(w["symbol"])) for w in wl]
        ok = [(w, d) for w, d in data if d]
        for w, d in data:
            if not d:
                st.warning(f"Keine Daten für {w['symbol']}")
                st.button("Entfernen", key=f"bad_{w['symbol']}", on_click=remove, args=(w["symbol"],))

        if ok:
            best_w, best_d = max(ok, key=lambda x: x[1]["score"])
            avg = sum(d["day"] for _, d in ok) / len(ok)
            ac = GREEN if avg >= 0 else RED
            st.markdown(
                f'<div class="top"><small>HÖCHSTER SCORE</small><div class="row"><div>'
                f'<div class="name" style="font-size:1.2rem">{html.escape(best_w["name"])}</div>'
                f'<div class="tick">{html.escape(best_w["symbol"])} · {label(best_d["score"])}</div></div>'
                f'<div class="badge" style="background:{badge_color(best_d["score"])}">{best_d["score"]}</div></div></div>'
                f'<div class="row" style="margin:8px 0 4px 0">'
                f'<div class="stat"><b>{len(ok)}</b><span>Aktien</span></div>'
                f'<div class="stat"><b style="color:{ac}">{avg:+.2f}%</b><span>Ø heute</span></div>'
                f'<div class="stat"><b>{sum(d["score"] for _, d in ok) / len(ok):.0f}</b><span>Ø Score</span></div></div>',
                unsafe_allow_html=True,
            )
            sort = st.radio("Sortieren", ["Score", "Heute", "Name"], horizontal=True, label_visibility="collapsed")
            key = {"Score": lambda x: -x[1]["score"], "Heute": lambda x: -x[1]["day"], "Name": lambda x: x[0]["name"].lower()}[sort]
            for w, d in sorted(ok, key=key):
                st.markdown(card(w, d), unsafe_allow_html=True)
                with st.expander("Details"):
                    col = GREEN if d["day"] >= 0 else RED
                    st.line_chart(d["close"], height=160, color=col)
                    st.markdown(
                        f'<span class="pill">Trend {d["trend"]:+.2f}</span>'
                        f'<span class="pill">Insider {d["insider"]:+.2f} ({d["net"]:+d} Netto)</span>'
                        f'<span class="pill">News {d["news"]:+.2f}</span>'
                        f'<span class="pill">3 Monate {d["mom"]:+.1f}%</span>',
                        unsafe_allow_html=True,
                    )
                    if d["titles"]:
                        st.markdown("**Schlagzeilen**")
                        for t in d["titles"][:5]:
                            st.markdown(f"- {t}")
                    else:
                        st.caption("Keine News gefunden.")
                    st.button("Aus Watchlist entfernen", key=f"rm_{w['symbol']}", on_click=remove, args=(w["symbol"],))
            st.caption("Score = grobes Ranking, keine Prognose und keine Anlageberatung. Daten via Yahoo Finance, ca. 15 Min. gecacht.")

with tab_search:
    q = st.text_input("Firma oder Ticker", placeholder="z. B. Tesla, Siemens, Nvidia ...")
    if q.strip():
        results = []
        try:
            results = [r for r in yf.Search(q.strip(), max_results=8).quotes if r.get("quoteType") in ("EQUITY", "ETF")]
        except Exception:
            st.caption("Suche gerade nicht verfügbar. Gib direkt ein Börsenkürzel ein, z. B. TSLA.")
        have = {w["symbol"] for w in st.session_state["wl"]}
        for r in results:
            sym = r.get("symbol")
            nm = r.get("shortname") or r.get("longname") or sym
            c1, c2 = st.columns([4, 1.4])
            c1.markdown(
                f'**{html.escape(nm)}**<br><span style="color:#8b93a7;font-size:.8rem">{html.escape(sym)} · {html.escape(str(r.get("exchDisp", "")))}</span>',
                unsafe_allow_html=True,
            )
            if sym in have:
                c2.button("✓ Drin", key=f"in_{sym}", disabled=True, use_container_width=True)
            else:
                c2.button("＋ Add", key=f"add_{sym}", on_click=add, args=(sym, nm), use_container_width=True)
        if not results and q.strip():
            st.caption("Nichts gefunden. Versuch es mit dem englischen Namen oder dem Ticker.")

# Watchlist im Browser speichern (läuft bei jeder Änderung neu)
_payload = json.dumps(st.session_state["wl"])
streamlit_js_eval(
    js_expressions=f"localStorage.setItem('scanner_wl', {json.dumps(_payload)})",
    key="ls_set_" + hashlib.md5(_payload.encode()).hexdigest(),
)
