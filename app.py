"""
Aktien-Scanner als Streamlit-Web-App.
Score = grobes Ranking aus Trend, Insider-Käufen und News-Stimmung.
KEINE Prognose und keine Anlageberatung.
"""
import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Aktien-Scanner", page_icon="📈", layout="centered")

DEFAULT = "AAPL, MSFT, NVDA, AMZN, GOOGL, SAP.DE, ASML.AS, TSLA"
POS = ["beat", "surge", "record", "upgrade", "growth", "profit", "raises", "strong", "wins"]
NEG = ["miss", "plunge", "downgrade", "lawsuit", "probe", "cuts", "weak", "loss", "recall"]


def clip(x, lo=-1.0, hi=1.0):
    return max(lo, min(hi, x))


def headlines(tk, n=10):
    out = []
    try:
        for item in (tk.news or [])[:n]:
            title = item.get("content", {}).get("title") or item.get("title") or ""
            if title:
                out.append(title)
    except Exception:
        pass
    return out


def trend_score(hist):
    close = hist["Close"].dropna()
    if len(close) < 200:
        return 0.0, None, None
    price = close.iloc[-1]
    ma50, ma200 = close.tail(50).mean(), close.tail(200).mean()
    mom3m = price / close.iloc[-63] - 1
    s = (0.4 if price > ma50 else -0.4) + (0.3 if ma50 > ma200 else -0.3) + clip(mom3m * 2) * 0.3
    return clip(s), round(price, 2), round(mom3m * 100, 1)


def insider_score(tk, days=90):
    try:
        df = tk.insider_transactions
        if df is None or df.empty:
            return 0.0, 0
        df = df.copy()
        df["Start Date"] = pd.to_datetime(df["Start Date"], errors="coerce")
        df = df[df["Start Date"] >= pd.Timestamp.now() - pd.Timedelta(days=days)]
        text = df["Text"].fillna("").str.lower()
        buys, sells = text.str.contains("purchase").sum(), text.str.contains("sale").sum()
        total = buys + sells
        return (clip((buys - sells) / total) if total else 0.0), int(buys - sells)
    except Exception:
        return 0.0, 0


def news_score(titles):
    if not titles:
        return 0.0
    s = sum(sum(w in t.lower() for w in POS) - sum(w in t.lower() for w in NEG) for t in titles)
    return clip(s / len(titles))


@st.cache_data(ttl=900, show_spinner=False)
def analyze(symbol, w_trend, w_insider, w_news):
    tk = yf.Ticker(symbol)
    hist = tk.history(period="1y")
    if hist.empty:
        return None
    t, price, mom = trend_score(hist)
    i, net = insider_score(tk)
    titles = headlines(tk)
    n = news_score(titles)
    total = w_trend * t + w_insider * i + w_news * n
    return {
        "Ticker": symbol,
        "Score": round((total + 1) * 50),
        "Kurs": price,
        "3M %": mom,
        "Trend": round(t, 2),
        "Insider": round(i, 2),
        "Netto-Käufe": net,
        "News": round(n, 2),
        "_titles": titles,
        "_close": hist["Close"],
    }


st.title("📈 Aktien-Scanner")
st.caption("Grobes Ranking aus Trend, Insider-Transaktionen und News. Keine Prognose, keine Anlageberatung.")

raw = st.text_input("Watchlist (Ticker mit Komma trennen)", DEFAULT)

with st.expander("Gewichtung anpassen"):
    w_trend = st.slider("Trend", 0, 100, 50)
    w_insider = st.slider("Insider", 0, 100, 30)
    w_news = st.slider("News", 0, 100, 20)
    s = max(w_trend + w_insider + w_news, 1)
    w_trend, w_insider, w_news = w_trend / s, w_insider / s, w_news / s

symbols = [x.strip().upper() for x in raw.split(",") if x.strip()]

if st.button("Scannen", type="primary", use_container_width=True):
    results = []
    bar = st.progress(0.0)
    for idx, sym in enumerate(symbols):
        try:
            r = analyze(sym, w_trend, w_insider, w_news)
            if r:
                results.append(r)
            else:
                st.warning(f"Keine Daten für {sym}")
        except Exception as e:
            st.warning(f"Fehler bei {sym}: {e}")
        bar.progress((idx + 1) / len(symbols))
    bar.empty()
    st.session_state["results"] = sorted(results, key=lambda r: r["Score"], reverse=True)

results = st.session_state.get("results")
if results:
    table = pd.DataFrame([{k: v for k, v in r.items() if not k.startswith("_")} for r in results])
    st.dataframe(
        table,
        hide_index=True,
        use_container_width=True,
        column_config={
            "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%d"),
        },
    )
    st.subheader("Details")
    for r in results:
        with st.expander(f"{r['Ticker']}  ·  Score {r['Score']}"):
            st.line_chart(r["_close"], height=180)
            if r["_titles"]:
                st.markdown("**Aktuelle Schlagzeilen**")
                for t in r["_titles"][:6]:
                    st.markdown(f"- {t}")
            else:
                st.caption("Keine News gefunden.")
    st.caption("Daten via Yahoo Finance (yfinance), ca. 15 Min. gecacht. Insider-Daten gibt es v.a. für US-Aktien.")
