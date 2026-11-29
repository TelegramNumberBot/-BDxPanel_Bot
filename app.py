"""Galaxy BOT - Telegram Mini App backend (FastAPI), flat layout: every file sits in the repo root.
Start:  uvicorn app:app --host 0.0.0.0 --port $PORT   (single worker: it owns background threads)
All secrets come from environment variables (see env.example)."""
import os, re, json, time, hmac, hashlib, sqlite3, threading, random, logging
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qsl
import requests
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel
from data import COUNTRIES, KEYWORDS, APPS

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
PROVIDER_BASE = os.environ["PROVIDER_API_BASE"].rstrip("/")
PROVIDER_KEYS = [k.strip() for k in os.environ.get("PROVIDER_API_KEYS", "").split(",") if k.strip()]
WEBAPP_URL = os.environ["WEBAPP_URL"].rstrip("/")
DB_PATH = os.environ.get("DB_PATH", "bot_database.db")
LEGACY_JSON = os.environ.get("LEGACY_BOT_DATA", "bot_data.json")
HERE = Path(__file__).parent
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")
BOT_USERNAME = ""

# ---------------------------------------------------------------- database
_lock = threading.Lock()
def q(sql, a=(), one=False, w=False):
    with _lock, closing(sqlite3.connect(DB_PATH, timeout=10)) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(sql, a)
        if w:
            c.commit(); return cur.rowcount
        return cur.fetchone() if one else cur.fetchall()

def init_db():
    for s in ("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, first_name TEXT DEFAULT 'User', balance REAL DEFAULT 0.0, total_invites INTEGER DEFAULT 0, total_otps INTEGER DEFAULT 0)",
              "CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)",
              "CREATE TABLE IF NOT EXISTS sessions (number TEXT PRIMARY KEY, user_id INTEGER, ts INTEGER)",
              "CREATE TABLE IF NOT EXISTS seen (sig TEXT PRIMARY KEY, ts INTEGER)",
              "CREATE TABLE IF NOT EXISTS numbers (ts INTEGER, day TEXT, user_id INTEGER)",
              "CREATE TABLE IF NOT EXISTS otps (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, service TEXT, number TEXT, code TEXT, reward REAL, ts INTEGER, day TEXT)",
              "CREATE TABLE IF NOT EXISTS withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, method TEXT, amount REAL, account TEXT, status TEXT DEFAULT 'pending', ts INTEGER)"):
        q(s, w=True)
    for col in ("first_name TEXT DEFAULT 'User'", "total_otps INTEGER DEFAULT 0"):  # old DBs
        try: q(f"ALTER TABLE users ADD COLUMN {col}", w=True)
        except sqlite3.OperationalError: pass

# ---------------------------------------------------------------- settings (same knobs as the bot's DXA/Voltx/ForceJoin/OTP-group panels)
S = {"min_withdraw": 10.0, "refer_reward": 0.2, "cooldown": 5, "num_req": 1, "w_methods": ["bKash", "Nagad"],
     "otp_default_rate": 0.5, "otp_service_rates": {}, "w_group": "", "main_channel_link": "", "otp_link": "",
     "otp_groups": [], "fj_on": False, "fj_channels": [], "voltx_keys": [], "voltx_auto": True}
NUM = {"min_withdraw": float, "refer_reward": float, "cooldown": int, "num_req": int, "otp_default_rate": float}
URLS = ("otp_link", "main_channel_link")

def load_settings():
    row = q("SELECT v FROM kv WHERE k='settings'", one=True)
    if row: S.update(json.loads(row[0]))
    elif os.path.exists(LEGACY_JSON):  # one-time import of the old bot_data.json
        try:
            d = json.load(open(LEGACY_JSON)); S.update(d.get("bot_settings", {}))
            S.update(fj_on=d.get("force_join_status", False), fj_channels=d.get("force_join_channels", []),
                     otp_groups=d.get("otp_forward_groups", []), otp_link=d.get("otp_button_link", ""),
                     voltx_keys=d.get("voltx_keys", []), voltx_auto=d.get("voltx_auto_mode", True))
            S.pop("support_link", None); S.pop("withdraw_on", None); S.pop("auto_br_on", None); S.pop("auto_br_interval", None)
        except Exception as e: log.warning("legacy import failed: %s", e)
    if not S["voltx_keys"]: S["voltx_keys"] = list(PROVIDER_KEYS)
