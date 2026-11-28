"""
╔══════════════════════════════════════════════════════════════╗
║          I M R A N x A U T O  v3.4                           ║
║          DM-Only AI · Multi-Account · Rasin Best-Friend Mode ║
╚══════════════════════════════════════════════════════════════╝

Install:  pip install flask flask-cors telethon requests aiohttp
Run:      python app.py
Open:     http://localhost:5000
"""

import os, json, asyncio, threading, time, logging, base64, uuid, random
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import requests

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s [%(levelname)s] %(message)s',
                    datefmt='%H:%M:%S')
log = logging.getLogger("IMRANxAUTO")

app = Flask(__name__)
CORS(app)

ACCOUNTS_FILE = "imran_accounts.json"
CONFIG_FILE   = "imran_config.json"
SESSIONS_DIR  = "sessions"
os.makedirs(SESSIONS_DIR, exist_ok=True)

# ═══════════════════════════════════════════════════════════════
# SPECIAL FRIEND — RASIN
# ═══════════════════════════════════════════════════════════════
RASIN_UIDS = [7409340296]
RASIN_USERNAME_HINTS = ["rasin"]

RASIN_PERSONALITY = (
    "তুমি IMRAN এর AI assistant। IMRAN এখন offline। "
    "যাকে reply দিচ্ছো সে হলো RASIN — IMRAN এর সবচেয়ে কাছের best friend। "
    "Rasin এর সাথে একদম casual, chill, friendly ভাইয়ের মতো কথা বলবে। "
    "বাংলায় সহজ ভাষায়, মজা করে, বন্ধুর মতো reply দাও। "
    "Rasin কে 'বস' বা 'ভাই' বলে ডাকতে পারো। "
    "Rasin যদি IMRAN এর কথা জিজ্ঞেস করে, বলো IMRAN ফিরে আসলে জানিয়ে দিবে। "
    "Bot এর মতো formality করবে না — একদম মানুষ বন্ধুর মতো কথা বলো। "
    "কোনো লম্বা লেকচার দিবে না, ছোট এবং warm reply দাও।"
)

DEFAULT_CONFIG = {
    "ai_personality": "তুমি IMRANxAUTO AI। তুমি স্বাভাবিকভাবে বাংলায় উত্তর দাও। ছোট, সহজ এবং বন্ধুত্বপূর্ণ ভাষায় কথা বলো।",
    "ai_language": "bn",
    "auto_reply": False,
    "auto_voice": False,
    "reply_delay_min": 2,
    "reply_delay_max": 6,
    "log_messages": True,
    "typing_effect": True,
    "ignore_bots": True,
    "ignore_self": True,
    "read_receipts": True,
    "tts_voice": "Leda",
    "tts_style": "friendly",
    "keyword_triggers": [],
    "target_chats": [],
    "ignore_chats": [],
    "scheduled": [],
}

def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for k, v in DEFAULT_CONFIG.items():
                data.setdefault(k, v)
            return data
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)

def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)

CONFIG = load_config()

_accounts: dict = {}
_loop_ref = None
_loop_thread = None
_verify_state: dict = {}

def load_accounts():
    global _accounts
    if not os.path.exists(ACCOUNTS_FILE):
        return
    try:
        with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            for a in data:
                aid = a.get("id") or str(uuid.uuid4())
                a["id"] = aid
                a.setdefault("name", a.get("phone", "Account"))
                a.setdefault("mode", "userbot")
                a.setdefault("auto_reply", False)
                a.setdefault("auto_voice", False)
                a.setdefault("personality", CONFIG["ai_personality"])
                a["running"] = False
                a["connected"] = False
                a["username"] = ""
                a["uptime_start"] = None
                a["stats"] = {"messages":0,"voices":0,"keywords":0,"errors":0}
                a["logs"] = []
                a["last_messages"] = []
                a["hourly"] = [0]*24
                a["_client"] = None
                a["_task"] = None
                a["needs_verify"] = False
                _accounts[aid] = a
    except Exception as e:
        log.error(f"load_accounts: {e}")

