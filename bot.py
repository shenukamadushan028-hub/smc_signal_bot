import os, json, re, urllib.request, urllib.parse
from datetime import datetime, timezone

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

# ETH, SOL, XRP නැහැ. BTC bias එකට විතරයි
COINS = ["DOGE","LINK","ADA","XLM","AVAX","NEAR","SUI","APT","ARB","OP",
         "INJ","TIA","SEI","FET","RENDER","AAVE","UNI","LTC","DOT","ATOM",
         "MMT","HYPE","MAGMA","ALGO","RIVER","CC","NIGHT","PIEVERSE","AGT"]

BAD = ["hack","exploit","ban","lawsuit","sec","crash","stolen","fraud","delist"]

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode(errors="ignore")

def get_json(url):
    return json.loads(get(url))

def send(text):
    data = urllib.parse.urlencode({"chat_id":CHAT_ID,"text":text}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=20)

def candles(sym, tf, limit=150):
    rows = get_json(f"https://data-api.binance.vision/api/v3/klines?symbol={sym}&interval={tf}&limit={limit}")
    return [{"o":float(r[1]),"h":float(r[2]),"l":float(r[3]),"c":float(r[4]),"v":float(r[5])} for r in rows[:-1]]

def structure(cs):
    # EMA නැහැ, structure එකෙන්මයි: HH+HL = BUY, LH+LL = SELL
    old, new = cs[-24:-12], cs[-12:]
    hh = max(c["h"] for c in new) > max(c["h"] for c in old)
    hl = min(c["l"] for c in new) > min(c["l"] for c in old)
    lh = max(c["h"] for c in new) < max(c["h"] for c in old)
    ll = min(c["l"] for c in new) < min(c["l"] for c in old)
    if hh and not ll: return "BUY"
    if ll and not hh: return "SELL"
    if hl and not lh: return "BUY"
    if lh and not hl: return "SELL"
    return "BUY" if cs[-1]["c"] > (max(c["h"] for c in cs[-24:]) + min(c["l"] for c in cs[-24:]))/2 else "SELL"

def sweep(cs, side):
    # Wick එකෙන් level එක කඩලා, ආපහු ඇතුලට close වෙලාද
    for i in range(len(cs)-1, len(cs)-13, -1):
        prior = cs[i-20:i]
        if side == "BUY":
            level = min(c["l"] for c in prior)
            if cs[i]["l"] < level and cs[i]["c"] > level:
                return i, cs[i]["l"]
        else:
            level = max(c["h"] for c in prior)
            if cs[i]["h"] > level and cs[i]["c"] < level:
                return i, cs[i]["h"]
    return None, None

def mss_fvg(cs, side, start):
    # Sweep එකෙන් පස්සේ MSS + Displacement + FVG
    for i in range(start+1, len(cs)):
        prior = cs[max(0,i-10):i]
        body = abs(cs[i]["c"]-cs[i]["o"])
        avg = sum(abs(c["c"]-c["o"]) for c in cs[i-20:i])/20
        if avg == 0 or body < avg*1.5:
            continue
        if side == "BUY" and cs[i]["c"] > max(c["h"] for c in prior):
            if i+1 < len(cs) and cs[i+1]["l"] > cs[i-1]["h"]:
                return i, (cs[i-1]["h"], cs[i+1]["l"]), body/avg, cs[i]["v"]
        if side == "SELL" and cs[i]["c"] < min(c["l"] for c in prior):
            if i+1 < len(cs) and cs[i+1]["h"] < cs[i-1]["l"]:
                return i, (cs[i+1]["h"], cs[i-1]["l"]), body/avg, cs[i]["v"]
    return None, None, 0, 0

def bad_news(sym):
    for feed in ["https://www.coindesk.com/arc/outboundfeeds/rss/",
                 "https://cointelegraph.com/rss"]:
        try:
            for t in re.findall(r"<title>(.*?)</title>", get(feed), re.I|re.S):
                low = t.lower()
                if sym.lower() in low and any(w in low for w in BAD):
                    return True
        except Exception as e:
            print("news", e)
    return False

