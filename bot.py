import os, json, re, urllib.request, urllib.parse
from datetime import datetime, timezone

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
STATE_FILE = "state.json"

COINS = ["DOGE","LINK","ADA","XLM","AVAX","NEAR","SUI","APT","ARB","OP",
         "INJ","TIA","SEI","FET","RENDER","AAVE","UNI","LTC","DOT","ATOM",
         "ALGO","TRX","BCH","FIL","ETC","ICP","HBAR","VET","THETA","SAND",
         "MANA","AXS","GALA","IMX","LDO","CRV","SNX","COMP","SUSHI","1INCH",
         "ZIL","ENJ","CHZ","BAT","ZRX","PEPE","SHIB","WIF","BONK","FLOKI",
         "JUP","PYTH","ENA","ONDO","PENDLE","ETHFI","STRK","TAO","HYPE","W"]

BAD = ["hack","exploit","ban","lawsuit","sec","crash","stolen","fraud","delist"]
STATS = {"bias1h":0,"btc":0,"news":0,"sweep":0,"mss":0,"far":0,"score":0,"rr":0,"dup":0,"ok":0,"error":0}
ERRORS = []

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
        body = abs(cs[i]["c"]-cs[i]["o"])
        avg = sum(abs(c["c"]-c["o"]) for c in cs[i-20:i])/20
        if avg == 0 or body < avg*1.2:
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
            cs = candles(s["sym"], "5m", 30)
            hi = max(c["h"] for c in cs[-6:])
            lo = min(c["l"] for c in cs[-6:])
            hit = None
            if s["side"] == "SELL":
                if hi >= s["sl"]: hit = "SL ❌ -1R"
                elif lo <= s["tp1"]: hit = "TP1 ✅ +2R"
            else:
                if lo <= s["sl"]: hit = "SL ❌ -1R"
                elif hi >= s["tp1"]: hit = "TP1 ✅ +2R"
            if hit:
                send(f"{hit}\n{s['sym']} {s['side']}\nEntry: {s['entry']}\nSL: {s['sl']}\nTP1: {s['tp1']}\nScore: {s['score']}/10")
                s["result"] = hit
                s["closed_at"] = datetime.now(timezone.utc).isoformat()
                state["closed"].append(s)
            else:
                still_open.append(s)
        except Exception as e:
            print("check", s["sym"], e)
            still_open.append(s)
    state["open"] = still_open

