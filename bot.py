import os, json, re, urllib.request, urllib.parse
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
    return [{"t":r[0]//1000,"o":float(r[1]),"h":float(r[2]),"l":float(r[3]),"c":float(r[4]),"v":float(r[5])} for r in rows[:-1]]

def price_now(sym):
    return float(get_json(f"https://data-api.binance.vision/api/v3/ticker/price?symbol={sym}")["price"])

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
            opened = int(datetime.fromisoformat(s["opened_at"]).timestamp())
            hit = None
            for c in candles(s["sym"], "1m", 1000):
                if c["t"] < opened:
                    continue
                hit_sl = c["h"] >= s["sl"] if s["side"] == "SELL" else c["l"] <= s["sl"]
                hit_tp = c["l"] <= s["tp1"] if s["side"] == "SELL" else c["h"] >= s["tp1"]
                if hit_sl:
                    hit = "SL ❌ -1R"; break
                if hit_tp:
                    hit = "TP1 ✅ +2R"; break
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
    if len(state["open"]) >= MAX_OPEN:
        STATS["dup"] += 1; return None
    if any(s["sym"] == sym for s in state["open"]):
        STATS["dup"] += 1; return None
    for s in state["closed"]:
        if s["sym"] == sym and s.get("closed_at"):
            closed = datetime.fromisoformat(s["closed_at"])
            if (datetime.now(timezone.utc) - closed).total_seconds() < 4*3600:
                STATS["dup"] += 1; return None

    h4 = candles(sym, "4h"); h1 = candles(sym, "1h")
    m15 = candles(sym, "15m"); m5 = candles(sym, "