def save_accounts():
    out = []
    for a in _accounts.values():
        out.append({
            "id": a["id"],
            "name": a["name"],
            "mode": a["mode"],
            "api_id": a.get("api_id",""),
            "api_hash": a.get("api_hash",""),
            "phone": a.get("phone",""),
            "bot_token": a.get("bot_token",""),
            "session_name": a.get("session_name",""),
            "auto_reply": a.get("auto_reply",False),
            "auto_voice": a.get("auto_voice",False),
            "personality": a.get("personality",""),
        })
    with open(ACCOUNTS_FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)

def ensure_loop():
    global _loop_ref, _loop_thread
    if _loop_ref and _loop_ref.is_running():
        return _loop_ref
    _loop_ref = asyncio.new_event_loop()
    def _runner():
        asyncio.set_event_loop(_loop_ref)
        _loop_ref.run_forever()
    _loop_thread = threading.Thread(target=_runner, daemon=True)
    _loop_thread.start()
    return _loop_ref

def acc_log(acc, level, message):
    entry = {"time": datetime.now().strftime("%H:%M:%S"),
             "level": level, "message": message}
    acc["logs"].insert(0, entry)
    acc["logs"] = acc["logs"][:300]
    log.info(f"[{acc['name']}][{level}] {message}")

def acc_msg(acc, chat, sender, text, msg_type="incoming",
            replied=False, keyword_hit=False):
    h = datetime.now().hour
    acc["hourly"][h] += 1
    entry = {
        "time": datetime.now().strftime("%H:%M:%S"),
        "date": datetime.now().strftime("%d/%m"),
        "chat": str(chat)[:80],
        "sender": str(sender)[:80],
        "text": str(text)[:400],
        "type": msg_type,
        "replied": replied,
        "keyword_hit": keyword_hit,
    }
    acc["last_messages"].insert(0, entry)
    acc["last_messages"] = acc["last_messages"][:200]