def save_settings(): q("INSERT OR REPLACE INTO kv VALUES('settings',?)", (json.dumps(S),), w=True)

# ---------------------------------------------------------------- telegram helpers
def tg(method, **p):
    try: return requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", json=p, timeout=15).json()
    except Exception as e:
        log.warning("tg %s failed: %s", method, e); return {}
def send(chat, text, markup=None):
    p = {"chat_id": chat, "text": text, "parse_mode": "HTML"}
    if markup: p["reply_markup"] = markup
    return tg("sendMessage", **p)
def esc(s): return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def chat_details(ident):
    ident = str(ident).strip()
    if ident.startswith("https://t.me/"): ident = "@" + ident.split("/")[-1]
    elif not ident.startswith(("@", "-100")) and not ident.lstrip("-").isdigit(): ident = "@" + ident
    r = tg("getChat", chat_id=ident)
    if not r.get("ok"): return None
    c = r["result"]; link = c.get("invite_link", "")
    if not link:
        e = tg("exportChatInviteLink", chat_id=c["id"]); link = e.get("result", "") if e.get("ok") else ""
    return {"id": c["id"], "username": ("@" + c["username"]) if c.get("username") else "", "title": c.get("title", "Private Channel"), "invite_link": link}

_jc = {}
def joined(uid):
    if not S["fj_on"] or not S["fj_channels"] or uid == ADMIN_ID: return True
    if time.time() - _jc.get(uid, 0) < 60: return True
    for ch in S["fj_channels"]:
        r = tg("getChatMember", chat_id=ch["id"], user_id=uid)
        if not r.get("ok") or r["result"]["status"] in ("left", "kicked"): return False
    _jc[uid] = time.time(); return True

# ---------------------------------------------------------------- users
def get_user(uid):
    r = q("SELECT user_id,first_name,balance,total_invites,COALESCE(total_otps,0) total_otps FROM users WHERE user_id=?", (uid,), one=True)
    return dict(r) if r else None
def add_user(uid, name):
    q("INSERT OR IGNORE INTO users (user_id,first_name,balance,total_invites) VALUES (?,?,0.0,0)", (uid, name), w=True)
    q("UPDATE users SET first_name=? WHERE user_id=? AND first_name<>?", (name, uid, name), w=True)
def credit(uid, amt, inv=0, otp=0):
    q("UPDATE users SET balance=round(balance+?,2), total_invites=total_invites+?, total_otps=COALESCE(total_otps,0)+? WHERE user_id=?", (amt, inv, otp, uid), w=True)
def debit(uid, amt):  # atomic: never goes negative
    return q("UPDATE users SET balance=round(balance-?,2) WHERE user_id=? AND balance>=?", (amt, uid, amt), w=True) == 1
def today(): return time.strftime("%Y-%m-%d")

# ---------------------------------------------------------------- provider (2oo9) + live data
dyn, traffic, cool = {}, [], {}
def key(): return random.choice(S["voltx_keys"]) if S["voltx_keys"] else ""
def pget(path, **kw):
    try:
        d = requests.get(f"{PROVIDER_BASE}/{path}", headers={"mauthapi": key()}, timeout=12).json()
        return d
    except Exception: return None
def live_access():
    d = pget("liveaccess")
    return d["data"].get("services", []) if d and d.get("meta", {}).get("code") == 200 else []
def provider_num(rid):
    try:
        d = requests.post(f"{PROVIDER_BASE}/getnum", headers={"mauthapi": key()}, json={"rid": str(rid)}, timeout=12).json()
        return d.get("data", {}) if d.get("meta", {}).get("code") == 200 else None
    except Exception: return None

def cinfo(r):
    r = str(r or "").replace("X", "")
    for c, n in sorted(COUNTRIES.items(), key=lambda x: -len(x[0])):
        if r.startswith(c): return c, n
    return r[:3], f"🏳️ Other (+{r[:3]})"
