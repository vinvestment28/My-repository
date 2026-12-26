"""Daily major-order alert: BSE + NSE filings -> web page -> Telegram."""
import html, io, json, os, pathlib, re
from datetime import datetime, timedelta, timezone

import yfinance as yf
from curl_cffi import requests   # exchanges reject plain python-requests
from pypdf import PdfReader

MIN_PCT = 10      # list if order >= this % of market cap ...
MIN_CR = 500      # ... or >= this many rupees crore

API = "https://api.bseindia.com/BseIndiaAPI/api/"
SITE = "https://www.bseindia.com/"
HEAD = {"Referer": SITE, "Origin": SITE.rstrip("/")}
NOW = datetime.now(timezone(timedelta(hours=5, minutes=30)))
AMOUNT = re.compile(
    r"(?:₹|\bRs\.?|\bINR|`)\s*([\d,]+(?:\.\d+)?)\s*(?:/-)?\s*"
    r"(crores?|crs?\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b)?", re.I)

def get(url, **params):
    r = requests.get(url, params=params, headers=HEAD, impersonate="chrome", timeout=40)
    r.raise_for_status()
    return r

def filings():
    rows, page = [], 1
    while page <= 20:
        data = get(API + "AnnSubCategoryGetData/w", pageno=page, strCat="Company Update",
                   subcategory="Award of Order / Receipt of Order",
                   strPrevDate=(NOW - timedelta(days=3)).strftime("%Y%m%d"),
                   strToDate=NOW.strftime("%Y%m%d"),
                   strScrip="", strSearch="P", strType="C").json()
        batch = data.get("Table") or []
        if not batch:
            break
        rows += batch
        page += 1
    return rows

NSE = "https://www.nseindia.com/"
WIN = re.compile(r"(bagg|receiv|award|secur|w[io]n)\w*.{0,80}?\b(orders?|contracts?)\b|"
                 r"letter of (award|intent|acceptance)|work order", re.I)
LEGAL = re.compile(r"tribunal|court|penalty|gst|income.tax|assessment|demand|adjudicat|SEBI", re.I)

def nse_filings():
    session = requests.Session(impersonate="chrome")
    session.get(NSE, timeout=40)   # picks up the cookies NSE needs
    out = []
    for index in ("equities", "sme"):
        r = session.get(NSE + "api/corporate-announcements", timeout=60,
                        headers={"Referer": NSE + "companies-listing/corporate-filings-announcements"},
                        params={"index": index,
                                "from_date": (NOW - timedelta(days=3)).strftime("%d-%m-%Y"),
                                "to_date": NOW.strftime("%d-%m-%Y")})
        r.raise_for_status()
        for a in r.json():
            subject, text = a.get("desc") or "", a.get("attchmntText") or ""
            tagged = re.search(r"(bagging|receiving|awarding).*(order|contract)", subject, re.I)
            if tagged or (WIN.search(text) and not LEGAL.search(text)):
                out.append(dict(ex="NSE", id=f"NSE-{a.get('seq_id')}", code=a.get("symbol"),
                                name=a.get("sm_name") or a.get("symbol"), headline=text or subject,
                                more="", pdf=a.get("attchmntFile") or NSE))
    return out

def bse_filings():
    return [dict(ex="BSE", id=f.get("NEWSID"), code=f.get("SCRIP_CD"),
                 name=f.get("SLONGNAME") or str(f.get("SCRIP_CD")),
                 headline=f.get("HEADLINE") or f.get("NEWSSUB") or "", more=f.get("MORE") or "",
                 pdf=pdf_link(f.get("ATTACHMENTNAME"))) for f in filings()]

def nse_market_cap(symbol):
    try:
        return yf.Ticker(f"{symbol}.NS").fast_info["market_cap"] / 1e7 or None
    except Exception:
        return None

def name_key(name, value):
    base = re.sub(r"\b(limited|ltd)\b|[^a-z0-9]", "", name.lower())
    return f"{base}|{value:.0f}"

def crores(text):
    """Largest rupee amount in the text, in crore. None if not found."""
    best = None
    for num, unit in AMOUNT.findall(text):
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        u = unit.lower()
        if u.startswith("c"):   pass
        elif u.startswith("l"): v /= 100
        elif u.startswith("m"): v /= 10
        elif u.startswith("b"): v *= 100
        elif v >= 100000:       v /= 1e7   # plain rupees
        else:                   continue
        best = v if best is None else max(best, v)
    return best

def pdf_link(name):
    return f"{SITE}xml-data/corpfiling/AttachLive/{name}" if name else SITE

