"""Aktien-Scanner v3. Score = Ranking aus öffentlichen Daten. Keine Prognose, keine Anlageberatung."""
import hashlib, html, json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import pandas as pd
import streamlit as st
import yfinance as yf
from streamlit_js_eval import streamlit_js_eval

st.set_page_config(page_title="Scanner", page_icon="📈", layout="centered")
G, R, A = "#2ee08a", "#ff5d5d", "#ffc247"
esc = html.escape

st.markdown("""<style>
header[data-testid=stHeader],footer{display:none}
.stApp{background:#050505}
.block-container{max-width:520px;padding:1rem 1rem 4rem}
.stApp,.stApp p,.stApp span,.stApp label,.stApp li,.stApp h1,.stApp h2,.stApp h3,.stApp summary{color:#f2f2f2}
[data-testid=stVerticalBlock]{gap:.5rem}
.sec{font-size:1.2rem;font-weight:750;margin:1.1rem 0 .2rem}
.mut{color:#8a8f98!important;font-size:.8rem}
.row{display:flex;align-items:center;justify-content:space-between;gap:10px;height:72px;box-sizing:border-box;border-bottom:1px solid #1a1a1a}
.nm{font-weight:650}
.big{font-size:2.5rem;font-weight:800;letter-spacing:-1.5px;line-height:1.1}
.bdg{min-width:38px;text-align:center;padding:5px 8px;border-radius:10px;font-weight:800;color:#050505;font-size:.9rem}
.tile{background:#101010;border-radius:16px;padding:12px 14px}
.chip{display:inline-block;background:#161616;border:1px solid #262626;border-radius:999px;padding:3px 10px;margin:4px 6px 0 0;font-size:.76rem;color:#cfd3da}
.bar{height:6px;background:#1c1c1c;border-radius:4px;margin-top:5px}
.bar i{display:block;height:6px;border-radius:4px}
[class*=st-key-open_]{margin-top:-80px;position:relative;z-index:3}
[class*=st-key-open_] button{height:72px;width:100%;opacity:0!important}
div.stButton>button{border-radius:999px;background:#151515;border:1px solid #262626;color:#f2f2f2}
button[kind=primary]{background:#f2f2f2!important;color:#050505!important;border:0!important}
.stTextInput input{background:#121212;color:#f2f2f2;border-radius:14px;border:1px solid #262626}
div[data-testid=stExpander]{border:1px solid #1f1f1f;border-radius:14px;background:#0c0c0c}
</style>""", unsafe_allow_html=True)

EXAMPLE = [("AAPL", "Apple"), ("NVDA", "NVIDIA"), ("SAP.DE", "SAP"), ("ASML.AS", "ASML"), ("MSFT", "Microsoft")]
W = {"Trend": .30, "Analysten": .30, "Insider": .20, "Fonds": .10, "News": .10}
POS = ["beat", "surge", "record", "upgrade", "growth", "profit", "raises", "strong", "wins"]
NEG = ["miss", "plunge", "downgrade", "lawsuit", "probe", "cuts", "weak", "loss", "recall"]
EXPL = {
    "Trend": "Liegt der Kurs über der 50- und 200-Tage-Linie (Durchschnittskurse) und steigt er seit 3 Monaten? Dann ist der Trend gesund.",
    "Analysten": "Konsens der Analysten, Abstand zum Kursziel und vor allem Hoch- oder Herabstufungen der letzten 60 Tage. Veränderungen zählen mehr als das Rating selbst, weil fast alle Analysten optimistisch sind.",
    "Insider": "Kaufen Vorstände und Manager mit eigenem Geld Aktien ihrer Firma? Käufe sind ein stärkeres Signal als Verkäufe (die haben oft private Gründe). Meist nur für US-Aktien.",
    "Fonds": "Stocken große Fonds ihre Positionen auf oder bauen sie ab? Die Daten sind verzögert.",
    "News": "Grobe Stimmung der aktuellen Schlagzeilen per Stichwort-Check. Der schwächste Baustein, deshalb nur 10 %.",
}
LEARN = [
    ("Was bedeutet der Score?", "Eine Zahl von 0 bis 100, die Trend, Analysten, Insider, Fonds und News zusammenfasst. Hoch heißt: Die Daten sehen gerade gut aus. Es ist ein Ranking aus öffentlichen Infos, keine Vorhersage."),
    ("Was ist die 200-Tage-Linie?", "Der Durchschnittskurs der letzten 200 Handelstage. Liegt der Kurs darüber, spricht man von einem Aufwärtstrend, darunter von einem Abwärtstrend."),
    ("Warum zählen Insider-Käufe?", "Wer als Manager eigenes Geld in die Firma steckt, glaubt meist an sie. Die Meldung kommt aber mit Verzögerung, der Kurs hat oft schon reagiert."),
    ("Warum sind Quartalszahlen riskant?", "Rund um die Zahlen schwanken Kurse stark, auch bei guten Daten. Der Scanner markiert diese Termine als Unsicherheit."),
]