def detect(msg, sid=""):
    m, s = str(msg).lower(), str(sid).lower()
    for svc, kws in KEYWORDS.items():
        if any(k in m for k in kws): return svc
    for svc in APPS:
        if svc.lower() in s: return svc
    return "Other"
def otp_code(msg):
    m = re.search(r"\b(\d{3}[\s-]?\d{3,4}|\d{4,8})\b", str(msg)); return m.group(1) if m else "COPY"
def rate(svc): return float(S["otp_service_rates"].get(svc, S["otp_default_rate"]))

def console_listener():
    global traffic
    while True:
        try:
            d = pget("console")
            if d and d.get("meta", {}).get("code") == 200:
                now, new, seen = int(time.time()), [], set()
                for h in d["data"].get("hits", []):
                    sig = f"{h.get('time', 0)}_{h.get('range', '')}"
                    if sig in seen: continue
                    seen.add(sig); h["t"] = now; new.append(h)
                    rng = str(h.get("range", "")).replace("X", "")
                    if rng:
                        svc = detect(h.get("message") or "", h.get("sid") or "Unknown")
                        e = dyn.setdefault(svc, {"ranges": {}}); r = e["ranges"].setdefault(rng, {"last": now, "hits": 0})
                        r["last"] = now; r["hits"] += 1
                for h in traffic:
                    sig = f"{h.get('time', 0)}_{h.get('range', '')}"
                    if h.get("t", 0) >= now - 900 and sig not in seen: seen.add(sig); new.append(h)
                traffic = sorted(new, key=lambda x: x.get("t", 0), reverse=True)
                for svc in list(dyn):
                    dyn[svc]["ranges"] = {r: v for r, v in dyn[svc]["ranges"].items() if now - v["last"] <= 300}
                    if not dyn[svc]["ranges"]: del dyn[svc]
        except Exception as e: log.warning("console: %s", e)
        time.sleep(10)

def extract(d):
    if isinstance(d, list): return d
    if isinstance(d, dict):
        x = d.get("data", d)
        if isinstance(x, list): return x
        if isinstance(x, dict): return x.get("otps") or x.get("hits") or []
        return d.get("otps") or d.get("hits") or []
    return []

def sms_listener():
    sent_groups = set()
    while True:
        try:
            d = pget("success-otp")
            for o in reversed(extract(d)):
                msg = str(o.get("message", o.get("sms", o.get("code", ""))))
                num = str(o.get("number", o.get("phone", ""))); sid = str(o.get("sid", o.get("service", "Unknown")))
                if not msg or not num: continue
                sig = f"{num}_{msg}"; svc = detect(msg, sid); code = otp_code(msg)
                if sig not in sent_groups:
                    sent_groups.add(sig); forward_to_groups(svc, num, code)
                if q("SELECT 1 FROM seen WHERE sig=?", (sig,), one=True): continue
                q("INSERT INTO seen VALUES(?,?)", (sig, int(time.time())), w=True)
                tail = num[-8:]; owner = None
                for s in q("SELECT number,user_id FROM sessions"):
                    if s["number"].endswith(tail):
                        owner = s["user_id"]; q("DELETE FROM sessions WHERE number=?", (s["number"],), w=True); break
                if owner:
                    rw = rate(svc); credit(owner, rw, 0, 1)
                    q("INSERT INTO otps (user_id,service,number,code,reward,ts,day) VALUES (?,?,?,?,?,?,?)", (owner, svc, num, code, rw, int(time.time()), today()), w=True)
                    bal = get_user(owner)["balance"]
                    send(owner, f"{APPS.get(svc, '📶')} <b>{esc(svc.upper())}</b> <code>+{esc(num.lstrip('+'))}</code>\n➕ <b>ADDED</b> ➜ {rw:.2f} TK\n💳 <b>BALANCE</b> ➜ {bal:.2f} TK",
                         {"inline_keyboard": [[{"text": code, "copy_text": {"text": code}}]]})
                time.sleep(1)
            q("DELETE FROM seen WHERE ts<?", (int(time.time()) - 86400 * 3,), w=True)
            q("DELETE FROM sessions WHERE ts<?", (int(time.time()) - 86400,), w=True)
            if len(sent_groups) > 2000: sent_groups.clear()
        except Exception as e: log.warning("sms: %s", e)
        time.sleep(10)

