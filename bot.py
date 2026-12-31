import os, json, re
import urllib.request, urllib.parse
from datetime import datetime, timezone

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
STATE_FILE = "state.json"
MAX_OPEN = 3

COINS = ["DOGE","LINK","ADA","XLM","AVAX","NEAR","SUI","APT","ARB","OP",
"INJ","TIA","SEI","FET","RENDER","AAVE","UNI","LTC","DOT","ATOM",
"ALGO","TRX","BCH","FIL","ETC","ICP","HBAR","VET","THETA","SAND",
"MANA","AXS","GALA","IMX","LDO","CRV","SNX","COMP","SUSHI","1INCH",
"ZIL","ENJ","CHZ","BAT","ZRX","PEPE","SHIB","WIF","BONK","FLOKI",
"JUP","PYTH","ENA","ONDO","PENDLE","ETHFI","STRK","TAO","HYPE","W"]

BAD = ["hack","exploit","ban","lawsuit","sec","crash",
"stolen","fraud","delist"]
STATS = {"bias1h":0,"btc":0,"news":0,"sweep":0,"mss":0,
"far":0,"score":0,"rr":0,"dup":0,"ok":0,"error":0}
ERRORS = []

def get(url):
    req = urllib.request.Request(url,
        headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode(errors="ignore")

def get_json(url):
    return json.loads(get(url))

def send(text):
    data = urllib.parse.urlencode(
        {"chat_id":CHAT_ID,"text":text}).encode()
    url = "https://api.telegram.org/bot"
    url += TOKEN + "/sendMessage"
    urllib.request.urlopen(url, data=data, timeout=20)

def candles(sym, tf, limit=150):
    url = "https://data-api.binance.vision"
    url += "/api/v3/klines?symbol=" + sym
    url += "&interval=" + tf
    url += "&limit=" + str(limit)
    rows = get_json(url)
    out = []
    for r in rows[:-1]:
        out.append({"t":r[0]//1000,"o":float(r[1]),
        "h":float(r[2]),"l":float(r[3]),
        "c":float(r[4]),"v":float(r[5])})
    return out

def price_now(sym):
    url = "https://data-api.binance.vision"
    url += "/api/v3/ticker/price?symbol=" + sym
    return float(get_json(url)["price"])

def structure(cs):
    old = cs[-24:-12]
    new = cs[-12:]
    hh = max(c["h"] for c in new) > max(c["h"] for c in old)
    hl = min(c["l"] for c in new) > min(c["l"] for c in old)
    lh = max(c["h"] for c in new) < max(c["h"] for c in old)
    ll = min(c["l"] for c in new) < min(c["l"] for c in old)
    if hh and not ll:
        return "BUY"
    if ll and not hh:
        return "SELL"
    if hl and not lh:
        return "BUY"
    if lh and not hl:
        return "SELL"
    hi = max(c["h"] for c in cs[-24:])
    lo = min(c["l"] for c in cs[-24:])
    if cs[-1]["c"] > (hi + lo) / 2:
        return "BUY"
    return "SELL"

def sweep(cs, side):
    for i in range(len(cs)-1, len(cs)-17, -1):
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
    for i in range(start+1, len(cs)):
        prior = cs[max(0,i-10):i]
        body = abs(cs[i]["c"] - cs[i]["o"])
        avg = sum(abs(c["c"]-c["o"])
            for c in cs[i-20:i]) / 20
        if avg == 0 or body < avg * 1.2:
            continue
        if side == "BUY":
            if cs[i]["c"] > max(c["h"] for c in prior):
                if i+1 < len(cs):
                    if cs[i+1]["l"] > cs[i-1]["h"]:
                        fvg = (cs[i-1]["h"], cs[i+1]["l"])
                        return i, fvg, body/avg, cs[i]["v"]
        if side == "SELL":
            if cs[i]["c"] < min(c["l"] for c in prior):
                if i+1 < len(cs):
                    if cs[i+1]["h"] < cs[i-1]["l"]:
                        fvg = (cs[i+1]["h"], cs[i-1]["l"])
                        return i, fvg, body/avg, cs[i]["v"]
    return None, None, 0, 0

def bad_news(sym):
    feeds = ["https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss"]
    for feed in feeds:
        try:
            titles = re.findall(r"<title>(.*?)</title>",
                get(feed), re.I | re.S)
            for t in titles:
                low = t.lower()
                if sym.lower() in low:
                    if any(w in low for w in BAD):
                        return True
        except Exception as e:
            print("news", e)
    return False

def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {"open": [], "closed": []}

def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)

