#!/usr/bin/env python3
"""Daily metal price changes for India -> Telegram. Free sources, no paid keys."""
import html, os, re, sys
from datetime import date, datetime, timedelta

import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (personal daily price alert)"}
IBJA = "https://www.ibjarates.com/"
LME = "https://www.westmetall.com/en/markdaten.php?action=table&field=LME_{}_cash"
FX = "https://api.frankfurter.app/{}?from=USD&to=INR"
BASE = {"Copper": "Cu", "Aluminium": "Al", "Zinc": "Zn",
        "Nickel": "Ni", "Lead": "Pb", "Tin": "Sn"}


def get(url):
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    return r


def rows(page):
    for tr in BeautifulSoup(page, "html.parser").find_all("tr"):
        yield [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]


def num(text):
    return float(text.replace(",", ""))


def parse_ibja(page):
    """{date: [999, 995, 916, 750, 585, silver, platinum]}. PM table follows AM, so PM wins."""
    out = {}
    for c in rows(page):
        if len(c) >= 8 and re.fullmatch(r"\d{2}/\d{2}/\d{4}", c[0]):
            try:
                day = datetime.strptime(c[0], "%d/%m/%Y").date()
                out[day] = [num(x) for x in c[1:8]]
            except ValueError:
                continue
    return out


def parse_lme(page):
    """{date: cash price in USD per tonne}"""
    out = {}
    for c in rows(page):
        if len(c) >= 2:
            try:
                out[datetime.strptime(c[0], "%d. %B %Y").date()] = num(c[1])
            except ValueError:
                continue
    return out


def last_two(data):
    days = sorted(data)[-2:]
    if len(days) < 2:
        raise ValueError("fewer than 2 days of data (page layout may have changed)")
    return days


def line(name, now, before, unit):
    diff = now - before
    mark = "🔺" if diff > 0 else "🔻" if diff < 0 else "▪️"
    return f"{mark} {name}: ₹{now:,.2f}/{unit} ({diff:+,.2f}, {diff / before:+.2%})"


def precious():
    data = parse_ibja(get(IBJA).text)
    prev, cur = last_two(data)
    out = [f"<b>Precious metals (IBJA, {cur:%d %b} vs {prev:%d %b})</b>"]
    for name, i, unit in (("Gold 24K", 0, "10g"), ("Gold 22K", 2, "10g"),
                          ("Silver", 5, "kg"), ("Platinum", 6, "10g")):
        out.append(line(name, data[cur][i], data[prev][i], unit))
    return out


def rate(day):
    return get(FX.format(day.isoformat())).json()["rates"]["INR"]


def base_metals():
    out, fx, header = [], {}, None
    for name, code in BASE.items():
        try:
            data = parse_lme(get(LME.format(code)).text)
            prev, cur = last_two(data)
            for d in (prev, cur):
                fx.setdefault(d, rate(d))
            header = header or f"<b>Base metals (LME cash in ₹, {cur:%d %b} vs {prev:%d %b})</b>"
            out.append(line(name, data[cur] * fx[cur] / 1000, data[prev] * fx[prev] / 1000, "kg"))
        except Exception as e:
            out.append(f"⚠️ {name}: not available ({html.escape(type(e).__name__)})")
            print(name, e, file=sys.stderr)
    return [header or "<b>Base metals</b>"] + out


# (name, symbol) from each free API. Unit sizes are in grams.
CHARTS = [("Palladium", "XPD"), ("Steel", "JBP"), ("Cobalt", "CO"),
          ("Lithium", "LC"), ("Uranium", "UXA")]
MPA = [("Iron ore", "IRON"), ("Rhodium", "XRH"), ("Molybdenum", "XMO"),
       ("Gallium", "XGA"), ("Indium", "XIN"), ("Neodymium", "XND"), ("Tellurium", "XTE")]
TROY_OZ, OZ = 31.1035, 28.3495


def pct_line(name, price, unit, pct):
    if pct is None:
        return f"▪️ {name}: ₹{price:,.2f}/{unit} (change not available)"
    mark = "🔺" if pct > 0 else "🔻" if pct < 0 else "▪️"
    return f"{mark} {name}: ₹{price:,.2f}/{unit} ({pct:+.2f}%)"


def steel_and_others():
    r = requests.get("https://api.metalcharts.org/v1/prices", params={"currency": "INR"},
                     headers={"Authorization": f"Bearer {os.environ['METALCHARTS_KEY']}"}, timeout=30)
    r.raise_for_status()
    data = r.json()["data"]
    out = ["<b>Steel, palladium and others (MetalCharts, 24h change)</b>"]
    for name, code in CHARTS:
        q = data.get(code)
        if not q:
            out.append(f"⚠️ {name}: not available")
            continue
        price, unit = q["price"], q["unit"]
        if unit == "toz":
            price, unit = price * 10 / TROY_OZ, "10g"
        old = " (old quote)" if q.get("stale") else ""
        out.append(pct_line(name, price, unit, q.get("changePercent24h")) + old)
    return out


def previous_weekday(day):
    day -= timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def mpa(path):
    r = requests.get(f"https://api.metalpriceapi.com/v1/{path}",
                     params={"base": "USD", "currencies": ",".join(["INR"] + [c for _, c in MPA])},
                     headers={"X-API-KEY": os.environ["METALPRICE_KEY"]}, timeout=30)
    r.raise_for_status()
    body = r.json()
    if not body.get("success"):
        raise RuntimeError(body.get("error"))
    return body["rates"]


def minor_metals():
    now, before = mpa("latest"), mpa(previous_weekday(date.today()).isoformat())
    out = ["<b>Iron ore and minor metals (MetalpriceAPI)</b>"]
    for name, code in MPA:
        if not now.get(code) or not before.get(code):
            out.append(f"⚠️ {name}: not available")
            continue
        grams = TROY_OZ if code == "XRH" else OZ
        unit, size = (("tonne", 1e6) if code == "IRON" else
                      ("10g", 10) if code == "XRH" else ("kg", 1000))
        # rates are ounces per 1 USD, so price per ounce is 1 / rate
        a = now["INR"] / now[code] / grams * size
        b = before["INR"] / before[code] / grams * size
        out.append(line(name, a, b, unit))
    return out


def build():
    msg = [f"<b>Metal prices, India: {date.today():%d %b %Y}</b>", ""]
    failed = False
    for section in (precious, base_metals, steel_and_others, minor_metals):
        try:
            part = section()
            failed |= any(x.startswith("⚠️") for x in part)
            msg += part + [""]
        except Exception as e:
            failed = True
            msg += [f"⚠️ {section.__name__} source failed: {html.escape(type(e).__name__)}", ""]
            print(section.__name__, e, file=sys.stderr)
    msg += ["Excludes GST, duty and local premiums. Base metals are international "
            "prices converted to rupees.",
            '<a href="https://metalcharts.org">Metal prices by MetalCharts</a> | '
            '<a href="https://metalpriceapi.com">MetalpriceAPI</a>',
            'Govt of India monthly index (WPI): <a href="https://eaindustry.nic.in">eaindustry.nic.in</a>']
    return "\n".join(msg), failed


def send(text):
    r = requests.post(
        f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage",
        json={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text,
              "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=30)
    if not r.ok:
        sys.exit(f"Telegram error {r.status_code}: {r.json().get('description')}")


if __name__ == "__main__":
    text, failed = build()
    print(text)
    if "--dry-run" not in sys.argv:
        send(text)
    sys.exit(1 if failed else 0)