def forward_to_groups(svc, num, code):
    if not S["otp_groups"]: return
    masked = f"{num[:3]}DXA{num[-3:]}" if len(num) > 6 else num
    flag = cinfo(num)[1].split(" ", 1)[0]
    row = []
    if S["main_channel_link"]: row.append({"text": "CHANNEL", "url": S["main_channel_link"]})
    row.append({"text": code, "copy_text": {"text": code}})
    kb = {"inline_keyboard": [row, [{"text": "GET NUMBER", "url": f"https://t.me/{BOT_USERNAME}?start=alloc_{num[:5]}_{svc.lower()}"}]]}
    for g in S["otp_groups"]:
        send(g, f"{APPS.get(svc, '📶')} <b>{esc(svc.upper())}</b> ➜ {flag} <code>{esc(masked)}</code>", kb); time.sleep(1)

# ---------------------------------------------------------------- bot loop (only /start; everything else lives in the Mini App)
def bot_loop():
    off = None
    while True:
        try:
            r = requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates", params={"timeout": 30, "offset": off}, timeout=40).json()
            for u in r.get("result", []):
                off = u["update_id"] + 1
                m = u.get("message")
                if m and m.get("chat", {}).get("type") == "private" and str(m.get("text", "")).startswith("/start"):
                    threading.Thread(target=on_start, args=(m,), daemon=True).start()
        except Exception: time.sleep(3)

def on_start(m):
    uid, name = m["from"]["id"], m["from"].get("first_name", "User")
    parts = m["text"].split(); param = parts[1] if len(parts) > 1 else ""
    is_new = get_user(uid) is None; add_user(uid, name); url = WEBAPP_URL
    if param.startswith("alloc_"):
        _, rng, svc = (param.split("_", 2) + ["", ""])[:3]
        if rng.isdigit(): url += f"/?alloc={rng}_{svc}"
    elif param.isdigit():
        inv = int(param)
        if is_new and inv != uid and get_user(inv):
            credit(inv, S["refer_reward"], 1)
            send(inv, f"🎉 <b>New Referral!</b>\nSomeone joined using your link. You received {S['refer_reward']} BDT.")
    send(uid, f"🔥 <b>Galaxy BOT</b>\n\nWelcome {esc(name)}, open the app to continue.", {"inline_keyboard": [[{"text": "Open Galaxy BOT", "web_app": {"url": url}}]]})

# ---------------------------------------------------------------- auth (Telegram initData, verified server-side)
def verify(init):
    d = dict(parse_qsl(init, keep_blank_values=True)); h = d.pop("hash", "")
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sec = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(sec, chk.encode(), hashlib.sha256).hexdigest(), h): raise ValueError("bad hash")
    if time.time() - int(d.get("auth_date", 0)) > 86400: raise ValueError("expired")
    return json.loads(d["user"])
def auth(authorization: str = Header("")):
    if not authorization.startswith("tma "): raise HTTPException(401, "AUTH")
    try: u = verify(authorization[4:])
    except Exception: raise HTTPException(401, "AUTH")
    add_user(u["id"], u.get("first_name", "User")); return u
def member(u=Depends(auth)):
    if not joined(u["id"]): raise HTTPException(403, "JOIN_REQUIRED")
    return u
def admin(u=Depends(auth)):
    if u["id"] != ADMIN_ID: raise HTTPException(403, "FORBIDDEN")
    return u

# ---------------------------------------------------------------- API: user screens
app = FastAPI(title="Galaxy BOT Mini App")

@app.on_event("startup")
def startup():
    global BOT_USERNAME
    init_db(); load_settings(); save_settings()
    BOT_USERNAME = tg("getMe").get("result", {}).get("username", "")
    tg("setMyCommands", commands=[{"command": "start", "description": "Open the app"}])
    tg("setChatMenuButton", menu_button={"type": "web_app", "text": "Open", "web_app": {"url": WEBAPP_URL}})
    for f in (console_listener, sms_listener, bot_loop): threading.Thread(target=f, daemon=True).start()

