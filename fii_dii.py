"""Send the latest FII/DII cash-market figures from NSE to Telegram."""
import os
import sys
import time
from pathlib import Path

import requests

API = "https://www.nseindia.com/api/fiidiiTradeReact"
STATE = Path("fii_dii_last_sent.txt")
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/reports/fii-dii",
}


def fetch(tries=3):
    for attempt in range(1, tries + 1):
        try:
            with requests.Session() as s:
                s.headers.update(HEADERS)
                s.get("https://www.nseindia.com", timeout=20)  # collect cookies
                r = s.get(API, timeout=20)
                r.raise_for_status()
                rows = r.json()
                if rows:
                    return rows
                raise ValueError("empty response")
        except (requests.RequestException, ValueError) as e:
            print(f"Attempt {attempt} failed: {e}")
            if attempt < tries:
                time.sleep(30)
    sys.exit("Could not get data from NSE")


def num(value):
    return float(str(value).replace(",", ""))


def build(rows):
    lines = [f"FII / DII activity: {rows[0]['date']}",
             "NSE cash market, ₹ crore (provisional)"]
    total = 0.0
    for row in sorted(rows, key=lambda x: "DII" in x["category"]):
        name = "DII" if "DII" in row["category"] else "FII/FPI"
        buy, sell, net = (num(row[k]) for k in ("buyValue", "sellValue", "netValue"))
        total += net
        icon = "🟢" if net >= 0 else "🔴"
        action = "net buyer" if net >= 0 else "net seller"
        lines += ["", f"{icon} {name} ({action})",
                  f"Buy:  {buy:,.2f}",
                  f"Sell: {sell:,.2f}",
                  f"Net:  {net:+,.2f}"]
    lines += ["", f"Combined net: {total:+,.2f}"]
    return "\n".join(lines)


def send(text):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat_id, "text": text}, timeout=20)
    except requests.RequestException:
        sys.exit("Could not reach Telegram")  # avoid printing the token
    if not r.ok:
        sys.exit(f"Telegram error {r.status_code}: {r.text}")


def main():
    rows = fetch()
    date = rows[0]["date"]
    if STATE.exists() and STATE.read_text().strip() == date:
        print(f"{date} already sent (or market holiday). Nothing to do.")
        return
    send(build(rows))
    STATE.write_text(date)
    print(f"Sent {date}")


if __name__ == "__main__":
    main()