def check_open(state):
    still_open = []
    for s in state["open"]:
        try:
            opened = datetime.fromisoformat(s["opened_at"])
            opened = int(opened.timestamp())
            hit = None
            for c in candles(s["sym"], "1m", 1000):
                if c["t"] < opened:
                    continue
                if s["side"] == "SELL":
                    hit_sl = c["h"] >= s["sl"]
                    hit_tp = c["l"] <= s["tp1"]
                else:
                    hit_sl = c["l"] <= s["sl"]
                    hit_tp = c["h"] >= s["tp1"]
                if hit_sl:
                    hit = "SL ❌ -1R"
                    break
                if hit_tp:
                    hit = "TP1 ✅ +2R"
                    break
            if hit:
                msg = hit + "\n" + s["sym"] + " " + s["side"]
                msg += "\nEntry: " + str(s["entry"])
                msg += "\nSL: " + str(s["sl"])
                msg += "\nTP1: " + str(s["tp1"])
                msg += "\nScore: " + str(s["score"]) + "/10"
                send(msg)
                s["result"] = hit
                now = datetime.now(timezone.utc)
                s["closed_at"] = now.isoformat()
                state["closed"].append(s)
            else:
                still_open.append(s)
        except Exception as e:
            print("check", s["sym"], e)
            still_open.append(s)
    state["open"] = still_open

def analyze(sym, btc_side, btc_m15, state):
    if len(state["open"]) >= MAX_OPEN:
        STATS["dup"] += 1
        return None
    if any(s["sym"] == sym for s in state["open"]):
        STATS["dup"] += 1
        return None
    for s in state["closed"]:
        if s["sym"] == sym and s.get("closed_at"):
            closed = datetime.fromisoformat(s["closed_at"])
            diff = datetime.now(timezone.utc) - closed
            if diff.total_seconds() < 4 * 3600:
                STATS["dup"] += 1
                return None
    h4 = candles(sym, "4h")
    h1 = candles(sym, "1h")
    m15 = candles(sym, "15m")
    m5 = candles(sym, "5m")
    side = structure(h4)
    if structure(h1) != side:
        STATS["bias1h"] += 1
        return None
    if side != btc_side:
        STATS["btc"] += 1
        return None
    if bad_news(sym.replace("USDT", "")):
        STATS["news"] += 1
        return None
    price = price_now(sym)
    score = 5
    reasons = ["4H+1H Bias", "BTC Filter"]
    hi = max(c["h"] for c in h4[-40:])
    lo = min(c["l"] for c in h4[-40:])
    mid = (hi + lo) / 2
    if side == "BUY" and price < mid:
        score += 1
        reasons.append("Discount")
    if side == "SELL" and price > mid:
        score += 1
        reasons.append("Premium")
    i15, extreme = sweep(m15, side)
    i5, extreme5 = sweep(m5, side)
    if i15 is None and i5 is None:
        STATS["sweep"] += 1
        return None
    if i15 is not None and i5 is not None:
        score += 1
        reasons.append("5M+15M Sweep")
    elif i15 is not None:
        reasons.append("15M Sweep")
    else:
        reasons.append("5M Sweep")
    if extreme is None:
        extreme = extreme5
    start = i15 if i15 is not None else len(m15) - 16
    idx, fvg, disp, vol = mss_fvg(m15, side, start)
    tf_used = "15M"
    vol_cs = m15
    if idx is None:
        start = i5 if i5 is not None else len(m5) - 30
        idx, fvg, disp, vol = mss_fvg(m5, side, start)
        tf_used = "5M"
        vol_cs = m5
    if idx is None:
        STATS["mss"] += 1
        return None
    reasons.append(tf_used + " MSS + Displacement + FVG")
    if disp >= 2:
        score += 1
        reasons.append("Strong Displacement")
    zone_lo = min(fvg)
    zone_hi = max(fvg)
    gap = zone_hi - zone_lo
    if price < zone_lo - gap * 3:
        STATS["far"] += 1
        return None
    if price > zone_hi + gap * 3:
        STATS["far"] += 1
        return None
    avg_vol = sum(c["v"] for c in vol_cs[-20:]) / 20
    if avg_vol and vol > avg_vol * 1.5:
        score += 1
        reasons.append("Volume")
    btc_lo_new = min(c["l"] for c in btc_m15[-5:])
    btc_lo_old = min(c["l"] for c in btc_m15[-20:-5])
    coin_lo_new = min(c["l"] for c in m5[-5:])
    coin_lo_old = min(c["l"] for c in m5[-20:-5])
    if side == "BUY" and btc_lo_new < btc_lo_old:
        if coin_lo_new > coin_lo_old:
            score += 1
            reasons.append("SMT")
    btc_hi_new = max(c["h"] for c in btc_m15[-5:])
    btc_hi_old = max(c["h"] for c in btc_m15[-20:-5])
    coin_hi_new = max(c["h"] for c in m5[-5:])
    coin_hi_old = max(c["h"] for c in m5[-20:-5])
    if side == "SELL" and btc_hi_new > btc_hi_old:
        if coin_hi_new < coin_hi_old:
            score += 1
            reasons.append("SMT")
    hour = datetime.now(timezone.utc).hour
    if hour in range(7, 11) or hour in range(13, 17):
        score += 1
        reasons.append("Killzone")
    if score < 8:
        STATS["score"] += 1
        return None
    if side == "BUY":
        sl = min(extreme * 0.999, price * 0.9965)
        risk = price - sl
        targets = sorted(c["h"] for c in h1[-60:]
            if c["h"] > price)
        if not targets or targets[-1] - price < risk * 2:
            STATS["rr"] += 1
            return None
        tp2 = targets[-1]
        tp1 = price + risk * 2
    else:
        sl = max(extreme * 1.001, price * 1.0035)
        risk = sl - price
        targets = sorted(c["l"] for c in h1[-60:]
            if c["l"] < price)
        if not targets or price - targets[0] < risk * 2:
            STATS["rr"] += 1
            return None
        tp2 = targets[0]
        tp1 = price - risk * 2
    STATS["ok"] += 1
    now = datetime.now(timezone.utc)
    state["open"].append({
        "sym": sym, "side": side, "entry": price,
        "sl": round(sl, 6), "tp1": round(tp1, 6),
        "tp2": round(tp2, 6), "score": score,
        "opened_at": now.isoformat()})
    icon = "🟢" if side == "BUY" else "🔴"
    strong = " ⭐ STRONG" if score >= 9 else ""
    txt = icon + " " + sym + " " + side + strong
    txt += "\nScore: " + str(score) + "/10"
    txt += "\nEntry: " + str(price) + " (Market)"
    txt += "\nSL: " + str(round(sl, 6))
    txt += "\nTP1: " + str(round(tp1, 6)) + " (1:2)"
    txt += "\nTP2: " + str(round(tp2, 6)) + " (Liquidity)\n"
    txt += "\n".join("✔ " + r for r in reasons)
    return txt