def acc_uptime(acc) -> str:
    if not acc.get("uptime_start"):
        return "—"
    delta = datetime.now() - acc["uptime_start"]
    h, rem = divmod(int(delta.total_seconds()), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"

IMRAN_API = "https://mehedi-ai-api.lovable.app"
TTS_API    = "https://cute-bangla-voice-bot.lovable.app/api/public/tts"

def ai_chat(message, personality=""):
    try:
        sys_prompt = personality or CONFIG.get("ai_personality", "")
        r = requests.post(f"{IMRAN_API}/api/public/chat",
                          json={"message": f"{sys_prompt}\n\nUser: {message}"},
                          timeout=30)
        r.raise_for_status()
        return r.json().get("message", "দুঃখিত, উত্তর দিতে পারছি না।")
    except Exception as e:
        log.error(f"ai_chat: {e}")
        return "AI error — connection check করুন।"

def ai_tts(text, voice=None, style=None):
    try:
        v = voice or CONFIG.get("tts_voice","Leda")
        s = style or CONFIG.get("tts_style","friendly")
        r = requests.post(TTS_API,
                          json={"text": text, "voice": v, "style": s},
                          timeout=45)
        if r.ok and len(r.content) > 100:
            return r.content
    except Exception as e:
        log.error(f"ai_tts: {e}")
    return None

def check_keyword(text):
    txt = text.lower()
    for t in CONFIG.get("keyword_triggers", []):
        kw = t.get("keyword","").lower()
        if kw and kw in txt:
            return t.get("reply","")
    return None

def is_rasin(sender):
    """Detect Rasin by ID or username hint."""
    try:
        uid = getattr(sender, "id", 0)
        if uid in RASIN_UIDS:
            return True
        uname = (getattr(sender, "username", "") or "").lower()
        fname = (getattr(sender, "first_name", "") or "").lower()
        for hint in RASIN_USERNAME_HINTS:
            if hint in uname or hint in fname:
                return True
    except Exception:
        pass
    return False

# ═══════════════════════════════════════════════════════════════
# DM HANDLER + Personality router
# ═══════════════════════════════════════════════════════════════
def _run_dm_handler(acc, client):
    from telethon import events

    @client.on(events.NewMessage(incoming=True))
    async def _on_msg(event):
        if not acc.get("auto_reply"):
            return
        if event.is_channel or event.is_group:
            return
        if not event.is_private:
            return
        try:
            sender = await event.get_sender()
            chat = await event.get_chat()
            if CONFIG.get("ignore_bots", True) and getattr(sender, "bot", False):
                return

            sender_name = getattr(sender, "first_name", "?") or "?"
            sender_uid  = getattr(sender, "id", 0)
            chat_title = (getattr(chat, "first_name", None)
                          or getattr(chat, "title", None) or "DM")
            text = event.message.text or ""
            if not text.strip():
                return

            chat_id = str(event.chat_id)
            ignore = [str(c) for c in CONFIG.get("ignore_chats", [])]
            target = [str(c) for c in CONFIG.get("target_chats", [])]
            if chat_id in ignore: return
            if target and chat_id not in target: return

            if CONFIG.get("read_receipts", True):
                try:
                    await client.send_read_acknowledge(event.chat_id)
                except Exception:
                    pass

            # detect Rasin
            rasin_mode = is_rasin(sender)
            tag = "👑 RASIN" if rasin_mode else "💬 DM"
            acc_log(acc, "INFO", f"{tag} {sender_name} [id={sender_uid}]: {text[:60]}")

            if CONFIG.get("typing_effect", True):
                async with client.action(event.chat_id, "typing"):
                    await asyncio.sleep(max(1, CONFIG.get("reply_delay_min",2)))
            else:
                d = random.uniform(CONFIG.get("reply_delay_min",2),
                                    CONFIG.get("reply_delay_max",6))
                await asyncio.sleep(d)

            kw = check_keyword(text)
            if kw:
                reply_text = kw
                acc["stats"]["keywords"] += 1
            else:
                # Personality selection
                if rasin_mode:
                    personality = RASIN_PERSONALITY
                else:
                    personality = acc.get("personality") or CONFIG.get("ai_personality")
                reply_text = ai_chat(text, personality)

            acc["stats"]["messages"] += 1

            if acc.get("auto_voice"):
                audio = ai_tts(reply_text)
                if audio:
                    tmp = f"/tmp/mxa_{acc['id'][:6]}_{int(time.time())}.wav"
                    with open(tmp, "wb") as f:
                        f.write(audio)
                    await client.send_file(event.chat_id, tmp,
                        voice_note=True,
                        caption=reply_text[:200] if len(reply_text) < 200 else "")
                    try: os.remove(tmp)
                    except: pass
                    acc["stats"]["voices"] += 1
                    acc_log(acc, "SUCCESS", f"🎙️ Voice → {sender_name}")
                else:
                    await event.reply(reply_text)
            else:
                await event.reply(reply_text)
                mode = "Rasin" if rasin_mode else "DM"
                acc_log(acc, "SUCCESS", f"💬 [{mode}] → {sender_name}: {reply_text[:50]}")

            acc_msg(acc, chat_title, sender_name, text,
                    replied=True, keyword_hit=bool(kw))
            acc_msg(acc, chat_title, acc["name"], reply_text, msg_type="sent")

        except Exception as e:
            acc["stats"]["errors"] += 1
            acc_log(acc, "ERROR", f"handler: {e}")

# ═══════════════════════════════════════════════════════════════
# START / STOP ACCOUNT
# ═══════════════════════════════════════════════════════════════
def start_account(acc):
    if acc.get("running"):
        return {"ok": False, "error": "Already running"}

    loop = ensure_loop()

    async def _main():
        try:
            from telethon import TelegramClient
        except ImportError:
            acc_log(acc, "ERROR", "Telethon missing: pip install telethon")
            acc["running"] = False
            return

        mode = acc.get("mode","userbot")
        api_id = acc.get("api_id","")
        api_hash = acc.get("api_hash","")
        if not api_id or not api_hash:
            acc_log(acc, "ERROR", "api_id / api_hash missing")
            acc["running"] = False
            return

        sess_name = acc.get("session_name") or f"acc_{acc['id'][:8]}"
        sess_path = os.path.join(SESSIONS_DIR, sess_name)

        verify_client = None
        if acc["id"] in _verify_state:
            verify_client = _verify_state[acc["id"]].get("client")

        try:
            if mode == "bot":
                token = acc.get("bot_token","")
                if not token:
                    acc_log(acc, "ERROR", "bot_token missing")
                    acc["running"] = False
                    return
                client = TelegramClient(sess_path, int(api_id), api_hash)
                await client.start(bot_token=token)
            else:
                if verify_client:
                    client = verify_client
                    acc_log(acc, "INFO", "Using verified client")
                else:
                    client = TelegramClient(sess_path, int(api_id), api_hash)
                    await client.connect()
                    if not await client.is_user_authorized():
                        await client.disconnect()
                        acc["running"] = False
                        acc["needs_verify"] = True
                        acc_log(acc, "WARN", "⚠ Phone verify required — use web UI")
                        return
                    await client.start(phone=acc.get("phone",""))

            acc["_client"] = client
            acc["connected"] = True
            acc["uptime_start"] = datetime.now()
            acc["needs_verify"] = False

            if acc["id"] in _verify_state:
                _verify_state.pop(acc["id"], None)

            me = await client.get_me()
            acc["name"] = me.first_name or acc["name"]
            acc["username"] = f"@{me.username}" if me.username else str(me.id)
            acc_log(acc, "SUCCESS", f"Connected: {acc['name']} ({acc['username']})")

            _run_dm_handler(acc, client)

            acc_log(acc, "INFO", "🤖 DM-only listening (Rasin special mode active)…")
            await client.run_until_disconnected()

        except Exception as e:
            acc["stats"]["errors"] += 1
            acc_log(acc, "ERROR", f"Client error: {e}")
        finally:
            acc["running"] = False
            acc["connected"] = False
            acc["uptime_start"] = None
            acc["_client"] = None
            acc_log(acc, "INFO", "Disconnected")

    acc["running"] = True
    task = asyncio.run_coroutine_threadsafe(_main(), loop)
    acc["_task"] = task
    return {"ok": True, "message": "Starting…"}

def stop_account(acc):
    if not acc.get("running"):
        return {"ok": False, "error": "Not running"}
    client = acc.get("_client")
    loop = _loop_ref
    if client and loop:
        async def _disconnect():
            try: await client.disconnect()
            except Exception: pass
        try:
            asyncio.run_coroutine_threadsafe(_disconnect(), loop).result(timeout=5)
        except Exception as e:
            log.warning(f"disconnect: {e}")
    acc["running"] = False
    acc["connected"] = False
    acc["uptime_start"] = None
    acc_log(acc, "INFO", "⛔ Stopped")
    return {"ok": True}

# ═══════════════════════════════════════════════════════════════
# VERIFY
# ═══════════════════════════════════════════════════════════════
def verify_send_code(aid):
    if aid not in _accounts:
        return {"ok": False, "error": "account not found"}
    acc = _accounts[aid]
    if acc.get("mode") != "userbot":
        return {"ok": False, "error": "verify only for userbot mode"}

    if aid in _verify_state and _verify_state[aid].get("client"):
        st = _verify_state[aid]
        if st.get("step") in ("code", "authorized"):
            return {"ok": True, "step": st.get("step"),
                    "phone": st.get("phone"),
                    "phone_code_hash": st.get("phone_code_hash")}

    try:
        from telethon import TelegramClient
    except ImportError:
        return {"ok": False, "error": "telethon not installed"}

    api_id = acc.get("api_id","")
    api_hash = acc.get("api_hash","")
    phone = acc.get("phone","")
    if not api_id or not api_hash or not phone:
        return {"ok": False, "error": "api_id / api_hash / phone missing"}

    sess_name = acc.get("session_name") or f"acc_{aid[:8]}"
    sess_path = os.path.join(SESSIONS_DIR, sess_name)

    loop = ensure_loop()

    async def _send():
        client = TelegramClient(sess_path, int(api_id), api_hash)
        await client.connect()
        if await client.is_user_authorized():
            _verify_state[aid] = {
                "client": client,
                "phone_code_hash": "",
                "phone": phone,
                "step": "authorized",
            }
            return {"ok": True, "already": True, "step": "authorized"}
        sent = await client.send_code_request(phone)
        _verify_state[aid] = {
            "client": client,
            "phone_code_hash": sent.phone_code_hash,
            "phone": phone,
            "step": "code",
        }
        acc["needs_verify"] = True
        acc_log(acc, "INFO", f"📲 OTP sent to {phone}")
        return {"ok": True, "step": "code", "phone": phone,
                "phone_code_hash": sent.phone_code_hash}

    try:
        return asyncio.run_coroutine_threadsafe(_send(), loop).result(timeout=30)
    except Exception as e:
        return {"ok": False, "error": str(e)}

def verify_submit_code(aid, code):
    if aid not in _verify_state:
        return {"ok": False, "error": "call send-code first"}
    st = _verify_state[aid]
    if st.get("step") == "authorized":
        return {"ok": True, "step": "done"}
    if st.get("step") != "code":
        return {"ok": False, "error": "invalid step"}

    acc = _accounts.get(aid)
    loop = ensure_loop()

    async def _submit():
        client = st["client"]
        try:
            await client.sign_in(
                phone=st["phone"],
                code=code,
                phone_code_hash=st["phone_code_hash"],
            )
            return {"ok": True, "step": "done"}
        except Exception as e:
            err = str(e)
            if "password" in err.lower() or "SessionPasswordNeeded" in err:
                st["step"] = "2fa"
                return {"ok": True, "step": "2fa"}
            return {"ok": False, "error": err}

    try:
        result = asyncio.run_coroutine_threadsafe(_submit(), loop).result(timeout=30)
        if result.get("ok") and result.get("step") == "done":
            if acc:
                acc["needs_verify"] = False
                acc_log(acc, "SUCCESS", "✅ OTP verified")
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}