def analyze(sym, btc_side, btc_m15, state):
    if any(s["sym"] == sym for s in state["open"]):
        STATS["dup"] += 1; return None
    for s in state["closed"]:
        if s["sym"] == sym and s.get("closed_at"):
            closed = datetime.fromisoformat(s["closed_at"])
            if (datetime.now(timezone.utc) - closed).total_seconds() < 4*3600:
                STATS["dup"] += 1; return None

    h4 = candles(sym, "4h"); h1 = candles(sym, "1h")
    m15 = candles(sym, "15m"); m5 = candles(sym, "5m")

    side = structure(h4)
    if structure(h1) != side:
        STATS["bias1h"] += 1; return None
    if side != btc_side:
        STATS["btc"] += 1; return None
    if bad_news(sym.replace("USDT","")):
        STATS["news"] += 1; return None

    price = m15[-1]["c"]; score = 5; reasons = ["4H+1H Bias", "BTC Filter"]

    hi = max(c["h"] for c in h4[-40:]); lo = min(c["l"] for c in h4[-40:])
    mid = (hi+lo)/2
    if (side == "BUY" and price < mid) or (side == "SELL" and price > mid):
        score += 1; reasons.append("Discount" if side=="BUY" else "Premium")

    i15, extreme = sweep(m15, side)
    i5, extreme5 = sweep(m5, side)
    if i15 is None and i5 is None:
        STATS["sweep"] += 1; return None
    if i15 is not None and i5 is not None:
        score += 1; reasons.append("5M+15M Sweep")
    else:
        reasons.append("15M Sweep" if i15 is not None else "5M Sweep")
    if extreme is None: extreme = extreme5

    idx, fvg, disp, vol = mss_fvg(m15, side, i15 if i15 is not None else len(m15)-16)
    tf_used = "15M"
    if idx is None:
        idx, fvg, disp, vol = mss_fvg(m5, side, i5 if i5 is not None else len(m5)-30)
        tf_used = "5M"
    if idx is None:
        STATS["mss"] += 1; return None
    reasons.append(tf_used + " MSS + Displacement + FVG")
    if disp >= 2: score += 1; reasons.append("Strong Displacement")

    zone_lo, zone_hi = min(fvg), max(fvg)
    gap = zone_hi - zone_lo
    if price < zone_lo - gap*3 or price > zone_hi + gap*3:
        STATS["far"] += 1; return None

    avg_vol = sum(c["v"] for c in m15[-20:])/20
    if avg_vol and vol > avg_vol*1.5:
        score += 1; reasons.append("Volume")

    if side == "BUY" and min(c["l"] for c in btc_m15[-5:]) < min(c["l"] for c in btc_m15[-20:-5]) \
       and min(c["l"] for c in m5[-5:]) > min(c["l"] for c in m5[-20:-5]):
        score += 1; reasons.append("SMT")
    if side == "SELL" and max(c["h"] for c in btc_m15[-5:]) > max(c["h"] for c in btc_m15[-20:-5]) \
       and max(c["h"] for c in m5[-5:]) < max(c["h"] for c in m5[-20:-5]):
        score += 1; reasons.append("SMT")

    hour = datetime.now(timezone.utc).hour
    if hour in range(7,11) or hour in range(13,17):
        score += 1; reasons.append("Killzone")

    if score < 8:
        STATS["score"] += 1; return None

    if side == "BUY":
        sl = min(extreme * 0.999, price * 0.9965)
        risk = price - sl
        targets = sorted(c["h"] for c in h1[-60:] if c["h"] > price)
        if not targets or targets[-1] - price < risk*2:
            STATS["rr"] += 1; return None
        tp2 = targets[-1]; tp1 = price + risk*2
    else:
        sl = max(extreme * 1.001, price * 1.0035)
        risk = sl - price
        targets = sorted(c["l"] for c in h1[-60:] if c["l"] < price)
        if not targets or price - targets[0] < risk*2:
            STATS["rr"] += 1; return None
        tp2 = targets[0]; tp1 = price - risk*2

    STATS["ok"] += 1
    state["open"].append({
        "sym": sym, "side": side, "entry": price,
        "sl": round(sl, 6), "tp1": round(tp1, 6), "tp2": round(tp2, 6),
        "score": score, "opened_at": datetime.now(timezone.utc).isoformat()
    })
    icon = "🟢" if side == "BUY" else "🔴"
    strong = " ⭐ STRONG" if score >= 9 else ""
    txt = f"{icon} {sym} {side}{strong}\nScore: {score}/10\nEntry: {price}\nSL: {round(sl,6)}\nTP1: {round(tp1,6)} (1:2)\nTP2: {round(tp2,6)} (Liquidity)\n"
    return txt + "\n".join("✔ "+r for r in reasons)

state = load_state()
check_open(state)

btc_side = structure(candles("BTCUSDT", "4h"))
btc_m15 = candles("BTCUSDT", "15m")
btc_drop = (btc_m15[-1]["c"] - btc_m15[-2]["c"]) / btc_m15[-2]["c"] * 100

signals = []
for coin in COINS:
    sym = coin + "USDT"
    try:
        if btc_drop < -1.5:
            print("BTC crash filter on"); break
        result = analyze(sym, btc_side, btc_m15, state)
        if result: signals.append(result)
    except Exception as e:
        STATS["error"] += 1; ERRORS.append(coin); print(sym, e)

save_state(state)

by_score = {}
for s in state["closed"]:
    sc = s.get("score", 0)
    by_score.setdefault(sc, [0, 0])
    if "TP1" in s.get("result", ""): by_score[sc][0] += 1
    else: by_score[sc][1] += 1
score_report = "\n".join(
    f"Score {sc}: TP {w} / SL {l} = {w*2-l:+d}R"
    for sc, (w, l) in sorted(by_score.items()))

wins = sum(1 for s in state["closed"] if "TP1" in s.get("result",""))
losses = sum(1 for s in state["closed"] if "SL" in s.get("result",""))
report = (f"\n\nFail una than:\n"
          f"1H bias wenas: {STATS['bias1h']}\n"
          f"BTC ekata wenas: {STATS['btc']}\n"
          f"Sweep na: {STATS['sweep']}\n"
          f"MSS/FVG na: {STATS['mss']}\n"
          f"FVG eken dura wadi: {STATS['far']}\n"
          f"Score madi: {STATS['score']}\n"
          f"RR madi: {STATS['rr']}\n"
          f"Duplicate: {STATS['dup']}\n"
          f"Error: {STATS['error']} {','.join(ERRORS)}\n"
          f"\nOpen: {len(state['open'])} | TP1: {wins} | SL: {losses}\n{score_report}")

if signals:
    send("SMC + ICT SIGNALS\nBTC Bias: "+str(btc_side)+"\n\n"+"\n\n".join(signals)+report)
else:
    send(f"Scan kala machan.\nBTC Bias: {btc_side}\nCoins {len(COINS)}k baluwa, Score 8+ setup ekak na."+report)
print("Done", STATS, ERRORS)