def pdf_text(url):
    try:
        reader = PdfReader(io.BytesIO(requests.get(url, impersonate="chrome", timeout=40,
                                                   headers={"Referer": url}).content))
        return " ".join(p.extract_text() or "" for p in reader.pages[:6])
    except Exception:
        return ""

def market_cap(code):
    try:
        d = get(API + "StockTrading/w", flag="", quotetype="EQ", scripcode=code).json()
        return float(str(d["MktCapFull"]).replace(",", "")) or None
    except Exception:
        return None

def telegram(text):
    requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
                  data={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text,
                        "parse_mode": "HTML"}, timeout=30).raise_for_status()

def table(title, items):
    body = "".join(
        f"<tr><td>{html.escape(i['name'])}<br><small>{i['code']}</small></td>"
        f"<td>{fmt(i['value'])}</td><td>{fmt(i['mcap'])}</td><td>{pct(i)}</td>"
        f"<td>{html.escape(i['headline'])}<br><a href='{i['pdf']}'>Filing</a></td></tr>"
        for i in items) or "<tr><td colspan=5>None</td></tr>"
    return (f"<h2>{title}</h2><div style='overflow-x:auto'><table><tr><th>Company</th>"
            "<th>Order ₹ cr</th><th>M-cap ₹ cr</th><th>% of m-cap</th><th>Details</th></tr>"
            f"{body}</table></div>")

def fmt(v):
    return "?" if v is None else f"{v:,.1f}"

def pct(i):
    return f"{i['value'] / i['mcap'] * 100:.0f}%" if i["value"] and i["mcap"] else "?"

def main():
    docs = pathlib.Path("docs"); docs.mkdir(exist_ok=True)
    state = docs / "seen.json"
    seen = json.loads(state.read_text()) if state.exists() else []
    major, check, failed, found = [], [], [], []
    for label, source in (("NSE", nse_filings), ("BSE", bse_filings)):
        try:
            found += source()
        except Exception as e:
            print(label, "failed:", e)
            failed.append(label)
    if len(failed) == 2:
        raise SystemExit("Both exchanges failed")
    for f in found:
        if f["id"] in seen:
            continue
        seen.append(f["id"])
        value = crores(f"{f['headline']} {f['more']}") or crores(pdf_text(f["pdf"]))
        if value is not None:      # same order filed on both exchanges
            key = name_key(f["name"], value)
            other = "BSE" if f["ex"] == "NSE" else "NSE"
            if f"{other}:{key}" in seen:
                continue
            seen.append(f"{f['ex']}:{key}")
        mcap = nse_market_cap(f["code"]) if f["ex"] == "NSE" else market_cap(f["code"])
        item = dict(name=f["name"], code=f"{f['ex']}: {f['code']}", value=value, mcap=mcap,
                    headline=f["headline"][:300], pdf=f["pdf"])
        if value is None or (mcap is None and value < MIN_CR):
            check.append(item)
        elif value >= MIN_CR or value / mcap * 100 >= MIN_PCT:
            major.append(item)
    major.sort(key=lambda i: i["value"] / i["mcap"] if i["mcap"] else 0, reverse=True)

    day = NOW.strftime("%Y-%m-%d")
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            "<style>body{font:15px sans-serif;margin:16px}table{border-collapse:collapse}"
            "td,th{border:1px solid #ccc;padding:6px;text-align:left;vertical-align:top}</style>"
            f"<h1>Order wins, {NOW:%d %b %Y}</h1><p>Figures are read automatically from filings. "
            "Check the filing before acting.</p>"
            + table("Major orders", major) + table("Value unclear, check manually", check))
    (docs / f"{day}.html").write_text(page, encoding="utf-8")
    (docs / "index.html").write_text(page, encoding="utf-8")

    lines = [f"<b>Major orders {NOW:%d %b}</b>: {len(major)} found, {len(check)} to check"]
    if failed:
        lines.append(f"⚠️ {failed[0]} data could not be fetched. This list is incomplete.")
    for i in major[:10]:
        flag = "🔥 " if i["mcap"] and i["value"] > i["mcap"] else ""
        lines.append(f"{flag}{html.escape(i['name'])}: ₹{fmt(i['value'])} cr ({pct(i)} of m-cap)")
    lines.append(f"Details: {os.environ['PAGE_URL'].rstrip('/')}/{day}.html")
    pathlib.Path("message.txt").write_text("\n".join(lines), encoding="utf-8")
    state.write_text(json.dumps(seen[-20000:]))

if __name__ == "__main__":
    import sys
    if "--send" in sys.argv:      # after the page has been pushed
        telegram(pathlib.Path("message.txt").read_text(encoding="utf-8"))
    else:
        main()