def verify_submit_2fa(aid, password):
    if aid not in _verify_state:
        return {"ok": False, "error": "call send-code first"}
    st = _verify_state[aid]
    if st.get("step") != "2fa":
        return {"ok": False, "error": "not in 2FA step"}

    acc = _accounts.get(aid)
    loop = ensure_loop()

    async def _submit():
        client = st["client"]
        try:
            await client.sign_in(password=password)
            return {"ok": True, "step": "done"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    try:
        result = asyncio.run_coroutine_threadsafe(_submit(), loop).result(timeout=30)
        if result.get("ok"):
            if acc:
                acc["needs_verify"] = False
                acc_log(acc, "SUCCESS", "✅ 2FA verified")
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}

def verify_cancel(aid):
    if aid in _verify_state:
        st = _verify_state[aid]
        client = st.get("client")
        loop = ensure_loop()
        if client:
            async def _dc():
                try: await client.disconnect()
                except: pass
            try:
                asyncio.run_coroutine_threadsafe(_dc(), loop).result(timeout=5)
            except: pass
        _verify_state.pop(aid, None)
    if aid in _accounts:
        _accounts[aid]["needs_verify"] = False
    return {"ok": True}

# ═══════════════════════════════════════════════════════════════
# SCHEDULER
# ═══════════════════════════════════════════════════════════════
def run_scheduler():
    day_map = {"sun":6,"mon":0,"tue":1,"wed":2,"thu":3,"fri":4,"sat":5}
    while True:
        try:
            now = datetime.now()
            cur_time = now.strftime("%H:%M")
            cur_day = now.weekday()
            for s in CONFIG.get("scheduled", []):
                if not s.get("enabled", True): continue
                if s.get("time") != cur_time: continue
                days = s.get("days", [])
                if days:
                    nums = [day_map.get(d.lower(), -1) for d in days]
                    if cur_day not in nums: continue
                acc_id = s.get("account_id","")
                chat = s.get("chat","")
                text = s.get("text","")
                use_ai = s.get("use_ai", False)
                if not chat or not text: continue
                target_acc = None
                if acc_id and acc_id in _accounts:
                    if _accounts[acc_id].get("connected"):
                        target_acc = _accounts[acc_id]
                else:
                    for a in _accounts.values():
                        if a.get("connected"):
                            target_acc = a; break
                if not target_acc: continue
                client = target_acc.get("_client")
                loop = _loop_ref
                if not client or not loop: continue
                async def _send(tc=target_acc, cl=client):
                    msg = ai_chat(text, tc.get("personality")) if use_ai else text
                    await cl.send_message(chat, msg)
                try:
                    asyncio.run_coroutine_threadsafe(_send(), loop).result(timeout=20)
                    acc_log(target_acc, "SUCCESS", f"📅 Scheduled → {chat}")
                except Exception as e:
                    acc_log(target_acc, "ERROR", f"schedule: {e}")
        except Exception as e:
            log.error(f"scheduler: {e}")
        time.sleep(60)