@app.get("/api/me")
def me(u=Depends(auth)):
    ok = joined(u["id"]); d = get_user(u["id"])
    return {"id": u["id"], "name": d["first_name"], "balance": d["balance"], "invites": d["total_invites"], "otps": d["total_otps"],
            "is_admin": u["id"] == ADMIN_ID, "joined": ok, "bot": BOT_USERNAME,
            "channels": [] if ok else [{"title": c.get("title", "Channel"), "url": c.get("invite_link") or (f"https://t.me/{c['username'].lstrip('@')}" if c.get("username") else "")} for c in S["fj_channels"]],
            "min_withdraw": S["min_withdraw"], "w_methods": S["w_methods"], "refer_reward": S["refer_reward"]}

@app.get("/api/services")
def services(u=Depends(member)):
    rows = sorted(((s, sum(r["hits"] for r in d["ranges"].values())) for s, d in dyn.items()), key=lambda x: -x[1])[:15]
    if not S["voltx_auto"] and not rows:
        rows = [(s.get("sid"), 0) for s in live_access()[:15] if s.get("sid")]
    return [{"sid": s, "emoji": APPS.get(s, "📶")} for s, _ in rows]

def ranges_for(sid, code):
    full, found = sid, []
    if S["voltx_auto"]:
        for s, d in dyn.items():
            if s.lower().startswith(sid.lower()):
                full = s; found = sorted(((r, v["hits"]) for r, v in d["ranges"].items() if code.startswith(r) or r.startswith(code)), key=lambda x: -x[1]); break
        return full, [r for r, _ in found[:3]]
    for s in live_access():
        if (s.get("sid") or "").lower().startswith(sid.lower()):
            full = s["sid"]
            for r in s.get("ranges", []):
                c = str(r).replace("X", "")
                if (code.startswith(c) or c.startswith(code)) and c not in found: found.append(c)
            break
    return full, found[:3]

@app.get("/api/countries")
def countries(sid: str, u=Depends(member)):
    d = next((v for s, v in dyn.items() if s.lower().startswith(sid.lower())), None)
    if not d: raise HTTPException(404, "No active countries for this service. (Out of Stock)")
    cm = {}
    for r, v in d["ranges"].items():
        if not r.isdigit(): continue
        c, n = cinfo(r); cm.setdefault(c, {"name": n, "hits": 0})["hits"] += v["hits"]
    svc = next(s for s in dyn if s.lower().startswith(sid.lower()))
    return [{"code": c, "name": v["name"], "reward": rate(svc)} for c, v in sorted(cm.items(), key=lambda x: -x[1]["hits"])[:15]]

class NumReq(BaseModel):
    sid: str
    code: str

@app.post("/api/number")
def number(b: NumReq, u=Depends(member)):
    if not re.fullmatch(r"\d{1,6}", b.code) or not 0 < len(b.sid) <= 30: raise HTTPException(400, "Invalid request")
    uid, now = u["id"], time.time()
    wait = S["cooldown"] - (now - cool.get(uid, 0))
    if wait > 0: raise HTTPException(429, f"Please wait {int(wait) + 1} seconds.")
    cool[uid] = now
    full, best = ranges_for(b.sid, b.code); best = best or [b.code]
    out = []
    for _ in range(max(1, S["num_req"])):
        d = provider_num(random.choice(best))
        if d and d.get("full_number"):
            n = str(d["full_number"]).lstrip("+")
            out.append({"number": "+" + n, "country": d.get("country"), "operator": d.get("operator")})
            q("INSERT OR REPLACE INTO sessions VALUES(?,?,?)", (n, uid, int(now)), w=True)
            q("INSERT INTO numbers VALUES(?,?,?)", (int(now), today(), uid), w=True)
    if not out: raise HTTPException(404, "Out of stock in these ranges. Please try again.")
    return {"service": full, "emoji": APPS.get(full, "📶"), "country": cinfo(b.code)[1], "numbers": out, "otp_link": S["otp_link"]}

@app.get("/api/inbox")
def inbox(u=Depends(member)):
    return [dict(r) for r in q("SELECT service,number,code,reward,ts FROM otps WHERE user_id=? ORDER BY id DESC LIMIT 10", (u["id"],))]

