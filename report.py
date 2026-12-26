"""Weekly NSE and BSE sector/thematic indices vs Nifty 500. Source: NSE daily index close files."""
import io, os, re, sys, time, datetime as dt
import pandas as pd, requests
import plotly.graph_objects as go
from plotly.subplots import make_subplots

BENCH = "Nifty 500"
SECTORS = ["Nifty Auto", "Nifty Bank", "Nifty Chemicals", "Nifty Consumer Durables",
    "Nifty Energy", "Nifty Financial Services", "Nifty FMCG", "Nifty Healthcare Index",
    "Nifty IT", "Nifty Media", "Nifty Metal", "Nifty Oil & Gas", "Nifty Pharma",
    "Nifty Private Bank", "Nifty PSU Bank", "Nifty Realty",
    # thematic
    "Nifty Commodities", "Nifty CPSE", "Nifty India Consumption", "Nifty India Defence",
    "Nifty India Digital", "Nifty India Manufacturing", "Nifty India Tourism",
    "Nifty Infrastructure", "Nifty MNC", "Nifty PSE", "Nifty Services Sector",
    "Nifty Capital Markets", "Nifty Mobility", "Nifty Housing", "Nifty Rural",
    "Nifty EV & New Age Automotive", "Nifty Transportation & Logistics"]
# BSE sector and thematic; "|" separates alternative spellings
BSE = ["500 Auto", "Bankex", "500 Capital Goods", "Commodities", "Consumer Discretionary",
    "500 Consumer Durables", "CPSE", "Energy", "Fast Moving Consumer Goods|FMCG",
    "Financial Services", "Healthcare", "Industrials", "India Infrastructure",
    "India Manufacturing", "Information Technology", "IPO", "500 Metal", "500 Oil & Gas",
    "Power", "PSU", "500 Realty", "Teck", "Telecommunication|Telecom", "Utilities"]
API = "https://api.bseindia.com/BseIndiaAPI/api/"
URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{:%d%m%Y}.csv"
key = lambda s: "".join(str(s).lower().split())

def clean(x):
    return re.sub(r"s&p|bse|index|[^a-z0-9]", "", str(x).lower())

def load_bse(today):
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.5",
        "Origin": "https://www.bseindia.com/", "Referer": "https://www.bseindia.com/",
        "Sec-Fetch-Site": "same-site"})
    try:
        r = s.get(API + "FillddlIndex/w?fmdt=&todt=", timeout=30)
        print("BSE reply:", r.status_code, r.url, repr(r.text[:200]))
        js = r.json()
        items = [d for v in js.values() for d in v] if isinstance(js, dict) else js
    except Exception as e:
        print("BSE index list failed:", e)
        return []
    print("BSE index list sample:", items[:2])
    out = []
    for wanted in BSE:
        keys = {clean(w) for w in wanted.split("|")}
        values = [v.strip() for d in items if any(clean(v) in keys for v in d.values())
                  for v in d.values() if isinstance(v, str) and v.strip()]
        for code in values:
            try:
                r = s.get(API + "ProduceCSVForDate/w", timeout=30, params={
                    "strIndex": code, "period": "D",
                    "dtFromDate": f"{today - dt.timedelta(days=372):%d/%m/%Y}",
                    "dtToDate": f"{today:%d/%m/%Y}"})
                r.raise_for_status()
                df = pd.read_csv(io.StringIO(r.text), index_col=False)
                col = {c.strip().lower(): c for c in df.columns}
                part = pd.DataFrame({
                    "date": pd.to_datetime(df[col["date"]], dayfirst=True, format="mixed"),
                    "name": "BSE " + wanted.split("|")[0],
                    "close": pd.to_numeric(df[col["close"]], errors="coerce")}).dropna()
                if len(part):
                    out.append(part)
                    break
            except Exception as e:
                print("BSE", wanted, code, "failed:", e)
            finally:
                time.sleep(0.5)
    got = {p["name"].iloc[0] for p in out}
    lost = [w for w in BSE if "BSE " + w.split("|")[0] not in got]
    if lost:
        print("BSE missing:", lost)
        print("BSE full list:", [list(d.values()) for d in items])
    return out