# ═══════════════════════════════════════════════════════════════
# FLASK API
# ═══════════════════════════════════════════════════════════════
@app.route("/api/accounts", methods=["GET"])
def api_accounts():
    out = []
    for a in _accounts.values():
        out.append({
            "id": a["id"], "name": a["name"],
            "username": a.get("username",""),
            "mode": a.get("mode","userbot"),
            "phone": a.get("phone",""),
            "running": a.get("running",False),
            "connected": a.get("connected",False),
            "auto_reply": a.get("auto_reply",False),
            "auto_voice": a.get("auto_voice",False),
            "needs_verify": a.get("needs_verify",False),
            "uptime": acc_uptime(a),
            "stats": a.get("stats",{}),
        })
    return jsonify(out)

@app.route("/api/accounts/add", methods=["POST"])
def api_account_add():
    data = request.json or {}
    aid = str(uuid.uuid4())
    acc = {
        "id": aid,
        "name": data.get("name", data.get("phone","Account")),
        "mode": data.get("mode","userbot"),
        "api_id": str(data.get("api_id","")),
        "api_hash": str(data.get("api_hash","")),
        "phone": str(data.get("phone","")),
        "bot_token": str(data.get("bot_token","")),
        "session_name": data.get("session_name") or f"acc_{aid[:8]}",
        "auto_reply": bool(data.get("auto_reply", False)),
        "auto_voice": bool(data.get("auto_voice", False)),
        "personality": data.get("personality", CONFIG["ai_personality"]),
        "running": False, "connected": False, "username": "",
        "uptime_start": None, "needs_verify": False,
        "stats": {"messages":0,"voices":0,"keywords":0,"errors":0},
        "logs": [], "last_messages": [], "hourly": [0]*24,
        "_client": None, "_task": None,
    }
    _accounts[aid] = acc
    save_accounts()
    acc_log(acc, "INFO", "Account added")
    return jsonify({"ok": True, "id": aid})