@app.get("/api/traffic")
def get_traffic(u=Depends(member)):
    c = {}
    for h in traffic:
        s = detect(h.get("message") or "", h.get("sid") or "Unknown"); c[s] = c.get(s, 0) + 1
    return [{"sid": s, "emoji": APPS.get(s, "📶"), "count": n} for s, n in sorted(c.items(), key=lambda x: -x[1])[:6]]

@app.get("/api/leaderboard")
def leaderboard(u=Depends(member)):
    return [dict(r) for r in q("SELECT u.user_id,u.first_name name,COUNT(*) otps FROM otps o JOIN users u ON u.user_id=o.user_id WHERE o.day=? GROUP BY o.user_id ORDER BY otps DESC LIMIT 5", (today(),))]

@app.get("/api/invite")
def invite(u=Depends(member)):
    return {"link": f"https://t.me/{BOT_USERNAME}?start={u['id']}", "reward": S["refer_reward"], "invites": get_user(u["id"])["total_invites"]}

class WdReq(BaseModel):
    method: str
    amount: float
    account: str

@app.post("/api/withdraw")
def withdraw(b: WdReq, u=Depends(member)):
    acc = b.account.strip()
    if b.method not in S["w_methods"] or not 4 <= len(acc) <= 40 or not re.fullmatch(r"[\w+\-. @]+", acc): raise HTTPException(400, "Invalid method or account number.")
    if b.amount < S["min_withdraw"]: raise HTTPException(400, f"Minimum withdraw is {S['min_withdraw']} BDT.")
    if not debit(u["id"], b.amount): raise HTTPException(400, "Insufficient balance!")
    q("INSERT INTO withdrawals (user_id,name,method,amount,account,ts) VALUES (?,?,?,?,?,?)", (u["id"], u.get("first_name", "User"), b.method, b.amount, acc, int(time.time())), w=True)
    if S["w_group"]:
        send(S["w_group"], f"🆕 <b>NEW WITHDRAW REQUEST</b>\n👤 <a href='tg://user?id={u['id']}'>{esc(u.get('first_name', 'User'))}</a>\n🆔 <code>{u['id']}</code>\n💵 <b>{b.amount:.2f} BDT</b>\n💳 {esc(b.method)}\n📞 <code>{esc(acc)}</code>\n\nReview it in the Owner Panel → Withdrawals.")
    return {"ok": True, "balance": get_user(u["id"])["balance"]}

# ---------------------------------------------------------------- API: owner panel (server-side ADMIN_ID check on every call)
@app.get("/api/admin/overview")
def a_overview(u=Depends(admin)):
    t = today()
    return {"users": q("SELECT COUNT(*) FROM users", one=True)[0], "numbers": q("SELECT COUNT(*) FROM numbers WHERE day=?", (t,), one=True)[0],
            "otps": q("SELECT COUNT(*) FROM otps WHERE day=?", (t,), one=True)[0], "db": "SQLITE ACTIVE",
            "pending": q("SELECT COUNT(*) FROM withdrawals WHERE status='pending'", one=True)[0]}

@app.get("/api/admin/state")
def a_state(u=Depends(admin)):
    s = dict(S); s["voltx_keys"] = [(k[:4] + "..." + k[-4:]) if len(k) > 8 else k for k in S["voltx_keys"]]; return s

@app.get("/api/admin/user/{uid}")
def a_user(uid: int, u=Depends(admin)):
    d = get_user(uid)
    if not d: raise HTTPException(404, "User not found in database!")
    return d

@app.get("/api/admin/withdrawals")
def a_wd(u=Depends(admin)):
    return [dict(r) for r in q("SELECT * FROM withdrawals ORDER BY (status='pending') DESC, id DESC LIMIT 30")]

class Act(BaseModel):
    op: str
    k: str = ""
    v: str = ""

def broadcast(text):
    ids = [r[0] for r in q("SELECT user_id FROM users")]; ok = 0
    for i in ids:
        if send(i, text).get("ok"): ok += 1
        time.sleep(0.05)
    send(ADMIN_ID, f"✅ <b>Broadcast Completed!</b>\nSuccessfully sent to {ok} users out of {len(ids)}.")

