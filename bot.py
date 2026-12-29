import os, json, re, urllib.request, urllib.parse
from datetime import datetime, timezone

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
STABLE = {"USDT","USDC","DAI","FDUSD","TUSD","USDE","WBTC","WETH","STETH"}
GOOD = ["etf","approved","partnership","upgrade","adoption","record","surge","bullish","launch","integration"]
BAD = ["hack","exploit","ban","lawsuit","sec","crash","bearish","stolen","fraud","delist"]

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode(errors="ignore")

def get_json(url):
    return json.loads(get(url))

def send(text):
    data = urllib.parse.urlencode({"chat_id":CHAT_ID,"text":text}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=20)

def candles(sym, tf, limit=120):
    rows = get_json(f"https://data-api.binance.vision/api/v3/klines?symbol={sym}&interval={tf}&limit={limit}")
    return [{"o":float(r[1]),"h":float(r[2]),"l":float(r[3]),"c":float(r[4])} for r in rows[:-1]]

def ema(vals, p=50):
    k = 2/(p+1); e = vals[0]
    for v in vals[1:]: e = v*k + e*(1-k)
    return e

def bias(cs):
    price = cs[-1]["c"]
    e = ema([c["c"] for c in cs])
    hh = max(c["h"] for c in cs[-20:-10]) < max(c["h"] for c in cs[-10:])
    ll = min(c["l"] for c in cs[-20:-10]) > min(c["l"] for c in cs[-10:])
    if price > e and hh: return "BUY"
    if price < e and ll: return "SELL"
    return "BUY" if price > e else "SELL"

def news_score(name, sym):
    score = 0; found = []
    for feed in ["https://www.coindesk.com/arc/outboundfeeds/rss/",
                 "https://cointelegraph.com/rss"]:
        try:
            titles = re.findall(r"<title>(.*?)</title>", get(feed), re.I|re.S)
            for t in titles:
                low = t.lower()
                if name.lower() in low or sym.lower() in low:
                    if any(w in low for w in GOOD): score += 1; found.append("Good news")
                    if any(w in low for w in BAD): score -= 1; found.append("Bad news")
        except Exception as e:
            print("news", e)
    return max(-2, min(2, score)), found[:1]

def analyze(sym, name, btc_bias):
    h4 = candles(sym, "4h"); h1 = candles(sym, "1h"); m15 = candles(sym, "15m")
    side = bias(h1)
    if sym != "BTCUSDT" and side != btc_bias:
        return None
    price = m15[-1]["c"]; score = 0; reasons = []
    if bias(h4) == side: score += 2; reasons.append("4H+1H Bias")
    else: score += 1; reasons.append("1H Bias")
    if sym == "BTCUSDT" or side == btc_bias: score += 1; reasons.append("BTC Filter")
    hi = max(c["h"] for c in h1[-50:]); lo = min(c["l"] for c in h1[-50:])
    mid = (hi+lo)/2
    if (side=="BUY" and price<mid) or (side=="SELL" and price>mid):
        score += 1; reasons.append("Discount" if side=="BUY" else "Premium")
    recent = m15[-15:]
    if side=="BUY" and min(c["l"] for c in recent[-5:]) < min(c["l"] for c in recent[:-5]):
        score += 1; reasons.append("Liquidity Sweep")
    if side=="SELL" and max(c["h"] for c in recent[-5:]) > max(c["h"] for c in recent[:-5]):
        score += 1; reasons.append("Liquidity Sweep")
    fvg = False
    for i in range(len(m15)-1, len(m15)-7, -1):
        if side=="BUY" and m15[i]["l"] > m15[i-2]["h"]: fvg = True
        if side=="SELL" and m15[i]["h"] < m15[i-2]["l"]: fvg = True
    if fvg: score += 2; reasons.append("15M FVG")
    body = abs(m15[-1]["c"]-m15[-1]["o"])
    avg = sum(abs(c["c"]-c["o"]) for c in m15[-20:])/20
    if body > avg*1.5: score += 1; reasons.append("Displacement")
    hour = datetime.now(timezone.utc).hour
    if hour in range(7,11) or hour in range(13,17):
        score += 1; reasons.append("Killzone")
    ns, nf = news_score(name, sym.replace("USDT",""))
    if side=="BUY": score += ns
    else: score -= ns
    reasons += nf
    if score < 7 or not fvg:
        return None
    if side=="BUY":
        sl = min(c["l"] for c in m15[-12:]); risk = price-sl
        tp1, tp2 = price+risk*2, price+risk*3
    else:
        sl = max(c["h"] for c in m15[-12:]); risk = sl-price
        tp1, tp2 = price-risk*2, price-risk*3
    icon = "🟢" if side=="BUY" else "🔴"
    txt = f"{icon} {sym} {side}  Score: {score}/10\nEntry: {price}\nSL: {sl}\nTP1: {tp1} (1:2)\nTP2: {tp2} (1:3)\n"
    txt += "\n".join("✔ "+r for r in reasons)
    return txt

btc_bias = bias(candles("BTCUSDT","1h"))
coins = get_json("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=30&page=1")
picked = []
for coin in coins:
    s = coin["symbol"].upper()
    if s not in STABLE: picked.append((s+"USDT", coin["name"]))
    if len(picked)==20: break

signals = []
for sym, name in picked:
    try:
        result = analyze(sym, name, btc_bias)
        if result: signals.append(result)
    except Exception as e:
        print(sym, e)

if signals:
    send("SMC + ICT SIGNALS\nBTC Bias: "+btc_bias+"\n\n"+"\n\n".join(signals))
else:
    send(f"Scan kala machan.\nBTC Bias: {btc_bias}\nCoins {len(picked)}k baluwa, Score 7+ setup ekak na.")
print("Done")