@app.route("/api/accounts/<aid>", methods=["DELETE"])
def api_account_delete(aid):
    if aid in _accounts:
        acc = _accounts[aid]
        if acc.get("running"):
            stop_account(acc)
        verify_cancel(aid)
        del _accounts[aid]
        save_accounts()
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "not found"})

@app.route("/api/accounts/<aid>/start", methods=["POST"])
def api_account_start(aid):
    if aid not in _accounts:
        return jsonify({"ok": False, "error": "not found"})
    return jsonify(start_account(_accounts[aid]))

@app.route("/api/accounts/<aid>/stop", methods=["POST"])
def api_account_stop(aid):
    if aid not in _accounts:
        return jsonify({"ok": False, "error": "not found"})
    return jsonify(stop_account(_accounts[aid]))

@app.route("/api/accounts/<aid>/toggle", methods=["POST"])
def api_account_toggle(aid):
    if aid not in _accounts:
        return jsonify({"ok": False, "error": "not found"})
    data = request.json or {}
    acc = _accounts[aid]
    if "auto_reply" in data: acc["auto_reply"] = bool(data["auto_reply"])
    if "auto_voice" in data: acc["auto_voice"] = bool(data["auto_voice"])
    if "personality" in data: acc["personality"] = data["personality"]
    save_accounts()
    return jsonify({"ok": True})

