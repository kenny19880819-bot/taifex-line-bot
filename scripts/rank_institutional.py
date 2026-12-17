"""Build or send two same-day official rankings per market; sending is explicit."""
import argparse
import html
import json
import os
import re
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

TW = "https://www.twse.com.tw/rwd/zh/"
OT = "https://www.tpex.org.tw/www/zh-tw/"
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
LABELS = {"twse": "上市", "tpex": "上櫃"}
SOURCES = {
    "twse": "https://www.twse.com.tw/zh/trading/foreign/t86.html",
    "tpex": "https://www.tpex.org.tw/zh-tw/mainboard/trading/major-institutional/detail/day.html",
}


def number(value):
    return int(value.replace(",", "").strip())


def get(url, **params):
    req = Request(url + "?" + urlencode({**params, "response": "json"}),
                  headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urlopen(req, timeout=25) as response:
        return json.load(response)


def fields(table):
    return [v.strip() for v in table["fields"]]


def flows(payload, market, day):
    if payload.get("stat", "").lower() != "ok":
        return []
    if market == "twse":
        if payload.get("date") != day.strftime("%Y%m%d"):
            return []
        names = fields(payload)
        indexes = [names.index(n) for n in ("證券代號", "證券名稱", "外陸資買賣超股數(不含外資自營商)", "投信買賣超股數")]
        return [(row[indexes[0]].strip(), row[indexes[1]].strip(),
                 number(row[indexes[2]]), number(row[indexes[3]])) for row in payload["data"]]

    roc = f"{day.year - 1911}/{day:%m/%d}"
    table = next((t for t in payload["tables"] if t.get("title") == "三大法人買賣明細資訊" and t.get("date") == roc), None)
    if not table:
        return []
    expected = ["代號", "名稱"] + ["買進股數", "賣出股數", "買賣超股數"] * 7 + ["三大法人買賣超股數合計"]
    if fields(table) != expected:
        raise ValueError("櫃買中心法人欄位已變更")
    result = []
    for row in table["data"]:
        net = [number(row[i]) for i in range(4, 24, 3)]
        foreign, foreign_dealer, foreign_total, trust, dealer, hedge, dealer_total = net
        if (foreign + foreign_dealer != foreign_total or dealer + hedge != dealer_total
                or foreign + trust + dealer_total != number(row[23])):
            raise ValueError("櫃買中心法人合計未通過檢核")
        result.append((row[0].strip(), row[1].strip(), foreign, trust))
    return result


def prices(payload, market, day):
    if payload.get("stat", "").lower() != "ok" or payload.get("date") != day.strftime("%Y%m%d"):
        return {}
    for table in payload["tables"]:
        names = fields(table) if "fields" in table else []
        if market == "twse" and all(n in names for n in ("證券代號", "收盤價", "漲跌(+/-)", "漲跌價差")):
            a, b, c, d = [names.index(n) for n in ("證券代號", "收盤價", "漲跌(+/-)", "漲跌價差")]
            return {r[a].strip(): (r[b].strip(), re.sub(r"<[^>]*>", "", html.unescape(r[c])).strip() + r[d].strip()) for r in table["data"]}
        if market == "tpex" and all(n in names for n in ("代號", "收盤", "漲跌")):
            a, b, c = [names.index(n) for n in ("代號", "收盤", "漲跌")]
            return {r[a].strip(): (r[b].strip(), r[c].strip()) for r in table["data"]}
    raise ValueError(f"{market} 找不到收盤價欄位")


def lot_size(code, market):
    return 100 if market == "tpex" and len(code) == 6 and code[-1] in "CK" else 1000


def rank(rows, column, market):
    items = [(code, name, shares, Decimal(shares) / lot_size(code, market))
             for code, name, *nets in rows if (shares := nets[column])]
    return (sorted((r for r in items if r[2] > 0), key=lambda r: (-r[3], r[0]))[:50],
            sorted((r for r in items if r[2] < 0), key=lambda r: (r[3], r[0]))[:50])


def output(key, value):
    print(f"{key}={value}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def render(out, title, day, columns, quote, source):
    im = Image.new("RGB", (1400, 2220), "#f4f7fc")
    d = ImageDraw.Draw(im)
    font = lambda s: ImageFont.truetype(FONT, s, index=3)
    big, medium, small = font(48), font(26), font(22)
    d.rectangle((0, 0, 1400, 145), fill="#143051")
    d.text((42, 32), title, font=big, fill="white")
    d.text((43, 102), f"{day}    買賣超各 50 名｜依淨買賣張數排序", font=small, fill="#c6dcf7")
    for side, x, rows, color in zip(("買超", "賣超"), (30, 715), columns, ("#b81d38", "#007052")):
        d.rounded_rectangle((x, 165, x + 655, 2119), radius=12, fill="white")
        d.text((x + 16, 181), f"{side}（{len(rows)} 名）", font=medium, fill=color)
        offsets = (18, 75, 390, 521, 636)
        for pos, heading in zip(offsets, ("排名", "代號／名稱", "超張數", "收盤", "漲跌")):
            d.text((x + pos, 230), heading, font=small, fill="#52637b", anchor="ra" if pos >= 390 else None)
        for i, (code, name, _, lots) in enumerate(rows, 1):
            y = 270 + (i - 1) * 36
            if i % 2 == 0:
                d.rectangle((x + 8, y - 5, x + 646, y + 29), fill="#f2f6fb")
            label = f"{code} {name}"
            if d.textlength(label, font=small) > 234:
                while d.textlength(label + "…", font=small) > 234:
                    label = label[:-1]
                label += "…"
            close, change = quote.get(code, ("—", "—"))
            change_color = "#b81d38" if change.startswith("+") else "#007052" if change.startswith("-") else "#202c41"
            d.text((x + 18, y), str(i), font=small, fill="#52637b")
            d.text((x + 75, y), label, font=small, fill="#202c41")
            shown = lots.quantize(Decimal(1), rounding=ROUND_HALF_UP)
            formatted = f"{shown:+,}" if shown else ("<1" if lots > 0 else "−<1")
            d.text((x + 390, y), formatted, font=small, fill=color, anchor="ra")
            d.text((x + 521, y), close, font=small, fill="#202c41", anchor="ra")
            d.text((x + 636, y), change, font=small, fill=change_color, anchor="ra")
    d.text((34, 2152), f"資料：{source}　外資不含外資自營商｜張數四捨五入，按未進位數排序", font=small, fill="#52637b")
    im.save(out, quality=91, optimize=True)
    im.thumbnail((800, 1300))
    im.save(out.with_name(out.stem + "-preview.jpg"), quality=76, optimize=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("market", choices=LABELS)
    ap.add_argument("--date", type=date.fromisoformat)
    ap.add_argument("--flows", type=Path)
    ap.add_argument("--prices", type=Path)
    ap.add_argument("--out", type=Path, default=Path("reports/institutional"))
    ap.add_argument("--send", action="store_true")
    a = ap.parse_args()
    day = a.date or datetime.now(ZoneInfo("Asia/Taipei")).date()
    stamp = a.out / f"sent_{a.market}.txt"
    if stamp.exists() and str(day) in stamp.read_text().splitlines():
        output("status", "already_sent")
        return
    names = [f"{day}-{a.market}-{investor}.jpg" for investor in ("foreign", "trust")]
    if a.send:
        if a.date or a.flows or a.prices or a.out != Path("reports/institutional"):
            ap.error("送出只接受正式的當日設定")
        import requests
        from send_line import raw_url, wait_until_public
        msgs = [{"type":"text", "text":f"{day} {LABELS[a.market]}外資、投信買賣超各 50 名\n來源：{SOURCES[a.market]}"}]
        for filename in names:
            if not (a.out / filename).is_file():
                raise ValueError(f"找不到當日圖片：{filename}")
            pic = raw_url("institutional/" + filename)
            preview = raw_url("institutional/" + filename.removesuffix(".jpg") + "-preview.jpg")
            wait_until_public(pic)
            wait_until_public(preview)
            msgs.append({"type":"image", "originalContentUrl":pic, "previewImageUrl":preview})
        group = os.environ["LINE_GROUP_ID"]
        key = str(uuid5(NAMESPACE_URL, f"institutions/v1/{os.environ['GITHUB_REPOSITORY']}/{group}/{a.market}/{day}"))
        resp = requests.post("https://api.line.me/v2/bot/message/push", headers={
            "Authorization": "Bearer " + os.environ["LINE_CHANNEL_ACCESS_TOKEN"], "X-Line-Retry-Key": key,
        }, json={"to":group,"messages":msgs}, timeout=30)
        if not (resp.status_code == 409 and resp.headers.get("x-line-accepted-request-id")):
            if not 200 <= resp.status_code < 300:
                raise RuntimeError(f"LINE 回傳 HTTP {resp.status_code}")
        with stamp.open("a", encoding="utf-8") as f:
            f.write(f"{day}\n")
        return

    roc = f"{day.year - 1911}/{day:%m/%d}"
    date_key = day.strftime("%Y%m%d")
    def payload(path, url, **params):
        return json.loads(path.read_text(encoding="utf-8")) if path else get(url, **params)
    if a.market == "twse":
        flow = payload(a.flows, TW + "fund/T86", date=date_key, selectType="ALLBUT0999")
    else:
        flow = payload(a.flows, OT + "insti/dailyTrade", type="Daily", sect="EW", date=roc, id="")
    rows = flows(flow, a.market, day)
    if not rows:
        output("status", "not_found")
        return
    if a.market == "twse":
        close = payload(a.prices, TW + "afterTrading/MI_INDEX", date=date_key, type="ALLBUT0999")
    else:
        close = payload(a.prices, OT + "afterTrading/otc", date=roc, type="EW", id="")
    quote = prices(close, a.market, day)
    if not quote:
        output("status", "not_found")
        return
    a.out.mkdir(parents=True, exist_ok=True)
    for i, (name, investor) in enumerate(zip(names, ("外資", "投信"))):
        render(a.out / name, f"{LABELS[a.market]}{investor}買賣超", day,
               rank(rows, i, a.market), quote, "臺灣證券交易所" if a.market == "twse" else "證券櫃檯買賣中心")
    output("status", "new")


if __name__ == "__main__":
    main()