def load():
    names = {key(n): n for n in SECTORS + [BENCH]}
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
        "Accept": "text/csv,text/plain,*/*", "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.nseindia.com/"})
    today, new = dt.date.today(), []
    for i in range(372, -1, -1):
        day = today - dt.timedelta(days=i)
        r = s.get(URL.format(day), timeout=30)
        if r.status_code == 403:          # try the second archive address
            r = s.get(URL.format(day).replace("//nsearchives.", "//archives."), timeout=30)
        if r.status_code == 404:          # weekend or holiday
            continue
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = [c.strip() for c in df.columns]
        df["name"] = df["Index Name"].map(lambda n: names.get(key(n)))
        df = df.dropna(subset=["name"])
        new.append(pd.DataFrame({"date": pd.Timestamp(day), "name": df["name"],
                   "close": pd.to_numeric(df["Closing Index Value"], errors="coerce")}))
        time.sleep(0.5)
    data = pd.concat(new + load_bse(today)).dropna()
    data = data[data["date"] >= pd.Timestamp(today - dt.timedelta(days=372))]
    data.to_csv("data.csv", index=False)
    return data.pivot_table(index="date", columns="name", values="close")

def build(px):
    last = px.index[-1]
    if (pd.Timestamp.today() - last).days > 7 or len(px) < 200:
        sys.exit(f"Data incomplete: {len(px)} days, latest {last:%d %b %Y}")
    rows = []
    wanted = SECTORS + ["BSE " + b.split("|")[0] for b in BSE]
    for n in wanted:
        if n not in px or pd.isna(px[n].iloc[-1]):
            continue
        pair = px[[n, BENCH]].dropna()
        reb = pair / pair.iloc[0] * 100
        rows.append((reb[n].iloc[-1] - reb[BENCH].iloc[-1], n, reb))
    rows.sort(key=lambda r: r[0], reverse=True)
    names = [r[1] for r in rows]

    bar = go.Figure(go.Bar(x=[r[0] for r in rows], y=names, orientation="h",
          marker_color=["#1a7f5a" if r[0] >= 0 else "#c0392b" for r in rows],
          text=[f"{r[0]:+.1f}" for r in rows], textposition="auto"))
    bar.update_layout(title="Ahead of or behind Nifty 500 (percentage points)",
          height=80 + 26 * len(rows), margin=dict(l=170, r=20), yaxis_autorange="reversed",
          template="plotly_white")

    titles = [f"{n}{'' if r.index[0] == px.index[0] else f' (from {r.index[0]:%b %Y})'}"
              for _, n, r in rows]
    grid = make_subplots(rows=len(rows), cols=1, subplot_titles=titles,
                         vertical_spacing=0.25 / len(rows))
    for i, (_, n, reb) in enumerate(rows, 1):
        for col, color, label in ((n, "#2457c5", "Sector"), (BENCH, "#888888", BENCH)):
            grid.add_scatter(x=reb.index, y=reb[col], name=label, line_color=color,
                             legendgroup=label, showlegend=i == 1, row=i, col=1)
    grid.update_layout(height=270 * len(rows), template="plotly_white",
          margin=dict(l=40, r=10), legend=dict(orientation="h", y=1.01))

    since = lambda r: "" if r.index[0] == px.index[0] else f" (from {r.index[0]:%d %b %Y})"
    b1 = px[BENCH].dropna()
    bench = (b1.iloc[-1] / b1.iloc[0] - 1) * 100
    table = ('<table cellpadding="5" style="width:100%;text-align:left">'
        '<tr><th>Sector</th><th>Return</th><th>vs Nifty 500</th></tr>'
        + "".join(f"<tr><td>{n}{since(r)}</td><td>{r[n].iloc[-1] - 100:+.1f}%</td>"
                  f"<td>{d:+.1f}</td></tr>" for d, n, r in rows)
        + f"<tr><th>Nifty 500</th><th>{bench:+.1f}%</th><th></th></tr></table>")
    os.makedirs("site", exist_ok=True)
    html = ('<!doctype html><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Sectors and themes vs Nifty 500</title>'
        '<body style="font-family:sans-serif;max-width:900px;margin:auto;padding:12px">'
        f'<h1>Sectors and themes vs Nifty 500</h1><p>1 year to {last:%d %b %Y}. Both lines start at 100. '
        'Price index returns, excluding dividends.</p>' + table
        + bar.to_html(full_html=False, include_plotlyjs="cdn", config={"responsive": True})
        + grid.to_html(full_html=False, include_plotlyjs=False, config={"responsive": True}))
    open("site/index.html", "w", encoding="utf-8").write(html)
    missing = [n for n in wanted if n not in names]
    msg = (f"Sectors and themes vs Nifty 500, 1 year to {last:%d %b %Y}\n"
           f"Nifty 500: {bench:+.1f}%\n"
           "Sector: return (points ahead/behind Nifty 500)\n\n")
    msg += "\n".join(f"{n}: {r[n].iloc[-1] - 100:+.1f}% ({d:+.1f}){since(r)}"
                     for d, n, r in rows)
    if missing:
        msg += "\nNo data: " + ", ".join(missing)
    open("message.txt", "w").write(msg)

if __name__ == "__main__":
    build(load())