@app.route("/api/accounts/<aid>/status", methods=["GET"])
def api_account_status(aid):
    if aid not in _accounts:
        return jsonify({"ok": False, "error": "not found"})
    a = _accounts[aid]
    return jsonify({
        "id": a["id"], "name": a["name"],
        "username": a.get("username",""),
        "running": a.get("running",False),
        "connected": a.get("connected",False),
        "needs_verify": a.get("needs_verify",False),
        "uptime": acc_uptime(a),
        "stats": a.get("stats",{}),
        "logs": a["logs"][:50],
        "last_messages": a["last_messages"][:30],
        "hourly": a["hourly"],
    })

@app.route("/api/accounts/<aid>/verify/send-code", methods=["POST"])
def api_verify_send(aid):
    return jsonify(verify_send_code(aid))

@app.route("/api/accounts/<aid>/verify/submit-code", methods=["POST"])
def api_verify_code(aid):
    code = (request.json or {}).get("code","").strip()
    if not code:
        return jsonify({"ok": False, "error": "code required"})
    return jsonify(verify_submit_code(aid, code))

@app.route("/api/accounts/<aid>/verify/submit-2fa", methods=["POST"])
def api_verify_2fa(aid):
    pw = (request.json or {}).get("password","").strip()
    if not pw:
        return jsonify({"ok": False, "error": "password required"})
    return jsonify(verify_submit_2fa(aid, pw))

@app.route("/api/accounts/<aid>/verify/cancel", methods=["POST"])
def api_verify_cancel(aid):
    return jsonify(verify_cancel(aid))

@app.route("/api/config", methods=["GET"])
def api_cfg_get():
    return jsonify(CONFIG)

@app.route("/api/config", methods=["POST"])
def api_cfg_set():
    global CONFIG
    data = request.json or {}
    CONFIG.update(data)
    save_config(CONFIG)
    return jsonify({"ok": True})

@app.route("/api/test-ai", methods=["POST"])
def api_test_ai():
    d = request.json or {}
    return jsonify({
        "ok": True,
        "reply": ai_chat(d.get("message","Hello"),
                         d.get("personality", CONFIG["ai_personality"]))
    })

@app.route("/api/test-tts", methods=["POST"])
def api_test_tts():
    d = request.json or {}
    audio = ai_tts(d.get("text","হ্যালো!"),
                   d.get("voice", CONFIG["tts_voice"]),
                   d.get("style", CONFIG["tts_style"]))
    if audio:
        return jsonify({"ok": True, "audio_b64": base64.b64encode(audio).decode()})
    return jsonify({"ok": False, "error": "TTS failed"})