state = load_state()
check_open(state)
btc_side = structure(candles("BTCUSDT", "4h"))
btc_m15 = candles("BTCUSDT", "15m")
btc_drop = (btc_m15[-1]["c"] - btc_m15[-2]["c"])
btc_drop = btc_drop / btc_m15[-2]["c"] * 100
signals = []
for coin in COINS:
    if len(state["open"]) >= MAX_OPEN:
        break
    sym = coin + "USDT"
    try:
        if btc_drop < -1.5:
            print("BTC crash filter on")
            break
        result = analyze(sym, btc_side, btc_m15, state)
        if result:
            signals.append(result)
    except Exception as e:
        STATS["error"] += 1
        ERRORS.append(coin)
        print(sym, e)
save_state(state)
by_score = {}
for s in state["closed"]:
    sc = s.get("score", 0)
    by_score.setdefault(sc, [0, 0])
    if "TP1" in s.get("result", ""):
        by_score[sc][0] += 1
    else:
        by_score[sc][1] += 1
score_lines = []
for sc, wl in sorted(by_score.items()):
    w, l = wl
    line = "Score " + str(sc) + ": TP " + str(w)
    line += " / SL " + str(l)
    line += " = " + format(w * 2 - l, "+d") + "R"
    score_lines.append(line)
score_report = "\n".join(score_lines)
wins = sum(1 for s in state["closed"]
    if "TP1" in s.get("result", ""))
losses = sum(1 for s in state["closed"]
    if "SL" in s.get("result", ""))
report = "\n\nFail una than:"
report += "\n1H bias wenas: " + str(STATS["bias1h"])
report += "\nBTC ekata wenas: " + str(STATS["btc"])
report += "\nSweep na: " + str(STATS["sweep"])
report += "\nMSS/FVG na: " + str(STATS["mss"])
report += "\nFVG eken dura wadi: " + str(STATS["far"])
report += "\nScore madi: " + str(STATS["score"])
report += "\nRR madi: " + str(STATS["rr"])
report += "\nDuplicate: " + str(STATS["dup"])
report += "\nError: " + str(STATS["error"])
report += " " + ",".join(ERRORS)
report += "\n\nOpen: " + str(len(state["open"]))
report += " | TP1: " + str(wins)
report += " | SL: " + str(losses)
report += "\n" + score_report
if signals:
    msg = "SMC + ICT SIGNALS\nBTC Bias: " + str(btc_side)
    msg += "\n\n" + "\n\n".join(signals) + report
    send(msg)
else:
    msg = "Scan kala machan.\nBTC Bias: " + str(btc_side)
    msg += "\nCoins " + str(len(COINS))
    msg += "k baluwa, Score 8+ setup ekak na." + report
    send(msg)
print("Done", STATS, ERRORS)