def analyze(sym, btc_side, btc_m15):
    h4 = candles(sym, "4h"); h1 = candles(sym, "1h")
    m15 = candles(sym, "15m"); m5 = candles(sym, "5m")

    side = structure(h4)
    if not side or structure(h1) != side:      # 4H + 1H එකම පැත්ත වෙන්න ඕනි
        return None
    if side != btc_side:                        # BTC filter
        return None
    if bad_news(sym.replace("USDT","")):        # News filter
        return None

    price = m15[-1]["c"]; score = 4; reasons = ["4H+1H Bias", "BTC Filter"]

    hi = max(c["h"] for c in h4[-40:]); lo = min(c["l"] for c in h4[-40:])
    mid = (hi+lo)/2
    if side == "BUY" and price >= mid: return None
    if side == "SELL" and price <= mid: return None
    score += 1; reasons.append("Discount" if side=="BUY" else "Premium")

    i15, extreme = sweep(m15, side)
    i5, extreme5 = sweep(m5, side)
    if i15 is None and i5 is None: return None
    if i15 is not None and i5 is not None:
        score += 1; reasons.append("5M+15M Sweep")
    else:
        reasons.append("15M Sweep" if i15 is not None else "5M Sweep")
    if extreme is None: extreme = extreme5

    idx, fvg, disp, vol = mss_fvg(m15, side, i15 if i15 is not None else len(m15)-12)
    if idx is None: return None
    reasons.append("MSS + Displacement + FVG")
    if disp >= 2: score += 1; reasons.append("Strong Displacement")

    # Price එක FVG එක ලඟද, නැත්තම් chase වෙනවා
    zone_lo, zone_hi = min(fvg), max(fvg)
    gap = zone_hi - zone_lo
    if price < zone_lo - gap or price > zone_hi + gap:
        return None

    # Bonus: Volume
    avg_vol = sum(c["v"] for c in m15[-20:])/20
    if avg_vol and vol > avg_vol*1.5:
        score += 1; reasons.append("Volume")

    # Bonus: SMT, BTC එක අලුත් extreme එකක් ගහද්දී coin එක ගහන්නේ නැහැ
    if side == "BUY" and min(c["l"] for c in btc_m15[-5:]) < min(c["l"] for c in btc_m15[-20:-5]) \
       and min(c["l"] for c in m15[-5:]) > min(c["l"] for c in m15[-20:-5]):
        score += 1; reasons.append("SMT")
    if side == "SELL" and max(c["h"] for c in btc_m15[-5:]) > max(c["h"] for c in btc_m15[-20:-5]) \
       and max(c["h"] for c in m15[-5:]) < max(c["h"] for c in m15[-20:-5]):
        score += 1; reasons.append("SMT")

    # Bonus: Killzone
    hour = datetime.now(timezone.utc).hour
    if hour in range(7,11) or hour in range(13,17):
        score += 1; reasons.append("Killzone")

    if score < 7:
        return None

    # SL sweep එකට එහායින්, TP ඊලඟ liquidity එකට
    if side == "BUY":
        sl = extreme * 0.999; risk = price - sl
        targets = sorted(c["h"] for c in h1[-60:] if c["h"] > price)
        if not targets: return None
        tp2 = targets[-1]
        if tp2 - price < risk*2: return None
        tp1 = price + risk*2
    else:
        sl = extreme * 1.001; risk = sl - price
        targets = sorted(c["l"] for c in h1[-60:] if c["l"] < price)
        if not targets: return None
        tp2 = targets[0]
        if price - tp2 < risk*2: return None
        tp1 = price - risk*2

    icon = "🟢" if side == "BUY" else "🔴"
    strong = " ⭐ STRONG" if score >= 9 else ""
    txt = f"{icon} {sym} {side}{strong}\nScore: {score}/10\nEntry: {price}\nSL: {round(sl,6)}\nTP1: {round(tp1,6)} (1:2)\nTP2: {round(tp2,6)} (Liquidity)\n"
    return txt + "\n".join("✔ "+r for r in reasons)

btc_h4 = candles("BTCUSDT", "4h"); btc_h1 = candles("BTCUSDT", "1h")
btc_side = structure(btc_h4) or structure(btc_h1)
btc_m15 = candles("BTCUSDT", "15m")

# BTC එක එකපාර වැටුනොත් long නවත්තනවා
btc_drop = (btc_m15[-1]["c"] - btc_m15[-2]["c"]) / btc_m15[-2]["c"] * 100

signals = []
for coin in COINS:
    sym = coin + "USDT"
    try:
        if btc_drop < -1.5:
            print("BTC crash filter on")
            break
        result = analyze(sym, btc_side, btc_m15)
        if result: signals.append(result)
    except Exception as e:
        print(sym, e)   # Binance එකේ නැති coin මෙතන skip වෙනවා

if signals:
    send("SMC + ICT SIGNALS\nBTC Bias: "+str(btc_side)+"\n\n"+"\n\n".join(signals))
else:
    send(f"Scan kala machan.\nBTC Bias: {btc_side}\nCoins {len(COINS)}k baluwa, Score 7+ setup ekak na.")
print("Done")