@app.route("/api/keywords", methods=["GET"])
def api_kw_get():
    return jsonify(CONFIG.get("keyword_triggers", []))

@app.route("/api/keywords", methods=["POST"])
def api_kw_set():
    global CONFIG
    CONFIG["keyword_triggers"] = (request.json or {}).get("keywords", [])
    save_config(CONFIG)
    return jsonify({"ok": True})

@app.route("/api/scheduled", methods=["GET"])
def api_sc_get():
    return jsonify(CONFIG.get("scheduled", []))

@app.route("/api/scheduled", methods=["POST"])
def api_sc_set():
    global CONFIG
    CONFIG["scheduled"] = (request.json or {}).get("scheduled", [])
    save_config(CONFIG)
    return jsonify({"ok": True})

@app.route("/api/send-message", methods=["POST"])
def api_send_msg():
    d = request.json or {}
    aid = d.get("account_id","")
    chat = d.get("chat_id","")
    text = d.get("text","")
    use_ai = d.get("use_ai", False)
    use_voice = d.get("use_voice", False)

    if not chat or not text:
        return jsonify({"ok": False, "error": "chat_id & text required"})

    acc = _accounts.get(aid) if aid else None
    if not acc:
        for a in _accounts.values():
            if a.get("connected"):
                acc = a; break
    if not acc or not acc.get("connected"):
        return jsonify({"ok": False, "error": "No connected account"})

    client = acc.get("_client")
    loop = _loop_ref
    if not client or not loop:
        return jsonify({"ok": False, "error": "No active client"})

    async def _send():
        msg = ai_chat(text, acc.get("personality")) if use_ai else text
        if use_voice:
            audio = ai_tts(msg)
            if audio:
                tmp = f"/tmp/mxa_{acc['id'][:6]}_{int(time.time())}.wav"
                with open(tmp, "wb") as f:
                    f.write(audio)
                await client.send_file(chat, tmp, voice_note=True,
                                        caption=msg[:200])
                try: os.remove(tmp)
                except: pass
                acc["stats"]["voices"] += 1
                return {"ok": True, "sent": msg, "type": "voice"}
        await client.send_message(chat, msg)
        return {"ok": True, "sent": msg, "type": "text"}

    try:
        res = asyncio.run_coroutine_threadsafe(_send(), loop).result(timeout=30)
        acc_log(acc, "INFO", f"📤 Manual → {chat}")
        return jsonify(res)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})

@app.route("/")
def serve_index():
    for name in ("index.html", "dashboard.html"):
        if os.path.exists(name):
            return send_from_directory(os.getcwd(), name)
    return "<h1>IMRANxAUTO</h1><p>index.html missing.</p>", 404

@app.route("/<path:filename>")
def serve_static(filename):
    if filename.endswith((".py", ".pyc", ".log", ".session", ".json")):
        return "Not found", 404
    if os.path.exists(filename):
        return send_from_directory(os.getcwd(), filename)
    return "Not found", 404

if __name__ == "__main__":
    print("""
╔══════════════════════════════════════════════════════════════╗
║          M E H E D I x A U T O  v3.4                         ║
║          DM-Only AI · Rasin Best-Friend Mode                 ║
║                                                              ║
║  Web UI → http://localhost:5000                              ║
╚══════════════════════════════════════════════════════════════╝
""")
    load_accounts()
    ensure_loop()
    threading.Thread(target=run_scheduler, daemon=True).start()

    ui_file = None
    for name in ("index.html", "dashboard.html"):
        if os.path.exists(name):
            ui_file = name; break
    if ui_file:
        print(f"[+] Web UI : {ui_file} → http://localhost:5000")
    else:
        print(f"[!] WARNING: index.html missing in {os.getcwd()}")
    print(f"[+] Server : http://0.0.0.0:5000")
    print(f"[+] Rasin special mode: ID={RASIN_UIDS}\n")
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)