def clip(x, lo=-1.0, hi=1.0):
    return max(lo, min(hi, x))


def safe(f, default=None):
    try:
        return f()
    except Exception:
        return default


def naive(idx):
    return pd.to_datetime(idx, errors="coerce", utc=True).tz_localize(None)


def news_items(tk, n=8):
    out = []
    for it in safe(lambda: tk.news, []) or []:
        c = it.get("content", it)
        t = c.get("title")
        if not t:
            continue
        url = (c.get("canonicalUrl") or {}).get("url") or c.get("link") or ""
        pub = (c.get("provider") or {}).get("displayName") or c.get("publisher") or ""
        out.append({"t": t, "url": url, "pub": pub})
    return out[:n]


def raw_analyze(sym):
    tk = yf.Ticker(sym)
    h = safe(lambda: tk.history(period="1y"))
    close = h["Close"].dropna() if h is not None and not h.empty else pd.Series(dtype=float)
    if len(close) < 5:
        return None
    price = float(close.iloc[-1])
    day = (price / float(close.iloc[-2]) - 1) * 100
    comps, alerts, now = {}, [], pd.Timestamp(datetime.utcnow())
    if len(close) >= 200:
        ma50, ma200 = close.tail(50).mean(), close.tail(200).mean()
        mom = price / close.iloc[-63] - 1
        comps["Trend"] = clip((0.4 if price > ma50 else -0.4) + (0.3 if ma50 > ma200 else -0.3) + clip(mom * 2) * 0.3)
        alerts.append("Über 200-Tage-Linie" if price > ma200 else "Unter 200-Tage-Linie")
    # Analysten
    parts, cons, target, revs = [], None, None, []
    rec = safe(lambda: tk.recommendations)
    if rec is not None and len(rec):
        r = rec.iloc[0]
        v = [int(r.get(k, 0)) for k in ("strongBuy", "buy", "hold", "sell", "strongSell")]
        if sum(v):
            parts.append(clip(((2 * v[0] + v[1] - v[3] - 2 * v[4]) / (2 * sum(v)) - 0.4) * 2))
            cons = v
    pt = safe(lambda: tk.analyst_price_targets)
    if pt and pt.get("mean"):
        target = float(pt["mean"])
        parts.append(clip((target / price - 1) / 0.3))
    ud = safe(lambda: tk.upgrades_downgrades)
    if ud is not None and len(ud):
        d = ud.copy()
        d.index = naive(d.index)
        recent = d[d.index >= now - pd.Timedelta(days=60)]
        ups, downs = int((recent["Action"] == "up").sum()), int((recent["Action"] == "down").sum())
        if ups + downs:
            parts.append(clip((ups - downs) / (ups + downs)))
            alerts.append("Hochstufung" if ups > downs else "Herabstufung" if downs > ups else "Gemischte Analysten")
        for ix, row in d.head(4).iterrows():
            revs.append(f"{ix:%d.%m.} {row.get('Firm', '')}: {row.get('FromGrade', '') or '–'} → {row.get('ToGrade', '')}")
    if parts:
        comps["Analysten"] = sum(parts) / len(parts)
    # Insider
    net = 0
    it = safe(lambda: tk.insider_transactions)
    if it is not None and len(it):
        d = it.copy()
        d["Start Date"] = pd.to_datetime(d["Start Date"], errors="coerce")
        d = d[d["Start Date"] >= datetime.now() - pd.Timedelta(days=90)]
        txt = d["Text"].fillna("").str.lower()
        b, s = int(txt.str.contains("purchase").sum()), int(txt.str.contains("sale").sum())
        if b + s:
            comps["Insider"], net = clip((b - s) / (b + s)), b - s
            if b > s:
                alerts.append("Insider kaufen")
    ih = safe(lambda: tk.institutional_holders)
    if ih is not None and "pctChange" in ih and ih["pctChange"].notna().any():
        comps["Fonds"] = clip(float(ih["pctChange"].dropna().mean()) * 5)
    news = news_items(tk)
    if news:
        sc = sum(sum(w in n["t"].lower() for w in POS) - sum(w in n["t"].lower() for w in NEG) for n in news)
        comps["News"] = clip(sc / len(news))
    # Events
    cal = safe(lambda: tk.calendar, {}) or {}
    ev = []
    ed = [e for e in (cal.get("Earnings Date") or []) if e >= date.today()]
    if ed:
        days = (ed[0] - date.today()).days
        ev.append(f"Quartalszahlen am {ed[0]:%d.%m.} (in {days} Tagen)")
        if days <= 7:
            alerts.insert(0, f"Zahlen in {days} T.")
    xd = cal.get("Ex-Dividend Date")
    if xd and xd >= date.today():
        ev.append(f"Ex-Dividende am {xd:%d.%m.}")
    av = {k: v for k, v in comps.items()}
    score = round((sum(W[k] * v for k, v in av.items()) / sum(W[k] for k in av) + 1) * 50) if av else None
    return {"price": price, "day": day, "close": close, "comps": comps, "score": score, "alerts": alerts,
            "cons": cons, "target": target, "revs": revs, "net": net, "news": news, "ev": ev,
            "cur": safe(lambda: tk.fast_info.get("currency"), "") or ""}


