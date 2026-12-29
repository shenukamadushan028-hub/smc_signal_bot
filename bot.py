import os
import urllib.request
import urllib.parse

token = os.environ["TELEGRAM_TOKEN"]
chat_id = os.environ["CHAT_ID"]

text = "SMC Signal Bot eka wada karanawa machan!"
data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
url = f"https://api.telegram.org/bot{token}/sendMessage"

with urllib.request.urlopen(url, data=data) as r:
    print(r.read().decode())