@app.post("/api/admin/act")
def a_act(b: Act, u=Depends(admin)):
    op, k, v = b.op, b.k, b.v.strip()
    def bad(m): raise HTTPException(400, m)
    if op == "set":
        if k in NUM:
            try: S[k] = NUM[k](v)
            except ValueError: bad("Invalid number")
        elif k in URLS:
            if v and not v.startswith("http"): bad("Invalid URL format. Must start with http/https.")
            S[k] = v
        elif k == "w_group":
            if v:
                c = chat_details(v)
                if not c: bad("Could not find that group. Add the bot as admin first.")
                S[k] = str(c["id"])
            else: S[k] = ""
        else: bad("Unknown setting")
    elif op == "toggle_fj": S["fj_on"] = not S["fj_on"]
    elif op == "toggle_voltx": S["voltx_auto"] = not S["voltx_auto"]
    elif op == "add_key":
        if len(v) < 6: bad("Invalid key")
        S["voltx_keys"].append(v)
    elif op == "del_key":
        i = int(k)
        if len(S["voltx_keys"]) <= 1: bad("Cannot delete the only key!")
        if 0 <= i < len(S["voltx_keys"]): S["voltx_keys"].pop(i)
    elif op == "add_fj":
        c = chat_details(v)
        if not c: bad("Failed to verify channel! Make sure bot is admin.")
        S["fj_channels"].append(c)
    elif op == "del_fj":
        i = int(k)
        if 0 <= i < len(S["fj_channels"]): S["fj_channels"].pop(i)
    elif op == "set_otpg":
        c = chat_details(v)
        if not c: bad("Could not find that group. Add the bot as admin first.")
        S["otp_groups"] = [str(c["id"])]
        if c["invite_link"]: S["otp_link"] = c["invite_link"]
    elif op == "clear_otpg": S["otp_groups"] = []
    elif op == "add_wm":
        if not v: bad("Enter a method name")
        S["w_methods"].append(v)
    elif op == "del_wm":
        i = int(k)
        if 0 <= i < len(S["w_methods"]): S["w_methods"].pop(i)
    elif op == "set_rate":
        try: n, r = v.rsplit("-", 1); S["otp_service_rates"][n.strip()] = float(r)
        except ValueError: bad("Invalid format. Use: ServiceName - Rate (e.g. Telegram - 5.0)")
    elif op == "del_rate": S["otp_service_rates"].pop(k, None)
    elif op == "balance":
        try: amt = float(v); uid = int(k)
        except ValueError: bad("Invalid amount or user")
        if not get_user(uid): bad("User not found in database!")
        credit(uid, amt)
        return get_user(uid)
    elif op == "resolve":
        w = q("SELECT * FROM withdrawals WHERE id=?", (int(k),), one=True)
        if not w or v not in ("approve", "reject"): bad("Invalid request")
        if q("UPDATE withdrawals SET status=? WHERE id=? AND status='pending'", ("approved" if v == "approve" else "rejected", w["id"]), w=True) != 1: bad("Already processed")
        if v == "approve": send(w["user_id"], f"🎉 <b>Withdrawal Approved!</b>\nYour request of {w['amount']:.2f} BDT has been sent to <code>{esc(w['account'])}</code>.")
        else:
            credit(w["user_id"], w["amount"])
            send(w["user_id"], f"⚠️ <b>Withdrawal Rejected!</b>\nYour request of {w['amount']:.2f} BDT to <code>{esc(w['account'])}</code> was rejected and refunded.")
        return {"ok": True}
    elif op == "broadcast":
        if not v: bad("Message is empty")
        threading.Thread(target=broadcast, args=(v,), daemon=True).start(); return {"ok": True}
    else: bad("Unknown action")
    save_settings(); return {"ok": True}

# Only these three files are public. Nothing else in the repo (code, .env, database) is ever served.
@app.get("/")
def page_index(): return FileResponse(HERE / "index.html")
@app.get("/style.css")
def page_css(): return FileResponse(HERE / "style.css", media_type="text/css")
@app.get("/app.js")
def page_js(): return FileResponse(HERE / "app.js", media_type="application/javascript")