@st.cache_data(ttl=900, show_spinner=False)
def analyze_many(symbols):
    with ThreadPoolExecutor(6) as ex:
        return dict(zip(symbols, ex.map(lambda s: safe(lambda: raw_analyze(s)), symbols)))


@st.cache_data(ttl=600, show_spinner=False)
def market():
    out = []
    for sym, nm in [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq"), ("^GDAXI", "DAX"), ("^STOXX50E", "Euro Stoxx 50")]:
        c = safe(lambda: yf.Ticker(sym).history(period="1mo")["Close"].dropna())
        if c is not None and len(c) > 2:
            out.append((nm, float(c.iloc[-1]), (c.iloc[-1] / c.iloc[-2] - 1) * 100, c))
    news, seen = [], set()
    for sym in ("^GSPC", "^GDAXI", "SPY"):
        for n in news_items(yf.Ticker(sym), 6):
            if n["t"] not in seen:
                seen.add(n["t"])
                news.append(n)
    return out, news[:8]


def spark(c, color, w=90):
    v = list(c)[-40:]
    lo, hi = min(v), max(v)
    sp = (hi - lo) or 1
    pts = " ".join(f"{i * w / (len(v) - 1):.1f},{30 - (x - lo) / sp * 26:.1f}" for i, x in enumerate(v))
    return f'<svg width="{w}" height="32" viewBox="0 0 {w} 32"><polyline fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" points="{pts}"/></svg>'


def bc(s):
    return "#444" if s is None else G if s >= 65 else A if s >= 45 else R


def lbl(s):
    return "–" if s is None else "Stark" if s >= 65 else "Neutral" if s >= 45 else "Schwach"


# ---------- State ----------
if "wl" not in st.session_state:
    stored = streamlit_js_eval(js_expressions="localStorage.getItem('scanner_wl_v3') || '[]'", key="ls_get")
    if stored is None:
        st.caption("Lade ...")
        st.stop()
    st.session_state["wl"] = safe(lambda: json.loads(stored), [])
st.session_state.setdefault("page", "home")


def go(page):
    st.session_state["page"] = page


def open_detail(sym, name):
    st.session_state.update(prev=st.session_state["page"] if st.session_state["page"] != "detail" else st.session_state.get("prev", "home"),
                            page="detail", sym=sym, name=name, q="")


def toggle(sym, name):
    wl = st.session_state["wl"]
    if sym in [w[0] for w in wl]:
        st.session_state["wl"] = [w for w in wl if w[0] != sym]
    else:
        wl.append([sym, name])


def example():
    st.session_state["wl"] = [list(e) for e in EXAMPLE]


def row(pfx, sym, name, d):
    c = G if d["day"] >= 0 else R
    al = f' · {esc(d["alerts"][0])}' if d["alerts"] else ""
    st.markdown(
        f'<div class="row"><div style="min-width:0;flex:1"><div class="nm">{esc(name)}</div><div class="mut">{esc(sym)}{al}</div></div>'
        f'{spark(d["close"], c)}<div style="text-align:right;min-width:78px"><div class="nm">{d["price"]:,.2f}</div>'
        f'<div style="color:{c};font-size:.85rem">{d["day"]:+.2f}%</div></div>'
        f'<div class="bdg" style="background:{bc(d["score"])}">{d["score"] if d["score"] is not None else "–"}</div></div>',
        unsafe_allow_html=True)
    st.button("open", key=f"open_{pfx}_{sym}", on_click=open_detail, args=(sym, name))


# ---------- Header: Suche + Navigation ----------
st.markdown('<div style="font-size:1.5rem;font-weight:800;letter-spacing:-.5px">Scanner</div>', unsafe_allow_html=True)
q = st.text_input("Suche", key="q", placeholder="🔍  Firma oder Ticker suchen", label_visibility="collapsed")
page = st.session_state["page"]
if not q.strip() and page != "detail":
    n1, n2 = st.columns(2)
    n1.button("Start", on_click=go, args=("home",), type="primary" if page == "home" else "secondary", use_container_width=True)
    n2.button(f"Watchlist ({len(st.session_state['wl'])})", on_click=go, args=("watch",), type="primary" if page == "watch" else "secondary", use_container_width=True)

wl = st.session_state["wl"]
data = analyze_many(tuple(w[0] for w in wl)) if wl else {}

if q.strip():
    res = safe(lambda: [r for r in yf.Search(q.strip(), max_results=8).quotes if r.get("quoteType") in ("EQUITY", "ETF")], [])
    for r in res:
        sym, nm = r["symbol"], r.get("shortname") or r.get("longname") or r["symbol"]
        st.button(f"{nm}  ·  {sym}  ·  {r.get('exchDisp', '')}", key=f"sr_{sym}", on_click=open_detail, args=(sym, nm), use_container_width=True)
    if not res:
        st.caption("Nichts gefunden. Versuch den englischen Namen oder das Börsenkürzel.")

elif page == "home":
    mk, mnews = safe(market, ([], [])) or ([], [])
    st.markdown('<div class="sec">Märkte heute</div>', unsafe_allow_html=True)
    cols = st.columns(2)
    for i, (nm, p, ch, c) in enumerate(mk):
        col = G if ch >= 0 else R
        cols[i % 2].markdown(f'<div class="tile"><div class="mut">{nm}</div><div class="nm" style="font-size:1.1rem">{p:,.0f}</div>'
                             f'<div style="color:{col};font-size:.85rem">{ch:+.2f}%</div>{spark(c, col, 120)}</div>', unsafe_allow_html=True)
    ok = [(w, data.get(w[0])) for w in wl if data.get(w[0])]
    if ok:
        st.markdown('<div class="sec">Deine Top-Mover</div>', unsafe_allow_html=True)
        for w, d in sorted(ok, key=lambda x: -abs(x[1]["day"]))[:3]:
            row("home", w[0], w[1], d)
    st.markdown('<div class="sec">Markt-News</div>', unsafe_allow_html=True)
    for n in mnews:
        st.markdown(f'<div style="padding:8px 0;border-bottom:1px solid #1a1a1a"><a href="{esc(n["url"])}" target="_blank" style="color:#f2f2f2;text-decoration:none;font-weight:550">{esc(n["t"])}</a>'
                    f'<div class="mut">{esc(n["pub"])}</div></div>', unsafe_allow_html=True)
    if not mnews:
        st.caption("Gerade keine News verfügbar.")
    st.markdown('<div class="sec">Kurz erklärt</div>', unsafe_allow_html=True)
    for t, x in LEARN:
        with st.expander(t):
            st.write(x)
    st.caption("Der Score ist ein Ranking aus öffentlichen Daten, keine Prognose und keine Anlageberatung.")

elif page == "watch":
    if not wl:
        st.info("Noch nichts auf deiner Watchlist. Such oben nach einer Firma und tipp auf ☆, oder starte mit Beispielen.")
        st.button("Beispiele laden", on_click=example, use_container_width=True)
    for w in sorted(wl, key=lambda w: -((data.get(w[0]) or {}).get("score") or -1)):
        d = data.get(w[0])
        if d:
            row("wl", w[0], w[1], d)
        else:
            st.caption(f"Keine Daten für {w[0]}")
    if wl:
        st.caption("Sortiert nach Score. Tipp auf eine Zeile öffnet die Details.")

else:  # detail
    sym, name = st.session_state["sym"], st.session_state["name"]
    st.button("← Zurück", on_click=go, args=(st.session_state.get("prev", "home"),))
    d = analyze_many((sym,)).get(sym)
    if not d:
        st.warning("Keine Daten für diese Aktie gefunden.")
    else:
        c = G if d["day"] >= 0 else R
        inwl = sym in [w[0] for w in wl]
        h1, h2 = st.columns([3, 1.3])
        h1.markdown(f'<div class="nm" style="font-size:1.2rem">{esc(name)}</div><div class="mut">{esc(sym)}</div>', unsafe_allow_html=True)
        h2.button("★ Drin" if inwl else "☆ Merken", key="tg", on_click=toggle, args=(sym, name), use_container_width=True)
        st.markdown(f'<div class="big">{d["price"]:,.2f} <span style="font-size:1rem" class="mut">{esc(d["cur"])}</span></div>'
                    f'<div style="color:{c};font-weight:650">{d["day"]:+.2f}% heute</div>', unsafe_allow_html=True)
        per = st.radio("Zeitraum", ["1W", "1M", "3M", "1J"], index=1, horizontal=True, label_visibility="collapsed")
        n = {"1W": 5, "1M": 21, "3M": 63, "1J": 252}[per]
        seg = d["close"].tail(n)
        st.line_chart(seg, height=220, color=G if seg.iloc[-1] >= seg.iloc[0] else R)
        sc = d["score"]
        circ = 2 * 3.1416 * 34
        gauge = (f'<svg width="86" height="86" viewBox="0 0 86 86"><circle cx="43" cy="43" r="34" stroke="#1c1c1c" stroke-width="8" fill="none"/>'
                 f'<circle cx="43" cy="43" r="34" stroke="{bc(sc)}" stroke-width="8" fill="none" stroke-linecap="round" '
                 f'stroke-dasharray="{(sc or 0) / 100 * circ:.1f} {circ:.1f}" transform="rotate(-90 43 43)"/>'
                 f'<text x="43" y="50" text-anchor="middle" font-size="22" font-weight="800" fill="#f2f2f2">{sc if sc is not None else "–"}</text></svg>')
        st.markdown(f'<div class="sec">Score</div><div class="tile"><div class="row" style="border:0;height:auto;gap:16px">{gauge}'
                    f'<div style="flex:1"><div class="nm" style="font-size:1.2rem">{lbl(sc)}</div>'
                    f'<div class="mut">Datenabdeckung: {len(d["comps"])} von {len(W)} Quellen</div></div></div></div>', unsafe_allow_html=True)
        chips = "".join(f'<span class="chip">{esc(a)}</span>' for a in d["alerts"])
        if chips:
            st.markdown(chips, unsafe_allow_html=True)
        for k in W:
            v = d["comps"].get(k)
            bar = (f'<div class="bar"><i style="width:{(v + 1) * 50:.0f}%;background:{bc((v + 1) * 50)}"></i></div>' if v is not None
                   else '<div class="mut">keine Daten</div>')
            st.markdown(f'<div style="margin-top:8px"><div class="row" style="height:auto;border:0"><span class="nm">{k}</span>'
                        f'<span class="mut">{int(W[k] * 100)} %</span></div>{bar}</div>', unsafe_allow_html=True)
            with st.expander("Was heißt das?"):
                st.write(EXPL[k])
        st.markdown('<div class="sec">Analysten</div>', unsafe_allow_html=True)
        if d["cons"]:
            sb, b, hd, s, ss = d["cons"]
            st.write(f"Aktuell: {sb + b} Kaufen, {hd} Halten, {s + ss} Verkaufen")
        if d["target"]:
            st.write(f"Ø Kursziel: {d['target']:,.2f} ({(d['target'] / d['price'] - 1) * 100:+.1f}% zum Kurs)")
        for r in d["revs"]:
            st.markdown(f'<div class="mut">{esc(r)}</div>', unsafe_allow_html=True)
        if not (d["cons"] or d["target"] or d["revs"]):
            st.caption("Keine Analystendaten verfügbar.")
        st.markdown('<div class="sec">Events</div>', unsafe_allow_html=True)
        for e in d["ev"] or ["Keine anstehenden Termine gefunden."]:
            st.write(e)
        st.markdown('<div class="sec">News</div>', unsafe_allow_html=True)
        for nw in d["news"][:6]:
            st.markdown(f'<div style="padding:8px 0;border-bottom:1px solid #1a1a1a"><a href="{esc(nw["url"])}" target="_blank" style="color:#f2f2f2;text-decoration:none">{esc(nw["t"])}</a>'
                        f'<div class="mut">{esc(nw["pub"])}</div></div>', unsafe_allow_html=True)
        st.caption("Ranking aus öffentlichen Daten, keine Prognose und keine Anlageberatung.")

# Watchlist im Browser speichern
_p = json.dumps(st.session_state["wl"])
streamlit_js_eval(js_expressions=f"localStorage.setItem('scanner_wl_v3', {json.dumps(_p)})",
                  key="ls_set_" + hashlib.md5(_p.encode()).hexdigest())
