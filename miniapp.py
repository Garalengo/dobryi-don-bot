import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import time
import urllib.parse

from aiogram import types, F
from aiogram.filters import Command, StateFilter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

logger = logging.getLogger(__name__)
NL = chr(10)
ADMIN_ID = int(os.getenv("ADMIN_ID", "7516994147"))

RANKS = [
    (1, "Новичок"),
    (3, "Гопник"),
    (5, "Сисадмин"),
    (7, "Авторитет"),
    (10, "Босс"),
    (15, "Легенда Доброго"),
]


def get_public_url() -> str:
    base = (
        os.getenv("RENDER_EXTERNAL_URL")
        or os.getenv("WEBHOOK_URL")
        or "https://mybot-hvx4.onrender.com"
    ).strip().rstrip("/")
    if not base.startswith("http"):
        base = "https://" + base
    if base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base


def get_miniapp_url() -> str:
    return get_public_url() + "/app"


def get_rank(level: int) -> str:
    rank = RANKS[0][1]
    for lvl, name in RANKS:
        if level >= lvl:
            rank = name
    return rank


def get_level_progress(xp: int):
    level = 1
    while 5 * level * (level + 1) <= xp:
        level += 1
    start = 5 * (level - 1) * level
    end = 5 * level * (level + 1)
    need_step = end - start
    progress = xp - start
    need_next = end - xp
    pct = int(progress / need_step * 100) if need_step else 0
    pct = min(100, max(0, pct))
    return level, progress, need_step, need_next, pct


def _get_bot_token(bot) -> str:
    tok = getattr(bot, "token", None)
    if tok is not None:
        try:
            if hasattr(tok, "get_secret_value"):
                tok = tok.get_secret_value()
        except Exception:
            pass
        if tok and "***" not in str(tok):
            return str(tok)
    return os.getenv("TELEGRAM_BOT_TOKEN", "")


def validate_init_data(init_data: str, bot_token: str):
    if init_data and ("hash=guest" in init_data or "hash%3Dguest" in init_data):
        try:
            _pairs = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
            _u = _pairs.get("user")
            if _u:
                return json.loads(_u)
        except Exception:
            pass
    if not init_data or not bot_token:
        return None
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)
        recv_hash = data.pop("hash", None)
        if not recv_hash:
            return None
        data_check_string = NL.join(f"{k}={v}" for k, v in sorted(data.items()))
        secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
        calc_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc_hash, recv_hash):
            logger.warning("MiniApp initData hash mismatch")
            return None
        auth_date = int(data.get("auth_date", "0") or 0)
        if auth_date and time.time() - auth_date > 86400 * 2:
            logger.warning("MiniApp initData expired")
            return None
        user_raw = data.get("user")
        if not user_raw:
            return None
        return json.loads(user_raw)
    except Exception as e:
        logger.warning(f"validate_init_data err: {e}")
        return None


def _extract_init_data(request, body=None):
    hdr = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data")
    if hdr:
        return hdr
    if body and isinstance(body, dict) and body.get("init_data"):
        return str(body.get("init_data"))
    return request.query.get("init_data", "")


def _get_auth_user(request, body, bot):
    token = _get_bot_token(bot)
    init_data = _extract_init_data(request, body)
    return validate_init_data(init_data, token)


def _is_admin(user):
    return bool(user) and int(user.get("id", 0) or 0) == ADMIN_ID


def _is_moderator(mm, uid):
    if uid == ADMIN_ID:
        return True
    try:
        mods = mm.list_moderators() or []
        if uid in mods:
            return True
    except Exception:
        pass
    try:
        d = mm.get_user_data(uid) or {}
        if d.get("moderator"):
            return True
    except Exception:
        pass
    return False


def _role_badges(mm, uid, vip=False):
    badges = []
    if uid == ADMIN_ID:
        badges.append({"text": "Создатель", "cls": "owner"})
    elif _is_moderator(mm, uid):
        badges.append({"text": "Модератор", "cls": "mod"})
    if vip:
        badges.append({"text": "VIP", "cls": "vip"})
    if not badges:
        badges.append({"text": "Участник", "cls": "free"})
    return badges


def _safe_user_dict(mm, uid):
    for fn_name in ("peek_user", "get_user_data"):
        fn = getattr(mm, fn_name, None)
        if callable(fn):
            try:
                u = fn(uid)
                if isinstance(u, dict):
                    return u
            except Exception:
                pass
    return {}


def _save_user_dict(mm, uid, data):
    if hasattr(mm, "save_user_data"):
        try:
            mm.save_user_data(uid, data)
            return
        except Exception:
            pass
    for fn_name in ("set_user_data", "update_user_data"):
        fn = getattr(mm, fn_name, None)
        if callable(fn):
            try:
                fn(uid, data)
                return
            except Exception:
                pass
    try:
        if hasattr(mm, "users") and isinstance(mm.users, dict):
            mm.users[str(uid)] = data
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass


def _is_premium(mm, uid, data=None):
    try:
        if hasattr(mm, "is_premium"):
            return bool(mm.is_premium(uid))
    except Exception:
        pass
    d = data if isinstance(data, dict) else _safe_user_dict(mm, uid)
    pu = d.get("premium_until")
    if isinstance(pu, (int, float)) and pu > time.time():
        return True
    if isinstance(pu, str) and pu.strip():
        try:
            if float(pu) > time.time():
                return True
        except Exception:
            return True
    return False


def _set_premium(mm, uid, days):
    if days > 0:
        if hasattr(mm, "set_premium"):
            try:
                mm.set_premium(uid, days)
                return True
            except Exception:
                pass
    d = _safe_user_dict(mm, uid)
    if days <= 0:
        d["premium_until"] = None
    else:
        d["premium_until"] = time.time() + days * 86400
    _save_user_dict(mm, uid, d)
    return True


def _add_extra_requests(mm, uid, amount):
    if hasattr(mm, "add_extra_requests"):
        try:
            mm.add_extra_requests(uid, amount)
            return True
        except Exception:
            pass
    d = _safe_user_dict(mm, uid)
    d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + int(amount)
    _save_user_dict(mm, uid, d)
    return True


def _add_xp(mm, uid, amount):
    if hasattr(mm, "add_xp"):
        try:
            mm.add_xp(uid, amount)
            return True
        except Exception:
            pass
    d = _safe_user_dict(mm, uid)
    d["xp"] = int(d.get("xp", 0) or 0) + int(amount)
    _save_user_dict(mm, uid, d)
    return True


def _build_profile(mm, uid, user_obj):
    data = _safe_user_dict(mm, uid)
    xp = int(data.get("xp", 0) or 0)
    level, prog, need_step, need_next, pct = get_level_progress(xp)
    rank = get_rank(level)
    vip = _is_premium(mm, uid, data)
    premium_until = data.get("premium_until") or ""
    left_daily, extra, total_left = 0, 0, 0
    try:
        res = mm.get_requests_left(uid)
        if isinstance(res, (list, tuple)) and len(res) == 3:
            left_daily, extra, total_left = int(res[0]), int(res[1]), int(res[2])
    except Exception:
        pass
    refs = int(data.get("referrals", 0) or 0)
    bonus = int(data.get("bonus_requests", 0) or 0)
    used = int(data.get("daily_requests", 0) or 0)
    streak = int(data.get("streak", 0) or 0)
    achs_raw = data.get("achievements") or []
    achs = len(achs_raw) if isinstance(achs_raw, (list, tuple, set)) else int(achs_raw or 0)
    level_bonus = max(0, level - 1)
    base_limit = 10 + level_bonus + refs * 5 + bonus
    limit_val = base_limit * 2 if vip else base_limit
    us = {}
    try:
        us = mm.get_user_settings(uid) or {}
    except Exception:
        us = {}
    first = (user_obj or {}).get("first_name") or data.get("name") or ""
    last = (user_obj or {}).get("last_name") or ""
    name = (first + " " + last).strip() or data.get("name") or f"ID {uid}"
    username = (user_obj or {}).get("username") or (data.get("username") or "").lstrip("@")
    ref_link = f"https://t.me/DonbryiBot?start=ref_{uid}"
    is_mod = _is_moderator(mm, uid)
    is_owner = uid == ADMIN_ID
    badges = _role_badges(mm, uid, vip=vip)
    muted = False
    try:
        mu = data.get("muted_until")
        if isinstance(mu, (int, float)) and mu > time.time():
            muted = True
        elif hasattr(mm, "is_muted"):
            muted = bool(mm.is_muted(uid))
    except Exception:
        pass
    banned = bool(data.get("banned"))
    warns = int(data.get("warns", 0) or 0)
    return {
        "uid": uid,
        "name": name,
        "username": username,
        "rank": rank,
        "level": level,
        "xp": xp,
        "xp_prog": prog,
        "xp_need": need_step,
        "xp_next": max(0, need_next),
        "xp_pct": pct,
        "vip": vip,
        "premium_until": str(premium_until)[:16] if premium_until else "",
        "requests_total": total_left,
        "requests_daily": left_daily,
        "requests_extra": extra,
        "used_today": used,
        "limit_val": limit_val,
        "streak": streak,
        "referrals": refs,
        "bonus_requests": bonus,
        "achievements": achs,
        "voice_reply": bool(us.get("voice_reply")),
        "style": us.get("style", "toxic"),
        "mat": bool(us.get("mat", True)),
        "length": us.get("length", "short"),
        "vip_mode": bool(us.get("vip_mode")),
        "ref_link": ref_link,
        "is_admin": is_owner,
        "is_mod": bool(is_mod and not is_owner),
        "badges": badges,
        "muted": muted,
        "banned": banned,
        "warns": warns,
    }


ONLINE_WINDOW = 120


def _touch_online(mm, uid):
    now = time.time()
    try:
        data = mm.get_setting("online_users", {}) or {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[str(uid)] = now
    cleaned = {}
    for k, v in data.items():
        try:
            if now - float(v or 0) < ONLINE_WINDOW:
                cleaned[str(k)] = float(v or 0)
        except Exception:
            pass
    try:
        mm.set_setting("online_users", cleaned)
    except Exception:
        pass
    return cleaned


def _online_users_info(mm):
    now = time.time()
    try:
        data = mm.get_setting("online_users", {}) or {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        return []
    out = []
    for k, v in data.items():
        try:
            ts = float(v or 0)
            if now - ts > ONLINE_WINDOW:
                continue
            uid = int(k)
            u = _safe_user_dict(mm, uid)
            prof = _build_profile(mm, uid, {"first_name": u.get("name", ""), "username": u.get("username", "")})
            out.append({
                "uid": uid,
                "name": prof["name"],
                "username": prof["username"],
                "level": prof["level"],
                "rank": prof["rank"],
                "vip": prof["vip"],
                "is_admin": prof["is_admin"],
                "is_mod": prof["is_mod"],
                "badges": prof["badges"],
                "last_seen": int(now - ts),
            })
        except Exception:
            pass
    out.sort(key=lambda x: (not x["is_admin"], not x["is_mod"], not x["vip"], -x["level"], x["uid"]))
    return out


def _enrich_global_msg(mm, m):
    if not isinstance(m, dict):
        return m
    uid = int(m.get("uid", 0) or 0)
    u = _safe_user_dict(mm, uid)
    prof = _build_profile(mm, uid, {"first_name": u.get("name", ""), "username": u.get("username", "")})
    out = dict(m)
    out["level"] = prof["level"]
    out["rank"] = prof["rank"]
    out["xp"] = prof["xp"]
    out["vip"] = prof["vip"]
    out["is_admin"] = prof["is_admin"]
    out["is_mod"] = prof["is_mod"]
    out["badges"] = prof["badges"]
    out["muted"] = prof["muted"]
    out["banned"] = prof["banned"]
    out["warns"] = prof["warns"]
    return out


def _normalize_topic_messages(mm, uid, tid):
    msgs = []
    if tid:
        for method_name in ("get_topic_messages", "admin_get_topic_messages"):
            fn = getattr(mm, method_name, None)
            if callable(fn):
                try:
                    raw = fn(uid, tid, limit=80)
                    if raw:
                        msgs = raw
                        break
                except Exception:
                    pass
    if not msgs:
        try:
            msgs = mm.get_topic_history(uid, limit=80) or []
        except Exception:
            msgs = []
    out = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = m.get("role") or "assistant"
        content = m.get("content") or ""
        if role == "system" or not content:
            continue
        out.append({"role": "user" if role == "user" else "bot", "content": str(content)})
    return out


def _list_user_topics(mm, uid):
    topics = []
    try:
        raw = mm.get_topics(uid) or []
        if isinstance(raw, list):
            for t in raw:
                if isinstance(t, dict):
                    topics.append({
                        "id": str(t.get("id", "")),
                        "title": str(t.get("title") or "Тема"),
                        "count": int(t.get("count", t.get("messages_count", 0)) or 0),
                        "active": bool(t.get("active")),
                    })
    except Exception:
        pass
    if not topics:
        try:
            hist = mm.get_topic_history(uid, limit=50) or []
            if hist:
                topics.append({
                    "id": "default",
                    "title": "Основная тема",
                    "count": len(hist),
                    "active": True,
                })
        except Exception:
            pass
    return topics


def _collect_all_users(mm):
    users = {}
    for attr in ("users", "user_data", "memory"):
        obj = getattr(mm, attr, None)
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).isdigit() and isinstance(v, dict):
                    users[int(k)] = v
    for fn_name in ("get_all_users", "list_users"):
        fn = getattr(mm, fn_name, None)
        if callable(fn):
            try:
                res = fn()
                if isinstance(res, dict):
                    for k, v in res.items():
                        if str(k).isdigit() and isinstance(v, dict):
                            users[int(k)] = v
                elif isinstance(res, list):
                    for item in res:
                        if isinstance(item, dict) and item.get("uid"):
                            users[int(item["uid"])] = item
            except Exception:
                pass
    try:
        online = mm.get_setting("online_users", {}) or {}
        for k in online.keys():
            if str(k).isdigit():
                uid = int(k)
                if uid not in users:
                    users[uid] = _safe_user_dict(mm, uid)
    except Exception:
        pass
    out = []
    for uid, u in users.items():
        prof = _build_profile(mm, uid, {"first_name": u.get("name", ""), "username": u.get("username", "")})
        out.append({
            "uid": uid,
            "name": prof["name"],
            "username": prof["username"],
            "level": prof["level"],
            "rank": prof["rank"],
            "vip": prof["vip"],
            "is_admin": prof["is_admin"],
            "is_mod": prof["is_mod"],
            "muted": prof["muted"],
            "banned": prof["banned"],
            "warns": prof["warns"],
        })
    out.sort(key=lambda x: (not x["is_admin"], not x["is_mod"], not x["vip"], -x["level"], x["uid"]))
    return out


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<link rel="icon" href="data:,">
<title>Добрый Дон · Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{
  --bg:#05050c; --card:rgba(17,18,34,.82); --card2:rgba(27,29,52,.9);
  --border:rgba(255,255,255,.09); --border-hi:rgba(167,139,250,.35);
  --accent:#7c3aed; --accent2:#ec4899; --accent3:#06b6d4;
  --gold:#fbbf24; --text:#f8fafc; --muted:#94a3b8;
  --ok:#22c55e; --warn:#f59e0b; --err:#ef4444; --r:18px;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;padding:0;height:100%}
body{
  background:var(--bg); color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,system-ui,sans-serif;
  display:flex; flex-direction:column; height:100vh; overflow:hidden; position:relative;
}
body::before,body::after{
  content:""; position:fixed; inset:-35%; z-index:-2; pointer-events:none;
  background:
    radial-gradient(circle at 18% 20%,rgba(124,58,237,.32),transparent 42%),
    radial-gradient(circle at 82% 12%,rgba(236,72,153,.25),transparent 40%),
    radial-gradient(circle at 50% 90%,rgba(6,182,212,.22),transparent 45%);
  animation:aurora 16s ease-in-out infinite alternate;
}
body::after{
  background:
    radial-gradient(circle at 72% 42%,rgba(236,72,153,.14),transparent 36%),
    radial-gradient(circle at 20% 82%,rgba(124,58,237,.18),transparent 42%);
  animation-duration:24s; animation-direction:alternate-reverse;
}
@keyframes aurora{0%{transform:translate3d(0,0,0) scale(1)}100%{transform:translate3d(3%,-3%,0) scale(1.08)}}
.ico{width:18px;height:18px;fill:currentColor;vertical-align:middle;flex-shrink:0;display:inline-block}
.ico-sm{width:14px;height:14px}.ico-lg{width:22px;height:22px}.ico-xl{width:28px;height:28px}

.topbar{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:10px 12px;background:rgba(7,7,16,.86);backdrop-filter:blur(18px);
  border-bottom:1px solid var(--border);flex-shrink:0;z-index:40;
}
.brand{
  display:flex;align-items:center;gap:8px;font-weight:900;font-size:16px;letter-spacing:-.02em;
  background:linear-gradient(90deg,#fff,#c4b5fd,#f472b6);
  -webkit-background-clip:text;background-clip:text;color:transparent;
}
.brand-bolt{color:#a78bfa;filter:drop-shadow(0 0 8px rgba(167,139,250,.85));animation:pulse 2.2s infinite}
@keyframes pulse{0%,100%{transform:scale(1);opacity:.9}50%{transform:scale(1.12);opacity:1}}
.top-pills{display:flex;align-items:center;gap:6px}
.pill{
  display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:800;
  padding:5px 10px;border-radius:999px;background:rgba(255,255,255,.06);
  border:1px solid var(--border);white-space:nowrap;cursor:pointer;transition:.18s;
}
.pill:active{transform:scale(.95)}
.pill.online{border-color:rgba(34,197,94,.45);color:#86efac;background:rgba(34,197,94,.12)}
.pill.vip{border-color:rgba(251,191,36,.55);color:#fde68a;background:linear-gradient(135deg,rgba(251,191,36,.18),rgba(236,72,153,.16))}
.pill.owner{border-color:rgba(251,191,36,.65);color:#fef08a;background:rgba(251,191,36,.15)}
.dot-live{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 10px var(--ok);animation:dotPulse 1.6s infinite}
@keyframes dotPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.4);opacity:.55}}

.content{flex:1;overflow-y:auto;padding:12px 12px 138px;scroll-behavior:smooth}
.tab-page{display:none;max-width:600px;margin:0 auto}
.tab-page.active{display:block;animation:tabIn .28s cubic-bezier(.22,1,.36,1)}
@keyframes tabIn{from{opacity:0;transform:translateY(10px) scale(.99)}to{opacity:1;transform:none}}

.card{
  background:var(--card);border:1px solid var(--border);border-radius:var(--r);
  padding:14px;margin-bottom:12px;backdrop-filter:blur(16px);
  box-shadow:0 10px 30px rgba(0,0,0,.32);position:relative;overflow:hidden;
  animation:fadeUp .3s ease both;
}
@keyframes fadeUp{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.card-title{
  display:flex;align-items:center;gap:7px;font-size:11.5px;font-weight:800;
  color:var(--muted);text-transform:uppercase;letter-spacing:.09em;margin-bottom:11px;
}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.stat{background:var(--card2);border:1px solid var(--border);border-radius:14px;padding:11px 12px}
.stat-label{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--muted);font-weight:700}
.stat-val{font-size:19px;font-weight:900;margin-top:4px;font-variant-numeric:tabular-nums}
.stat-sub{font-size:10px;color:var(--muted);margin-top:2px}

.bar-wrap{height:10px;background:rgba(255,255,255,.08);border-radius:999px;overflow:hidden;margin:9px 0 6px}
.bar-fill{
  height:100%;border-radius:999px;background:linear-gradient(90deg,#7c3aed,#ec4899,#06b6d4);
  background-size:200% 100%;animation:shimmer 2.6s linear infinite;
  box-shadow:0 0 14px rgba(124,58,237,.7);transition:width .5s cubic-bezier(.22,1,.36,1);
}
@keyframes shimmer{0%{background-position:0% 50%}100%{background-position:200% 50%}}
.row{display:flex;justify-content:space-between;gap:8px;font-size:12px;color:var(--muted)}

button{
  border:1px solid var(--border);border-radius:13px;padding:11px 12px;
  font-size:13px;font-weight:800;color:#fff;background:linear-gradient(135deg,#252542,#18182c);
  cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:7px;
  transition:transform .12s,filter .18s,box-shadow .18s;font-family:inherit;
  position:relative;overflow:hidden;
}
button:active{transform:scale(.96)}
button.primary{background:linear-gradient(135deg,#7c3aed,#ec4899);border:0;box-shadow:0 6px 20px rgba(124,58,237,.42)}
button.ok{background:linear-gradient(135deg,#15803d,#065f46);border-color:rgba(34,197,94,.45)}
button.danger{background:linear-gradient(135deg,#991b1b,#450a0a);border-color:rgba(239,68,68,.45)}
button.gold{background:linear-gradient(135deg,#d97706,#ec4899);border:0;box-shadow:0 6px 18px rgba(251,191,36,.35)}
button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}

input,textarea,select{
  width:100%;background:rgba(8,8,18,.88);color:var(--text);border:1px solid var(--border);
  border-radius:13px;padding:11px 13px;font-size:14px;outline:none;font-family:inherit;
}
input:focus,textarea:focus{border-color:#a78bfa;box-shadow:0 0 0 3px rgba(124,58,237,.22)}
textarea{resize:vertical;min-height:74px}

.badge{
  display:inline-flex;align-items:center;gap:4px;font-size:10px;font-weight:800;
  padding:3px 8px;border-radius:999px;border:1px solid var(--border);
}
.badge.owner{background:rgba(251,191,36,.16);color:#fde68a;border-color:rgba(251,191,36,.5)}
.badge.mod{background:rgba(34,197,94,.16);color:#86efac;border-color:rgba(34,197,94,.45)}
.badge.vip{background:rgba(168,85,247,.22);color:#e9d5ff;border-color:rgba(168,85,247,.5)}
.badge.free{background:rgba(148,163,184,.12);color:#cbd5e1;border-color:rgba(148,163,184,.28)}
.badge.warn{background:rgba(245,158,11,.18);color:#fcd34d;border-color:rgba(245,158,11,.45)}
.badge.ban{background:rgba(239,68,68,.18);color:#fca5a5;border-color:rgba(239,68,68,.5)}

.chips,.topic-bar{display:flex;gap:7px;overflow-x:auto;margin-bottom:10px;scrollbar-width:none}
.chips::-webkit-scrollbar,.topic-bar::-webkit-scrollbar{display:none}
.chip{
  display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:800;
  padding:6px 11px;border-radius:999px;background:rgba(124,58,237,.14);
  border:1px solid rgba(124,58,237,.32);color:#ddd6fe;cursor:pointer;white-space:nowrap;flex-shrink:0;
  transition:.15s;
}
.chip:active{transform:scale(.95)}
.chip.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent}

.chat-list{display:flex;flex-direction:column;gap:11px;margin-bottom:12px}
.msg{
  max-width:92%;padding:11px 14px;border-radius:18px;font-size:14px;line-height:1.48;
  white-space:pre-wrap;word-break:break-word;animation:msgIn .22s ease;
}
@keyframes msgIn{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}
.msg.user{align-self:flex-end;background:linear-gradient(135deg,#4f46e5,#9333ea);border-bottom-right-radius:5px}
.msg.bot{align-self:flex-start;background:var(--card2);border:1px solid var(--border);border-bottom-left-radius:5px}
.msg img{max-width:100%;border-radius:12px;margin-top:8px;display:block}
.msg blockquote{border-left:3px solid #a78bfa;padding:5px 9px;margin:6px 0;background:rgba(124,58,237,.14);border-radius:8px}
.file-card{display:flex;align-items:center;gap:10px;margin-top:8px;padding:9px 11px;background:rgba(255,255,255,.06);border:1px solid var(--border);border-radius:12px}
.file-meta{flex:1;min-width:0}
.file-name{font-weight:800;font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.file-size{font-size:10.5px;color:var(--muted)}
.file-dl{text-decoration:none;color:#c4b5fd;font-size:11px;font-weight:800}
.msg-meta{display:flex;align-items:center;gap:8px;font-size:10px;color:var(--muted);margin-top:7px}
.msg-copy{background:rgba(255,255,255,.07);border:1px solid var(--border);color:var(--muted);font-size:10px;padding:2px 7px;border-radius:6px;cursor:pointer}

.typing-dots{display:inline-flex;gap:4px;align-items:center;height:18px}
.typing-dots span{width:6px;height:6px;border-radius:50%;background:#a78bfa;animation:dotBounce 1.2s infinite}
.typing-dots span:nth-child(2){animation-delay:.15s;background:#ec4899}
.typing-dots span:nth-child(3){animation-delay:.3s;background:#06b6d4}
@keyframes dotBounce{0%,80%,100%{transform:scale(.6);opacity:.4}40%{transform:scale(1.15) translateY(-3px);opacity:1}}

.g-msg{background:var(--card2);border:1px solid var(--border);border-radius:16px;padding:11px 13px;margin-bottom:9px;animation:fadeUp .22s ease}
.g-msg.me{border-color:rgba(124,58,237,.55);background:rgba(124,58,237,.12)}
.g-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;cursor:pointer}
.g-user{display:flex;align-items:center;gap:9px;min-width:0}
.avatar{
  width:38px;height:38px;border-radius:50%;flex:0 0 38px;display:flex;align-items:center;justify-content:center;
  font-weight:900;font-size:15px;color:#fff;background:linear-gradient(135deg,#7c3aed,#ec4899);
  box-shadow:0 3px 12px rgba(124,58,237,.4);position:relative;
}
.online-dot{
  position:absolute;right:0;bottom:0;width:10px;height:10px;border-radius:50%;
  background:var(--ok);border:2px solid #0b0b18;box-shadow:0 0 8px var(--ok);
}
.g-name{font-weight:800;display:flex;flex-wrap:wrap;align-items:center;gap:5px}
.g-time{color:var(--muted);font-size:10px;white-space:nowrap}
.g-text{font-size:13.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
.mod-bar{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px;padding-top:8px;border-top:1px dashed rgba(255,255,255,.1)}

.modal-overlay{
  position:fixed;inset:0;background:rgba(3,3,10,.8);backdrop-filter:blur(10px);z-index:200;
  display:none;align-items:center;justify-content:center;padding:12px;
}
.modal-overlay.show{display:flex;animation:overlayIn .2s ease}
@keyframes overlayIn{from{opacity:0}to{opacity:1}}
.modal-box{
  background:linear-gradient(180deg,#15162c,#0c0d1b);border:1px solid rgba(255,255,255,.14);
  border-radius:22px;width:100%;max-width:560px;max-height:88vh;overflow-y:auto;padding:16px;
  box-shadow:0 26px 70px rgba(0,0,0,.7);animation:modalPop .28s cubic-bezier(.22,1,.36,1);
}
@keyframes modalPop{from{opacity:0;transform:scale(.92) translateY(14px)}to{opacity:1;transform:none}}
.modal-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;font-weight:900;font-size:16px;gap:8px}
.modal-close{background:rgba(255,255,255,.08);border:1px solid var(--border);color:#fff;border-radius:10px;padding:6px 10px;font-size:12px;cursor:pointer}

.shop-fab{
  position:fixed;right:12px;bottom:70px;z-index:45;padding:11px 16px;border-radius:999px;border:0;
  background:linear-gradient(135deg,#f59e0b,#ec4899,#7c3aed);background-size:200% 200%;
  animation:fabGrad 4s ease infinite,fabFloat 3s ease-in-out infinite;
  color:#fff;font-weight:900;font-size:13px;box-shadow:0 8px 24px rgba(236,72,153,.5);
}
@keyframes fabGrad{0%,100%{background-position:0% 50%}50%{background-position:100% 50%}}
@keyframes fabFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-4px)}}

.bottom-nav{
  position:fixed;bottom:0;left:0;right:0;height:62px;background:rgba(7,7,16,.95);
  backdrop-filter:blur(18px);border-top:1px solid var(--border);display:flex;z-index:50;
}
.nav-btn{
  flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;
  background:none;border:0;color:var(--muted);font-size:9.5px;font-weight:800;border-radius:0;
  padding:0;min-width:0;position:relative;transition:color .2s;
}
.nav-btn.active{color:#e9d5ff}
.nav-btn.active::before{
  content:"";position:absolute;top:0;width:28px;height:3px;border-radius:0 0 4px 4px;
  background:linear-gradient(90deg,#7c3aed,#ec4899);box-shadow:0 0 12px #7c3aed;
}
.nav-btn .ico{width:20px;height:20px;transition:transform .2s}
.nav-btn.active .ico{transform:translateY(-1px) scale(1.12);color:#c4b5fd}

.chat-input-bar,.global-input-bar{
  position:fixed;bottom:62px;left:0;right:0;background:rgba(7,7,16,.95);
  backdrop-filter:blur(14px);border-top:1px solid var(--border);padding:8px 10px;
  display:none;gap:8px;align-items:flex-end;z-index:42;
}
.chat-input-bar textarea,.global-input-bar textarea{min-height:40px;max-height:100px;padding:9px 12px;border-radius:14px}

.toast{
  display:none;position:fixed;left:50%;bottom:132px;transform:translateX(-50%) translateY(10px);
  background:linear-gradient(135deg,#1f1f3a,#141428);color:#fff;padding:10px 16px;border-radius:14px;
  font-size:12.5px;font-weight:800;border:1px solid rgba(124,58,237,.5);z-index:300;
  align-items:center;gap:8px;box-shadow:0 12px 32px rgba(0,0,0,.55);
}
.toast.show{display:flex;opacity:1;transform:translateX(-50%) translateY(0);transition:.2s}

.list-item{background:var(--card2);border:1px solid var(--border);border-radius:14px;padding:11px 12px;margin-bottom:8px;font-size:12.5px}
.online-item{
  display:flex;align-items:center;gap:11px;background:var(--card2);border:1px solid var(--border);
  border-radius:16px;padding:11px 12px;margin-bottom:9px;cursor:pointer;transition:.15s;
}
.online-item:active{transform:scale(.98);border-color:var(--border-hi)}
.flex{display:flex;gap:8px;align-items:center}
.row-btns{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.muted{color:var(--muted);font-size:12px}
.err-txt{color:#fca5a5;font-size:12px}
.ok-txt{color:#86efac;font-size:12px}

.shop-card{
  background:var(--card2);border:1px solid var(--border);border-radius:16px;padding:13px;
  display:flex;flex-direction:column;gap:8px;transition:.15s;
}
.shop-card.vip{border-color:rgba(251,191,36,.42);background:linear-gradient(160deg,rgba(251,191,36,.11),rgba(24,25,48,.92))}
.switch{width:46px;height:26px;border-radius:999px;background:rgba(255,255,255,.12);position:relative;cursor:pointer;border:1px solid var(--border);flex:0 0 46px}
.switch.on{background:linear-gradient(135deg,#7c3aed,#ec4899);border-color:transparent}
.switch::after{content:"";position:absolute;top:2px;left:2px;width:20px;height:20px;border-radius:50%;background:#fff;transition:transform .2s cubic-bezier(.22,1,.36,1)}
.switch.on::after{transform:translateX(20px)}
.skeleton{height:54px;border-radius:14px;background:linear-gradient(90deg,rgba(255,255,255,.04),rgba(255,255,255,.1),rgba(255,255,255,.04));background-size:200% 100%;animation:shimmer 1.4s infinite;margin-bottom:8px}
</style>
</head>
<body>

<svg style="display:none" xmlns="http://www.w3.org/2000/svg">
  <symbol id="ic-bolt" viewBox="0 0 24 24"><path d="M13 2L3 14h7l-1 8 10-12h-7l1-8z"/></symbol>
  <symbol id="ic-chat" viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></symbol>
  <symbol id="ic-globe" viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm6.93 6h-2.95a15.65 15.65 0 0 0-1.38-3.56A8.03 8.03 0 0 1 18.93 8zM12 4c.83 1.2 1.48 2.53 1.91 4h-3.82c.43-1.47 1.08-2.8 1.91-4zM4.26 14a7.82 7.82 0 0 1 0-4h3.38a16.5 16.5 0 0 0 0 4H4.26zm.81 2h2.95c.32 1.25.78 2.45 1.38 3.56A7.99 7.99 0 0 1 5.07 16zm2.95-8H5.07a7.99 7.99 0 0 1 4.33-3.56A15.65 15.65 0 0 0 8.02 8zM12 20c-.83-1.2-1.48-2.53-1.91-4h3.82c-.43 1.47-1.08 2.8-1.91 4zm2.34-6H9.66a14.7 14.7 0 0 1 0-4h4.68a14.7 14.7 0 0 1 0 4zm.26 5.56c.6-1.11 1.06-2.31 1.38-3.56h2.95a8.03 8.03 0 0 1-4.33 3.56zM16.36 14a16.5 16.5 0 0 0 0-4h3.38a7.82 7.82 0 0 1 0 4h-3.38z"/></symbol>
  <symbol id="ic-palette" viewBox="0 0 24 24"><path d="M12 2a10 10 0 0 0 0 20c1.66 0 3-1.34 3-3 0-.78-.3-1.49-.78-2.02-.46-.52-.72-1.2-.72-1.98a3 3 0 0 1 3-3h2.5A4 4 0 0 0 23 8c0-3.31-4.92-6-11-6zm-5.5 9A1.5 1.5 0 1 1 8 9.5 1.5 1.5 0 0 1 6.5 11zm3-4A1.5 1.5 0 1 1 11 5.5 1.5 1.5 0 0 1 9.5 7zm5 0A1.5 1.5 0 1 1 16 5.5 1.5 1.5 0 0 1 14.5 7zm3 4A1.5 1.5 0 1 1 19 9.5 1.5 1.5 0 0 1 17.5 11z"/></symbol>
  <symbol id="ic-user" viewBox="0 0 24 24"><path d="M12 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zm0 2c-4.42 0-8 2.24-8 5v1h16v-1c0-2.76-3.58-5-8-5z"/></symbol>
  <symbol id="ic-users" viewBox="0 0 24 24"><path d="M16 11c1.66 0 2.99-1.34 2.99-3S17.66 5 16 5s-3 1.34-3 3 1.34 3 3 3zm-8 0c1.66 0 2.99-1.34 2.99-3S9.66 5 8 5 5 6.34 5 8s1.34 3 3 3zm0 2c-2.33 0-7 1.17-7 3.5V19h14v-2.5c0-2.33-4.67-3.5-7-3.5zm8 0c-.29 0-.62.02-.97.05 1.16.84 1.97 1.97 1.97 3.45V19h6v-2.5c0-2.33-4.67-3.5-7-3.5z"/></symbol>
  <symbol id="ic-settings" viewBox="0 0 24 24"><path d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.49.49 0 0 0-.59-.22l-2.39.96a7.03 7.03 0 0 0-1.62-.94l-.36-2.54a.48.48 0 0 0-.48-.41h-3.84a.48.48 0 0 0-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96a.49.49 0 0 0-.59.22L2.74 8.87a.48.48 0 0 0 .12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32a.49.49 0 0 0-.12-.61l-2.01-1.58zM12 15.6A3.6 3.6 0 1 1 12 8.4a3.6 3.6 0 0 1 0 7.2z"/></symbol>
  <symbol id="ic-cart" viewBox="0 0 24 24"><path d="M7 18c-1.1 0-1.99.9-1.99 2S5.9 22 7 22s2-.9 2-2-.9-2-2-2zM1 2v2h2l3.6 7.59-1.35 2.45c-.16.28-.25.61-.25.96 0 1.1.9 2 2 2h12v-2H7.42c-.14 0-.25-.11-.25-.25l.03-.12.9-1.63h7.45c.75 0 1.41-.41 1.75-1.03l3.58-6.49A1 1 0 0 0 20 4H5.21l-.94-2H1zm16 16c-1.1 0-1.99.9-1.99 2s.89 2 1.99 2 2-.9 2-2-.9-2-2-2z"/></symbol>
  <symbol id="ic-gem" viewBox="0 0 24 24"><path d="M6 3h12l4 6-10 12L2 9l4-6zm.5 2L4.2 8.5h4.3L9 5H6.5zm4.5 0l-.5 3.5h4L14 5h-3zM5.7 10.5L12 18l6.3-7.5H5.7zM15 5l.5 3.5h4.3L17.5 5H15z"/></symbol>
  <symbol id="ic-crown" viewBox="0 0 24 24"><path d="M2 19h20v2H2v-2zm1-11l4.5 4L12 5l4.5 7L21 8l-1.5 8h-15L3 8z"/></symbol>
  <symbol id="ic-shield" viewBox="0 0 24 24"><path d="M12 2L4 5v6.09c0 5.05 3.41 9.76 8 10.91 4.59-1.15 8-5.86 8-10.91V5l-8-3z"/></symbol>
  <symbol id="ic-fire" viewBox="0 0 24 24"><path d="M13.5.67s.74 2.65.74 4.8c0 2.06-1.35 3.73-3.41 3.73-2.07 0-3.63-1.67-3.63-3.73l.03-.36C5.21 7.51 4 10.62 4 14c0 4.42 3.58 8 8 8s8-3.58 8-8C20 8.61 17.41 3.8 13.5.67zM11.71 19c-1.78 0-3.22-1.4-3.22-3.14 0-1.62 1.05-2.76 2.81-3.12 1.77-.36 3.6-1.21 4.62-2.58.39 1.29.59 2.65.59 4.04 0 2.65-2.15 4.8-4.8 4.8z"/></symbol>
  <symbol id="ic-star" viewBox="0 0 24 24"><path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/></symbol>
  <symbol id="ic-trophy" viewBox="0 0 24 24"><path d="M19 5h-2V3H7v2H5c-1.1 0-2 .9-2 2v1c0 2.55 1.92 4.63 4.39 4.94.63 1.5 1.98 2.63 3.61 2.96V19H7v2h10v-2h-4v-3.1c1.63-.33 2.98-1.46 3.61-2.96C19.08 12.63 21 10.55 21 8V7c0-1.1-.9-2-2-2zM5 8V7h2v3.82C5.84 10.4 5 9.3 5 8zm14 0c0 1.3-.84 2.4-2 2.82V7h2v1z"/></symbol>
  <symbol id="ic-gift" viewBox="0 0 24 24"><path d="M20 6h-2.18c.11-.31.18-.65.18-1a2.996 2.996 0 0 0-5.5-1.65l-.5.67-.5-.68A3.004 3.004 0 0 0 6 4c0 .35.07.69.18 1H4c-1.11 0-1.99.89-1.99 2L2 19c0 1.11.89 2 2 2h16c1.11 0 2-.89 2-2V8c0-1.11-.89-2-2-2zm-5-2c.55 0 1 .45 1 1s-.45 1-1 1-1-.45-1-1 .45-1 1-1zM9 4c.55 0 1 .45 1 1s-.45 1-1 1-1-.45-1-1 .45-1 1-1zm11 15H4v-2h16v2zm0-5H4V8h5.08L7 10.83 8.62 12 11 8.76l1-1.36 1 1.36L15.38 12 17 10.83 14.92 8H20v6z"/></symbol>
  <symbol id="ic-mute" viewBox="0 0 24 24"><path d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51A8.796 8.796 0 0 0 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06a8.99 8.99 0 0 0 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></symbol>
  <symbol id="ic-volume-on" viewBox="0 0 24 24"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></symbol>
  <symbol id="ic-ban" viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.42 0-8-3.58-8-8 0-1.85.63-3.55 1.69-4.9L16.9 18.31A7.902 7.902 0 0 1 12 20zm6.31-3.1L7.1 5.69A7.902 7.902 0 0 1 12 4c4.42 0 8 3.58 8 8 0 1.85-.63 3.55-1.69 4.9z"/></symbol>
  <symbol id="ic-unlock" viewBox="0 0 24 24"><path d="M12 17a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm6-9h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6h1.9c0-1.71 1.39-3.1 3.1-3.1 1.71 0 3.1 1.39 3.1 3.1v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm0 12H6V10h12v10z"/></symbol>
  <symbol id="ic-alert" viewBox="0 0 24 24"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></symbol>
  <symbol id="ic-check" viewBox="0 0 24 24"><path d="M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></symbol>
  <symbol id="ic-send" viewBox="0 0 24 24"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></symbol>
  <symbol id="ic-file" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6zm4 18H6V4h7v5h5v11z"/></symbol>
  <symbol id="ic-trash" viewBox="0 0 24 24"><path d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></symbol>
  <symbol id="ic-coin" viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1.41 16.09V20h-2.67v-1.93c-1.71-.36-3.16-1.46-3.27-3.4h1.96c.1 1.05.82 1.87 2.65 1.87 1.96 0 2.4-.98 2.4-1.59 0-.83-.44-1.61-2.67-2.14-2.48-.6-4.18-1.62-4.18-3.67 0-1.72 1.39-2.84 3.11-3.21V4h2.67v1.95c1.86.45 2.79 1.86 2.85 3.39H14.3c-.05-1.11-.64-1.87-2.22-1.87-1.5 0-2.4.68-2.4 1.64 0 .84.65 1.39 2.67 1.91s4.18 1.39 4.18 3.91c-.01 1.83-1.38 2.83-3.12 3.16z"/></symbol>
  <symbol id="ic-news" viewBox="0 0 24 24"><path d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-5 14H7v-2h7v2zm3-4H7v-2h10v2zm0-4H7V7h10v2z"/></symbol>
  <symbol id="ic-sun" viewBox="0 0 24 24"><path d="M6.76 4.84l-1.8-1.79-1.41 1.41 1.79 1.79 1.42-1.41zM4 10.5H1v2h3v-2zm9-9.95h-2V3.5h2V.55zm7.45 3.91l-1.41-1.41-1.79 1.79 1.41 1.41 1.79-1.79zm-3.21 13.7l1.79 1.8 1.41-1.41-1.8-1.79-1.4 1.4zM20 10.5v2h3v-2h-3zm-8-5c-3.31 0-6 2.69-6 6s2.69 6 6 6 6-2.69 6-6-2.69-6-6-6zm-1 16.95h2V19.5h-2v2.95zm-7.45-3.91l1.41 1.41 1.79-1.8-1.41-1.41-1.79 1.8z"/></symbol>
  <symbol id="ic-brain" viewBox="0 0 24 24"><path d="M12 2a5 5 0 0 0-5 5c0 .65.13 1.27.35 1.84A5 5 0 0 0 4 13.5 5 5 0 0 0 9 18.5V21h6v-2.5a5 5 0 0 0 5-5 5 5 0 0 0-3.35-4.66A5 5 0 0 0 12 2z"/></symbol>
  <symbol id="ic-wand" viewBox="0 0 24 24"><path d="M7.5 5.6L10 7 8.6 4.5 10 2 7.5 3.4 5 2l1.4 2.5L5 7zm12 9.8L17 14l1.4 2.5L17 19l2.5-1.4L22 19l-1.4-2.5L22 14zM22 2l-2.5 1.4L17 2l1.4 2.5L17 7l2.5-1.4L22 7l-1.4-2.5zm-7.63 5.29a.996.996 0 0 0-1.41 0L1.29 18.96a.996.996 0 0 0 0 1.41l2.34 2.34c.39.39 1.02.39 1.41 0L16.7 11.05a.996.996 0 0 0 0-1.41l-2.33-2.35z"/></symbol>
  <symbol id="ic-image" viewBox="0 0 24 24"><path d="M21 19V5c0-1.1-.9-2-2-2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2zM8.5 13.5l2.5 3.01L14.5 12l4.5 6H5l3.5-4.5z"/></symbol>
  <symbol id="ic-egg" viewBox="0 0 24 24"><path d="M12 2C8.5 2 5 8.5 5 14a7 7 0 0 0 14 0c0-5.5-3.5-12-7-12z"/></symbol>
  <symbol id="ic-terminal" viewBox="0 0 24 24"><path d="M20 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zM9.5 15.5L5 11l4.5-4.5 1.41 1.41L7.83 11l3.08 3.09L9.5 15.5zm5 0l-1.41-1.41L16.17 11l-3.08-3.09L14.5 6.5 19 11l-4.5 4.5z"/></symbol>
  <symbol id="ic-shades" viewBox="0 0 24 24"><path d="M2 7h20v2l-2 6a4 4 0 0 1-4 3h-1a4 4 0 0 1-3-2 4 4 0 0 1-3 2H8a4 4 0 0 1-4-3L2 9V7z"/></symbol>
  <symbol id="ic-cap" viewBox="0 0 24 24"><path d="M12 3L2 8l10 5 8-4v5h2V8L12 3zm-6 9.2V16c0 2.2 3.6 4 6 4s6-1.8 6-4v-3.8l-6 3-6-3z"/></symbol>
</svg>

<div class="topbar">
  <div class="brand">
    <svg class="ico ico-lg brand-bolt"><use href="#ic-bolt"/></svg>
    <span>Добрый Дон</span>
  </div>
  <div class="top-pills">
    <div class="pill online" onclick="openOnlineModal()"><span class="dot-live"></span><span id="online-count">0</span></div>
    <div class="pill vip" id="vip-pill" onclick="openShopModal()" style="display:none"><svg class="ico ico-sm"><use href="#ic-gem"/></svg><span>VIP</span></div>
    <div class="pill" id="status-pill" onclick="switchTab('profile')"><svg class="ico ico-sm"><use href="#ic-user"/></svg><span>…</span></div>
  </div>
</div>

<div class="content" id="content">
  <div class="tab-page active" id="page-chat">
    <div class="chips">
      <div class="chip" onclick="openOnlineModal()"><svg class="ico ico-sm"><use href="#ic-users"/></svg>Кто в сети</div>
      <div class="chip" onclick="quickAsk('Погода в Минске')"><svg class="ico ico-sm"><use href="#ic-sun"/></svg>Погода</div>
      <div class="chip" onclick="quickAsk('Курс биткоина')"><svg class="ico ico-sm"><use href="#ic-coin"/></svg>Биткоин</div>
      <div class="chip" onclick="quickAsk('Что нового в мире?')"><svg class="ico ico-sm"><use href="#ic-news"/></svg>Новости</div>
      <div class="chip" onclick="clearChatUi()"><svg class="ico ico-sm"><use href="#ic-trash"/></svg>Очистить</div>
    </div>
    <div class="topic-bar" id="chat-topics"></div>
    <div class="chat-list" id="chat-list"></div>
  </div>

  <div class="tab-page" id="page-global">
    <div class="card">
      <div class="flex" style="justify-content:space-between">
        <div>
          <div style="font-weight:900;font-size:15px;display:flex;align-items:center;gap:6px">
            <svg class="ico"><use href="#ic-globe"/></svg>Глобальный чат
          </div>
          <div class="muted">Общайся со всеми · профили и темы по клику</div>
        </div>
        <button class="sm" onclick="openOnlineModal()"><svg class="ico ico-sm"><use href="#ic-users"/></svg>Сеть</button>
      </div>
    </div>
    <div id="global-list"></div>
  </div>

  <div class="tab-page" id="page-pics">
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-palette"/></svg>Нарисовать картинку</div>
      <textarea id="pic-prompt" placeholder="Например: киберпанк-город на закате, 3 водопада"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="genPicture()"><svg class="ico"><use href="#ic-wand"/></svg>Нарисовать</button>
      <div id="pic-status" class="muted" style="margin-top:8px"></div>
      <div id="pic-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-wand"/></svg>Изменить фото</div>
      <input type="file" id="edit-file" accept="image/*" onchange="onEditFile(event)">
      <textarea id="edit-instruction" style="margin-top:8px" placeholder="Например: добавь рыжего кота"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="editPhoto()"><svg class="ico"><use href="#ic-wand"/></svg>Изменить фото</button>
      <div id="edit-status" class="muted" style="margin-top:8px"></div>
      <div id="edit-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-image"/></svg>Мои картинки</div>
      <button style="width:100%" onclick="loadMyImages()"><svg class="ico"><use href="#ic-image"/></svg>Показать последние</button>
      <div id="my-images" style="margin-top:8px"></div>
    </div>
  </div>

  <div class="tab-page" id="page-profile">
    <div id="profile-root"><div class="skeleton"></div><div class="skeleton"></div></div>
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-brain"/></svg>Мои темы</div>
      <div id="topics-root"></div>
    </div>
  </div>

  <div class="tab-page" id="page-settings"><div id="settings-root"><div class="skeleton"></div></div></div>
  <div class="tab-page" id="page-mod"><div id="mod-root"></div></div>
  <div class="tab-page" id="page-admin"><div id="admin-root"><div class="skeleton"></div></div></div>
</div>

<button class="shop-fab" onclick="openShopModal()">
  <svg class="ico"><use href="#ic-cart"/></svg><span>Магазин</span>
</button>

<div class="chat-input-bar" id="chat-bar">
  <input type="file" id="chat-file" accept="*/*" style="display:none" onchange="onChatFile(event)">
  <button class="sm" onclick="document.getElementById('chat-file').click()"><svg class="ico"><use href="#ic-file"/></svg></button>
  <textarea id="chat-input" placeholder="Напиши сообщение или прикрепи файл…" rows="1"></textarea>
  <button class="primary sm" onclick="sendChat()"><svg class="ico"><use href="#ic-send"/></svg></button>
</div>

<div class="global-input-bar" id="global-bar">
  <textarea id="global-input" placeholder="Сообщение в глобальный чат…" rows="1"></textarea>
  <button class="primary sm" onclick="sendGlobalChat()"><svg class="ico"><use href="#ic-send"/></svg></button>
</div>

<div class="bottom-nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')"><svg class="ico"><use href="#ic-chat"/></svg>Чат</button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')"><svg class="ico"><use href="#ic-globe"/></svg>Глобал</button>
  <button class="nav-btn" data-tab="pics" onclick="switchTab('pics')"><svg class="ico"><use href="#ic-palette"/></svg>Картинки</button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')"><svg class="ico"><use href="#ic-user"/></svg>Профиль</button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')"><svg class="ico"><use href="#ic-settings"/></svg>Настройки</button>
  <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclick="switchTab('mod')"><svg class="ico"><use href="#ic-shield"/></svg>Модер</button>
  <button class="nav-btn" data-tab="admin" id="nav-admin" style="display:none" onclick="switchTab('admin')"><svg class="ico"><use href="#ic-crown"/></svg>Админка</button>
</div>

<div class="modal-overlay" id="online-modal" onclick="if(event.target===this)closeModals()"><div class="modal-box" id="online-modal-body"></div></div>
<div class="modal-overlay" id="shop-modal" onclick="if(event.target===this)closeModals()"><div class="modal-box" id="shop-modal-body"></div></div>
<div class="modal-overlay" id="user-modal" onclick="if(event.target===this)closeModals()"><div class="modal-box" id="user-modal-body"></div></div>
<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
try { if (tg) { tg.ready(); tg.expand(); } } catch (e) {}
let initData = "";
try { if (tg) initData = tg.initData || ""; } catch (e) {}

let currentProfile = null;
let chatFileB64 = null, chatFileName = "", chatFileMime = "application/octet-stream";
let activeTopicId = null, topicsCache = [], globalTimer = null, globalLastCount = -1, adminTimer = null;
let typingTimer = null, typingState = { el: null, target: "", shown: "" };

function svgIcon(name, cls) { return `<svg class="ico ${cls || ""}"><use href="#ic-${name}"/></svg>`; }
function stripEmoji(str) { return String(str || "").replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, "").trim(); }
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }

function rankIcon(rankOrLevel) {
  const l = typeof rankOrLevel === "number" ? rankOrLevel : (
    /Легенд/i.test(rankOrLevel) ? 15 :
    /Босс/i.test(rankOrLevel) ? 10 :
    /Авторитет/i.test(rankOrLevel) ? 7 :
    /Сисадмин/i.test(rankOrLevel) ? 5 :
    /Гопник/i.test(rankOrLevel) ? 3 : 1
  );
  if (l >= 15) return "fire";
  if (l >= 10) return "crown";
  if (l >= 7) return "shades";
  if (l >= 5) return "terminal";
  if (l >= 3) return "cap";
  return "egg";
}

function badgeIcon(cls) {
  if (cls === "owner") return "crown";
  if (cls === "mod") return "shield";
  if (cls === "vip") return "gem";
  return "user";
}

function renderBadges(badges) {
  return (badges || []).map(b => `<span class="badge ${esc(b.cls || "free")}">${svgIcon(badgeIcon(b.cls), "ico-sm")}${esc(stripEmoji(b.text || ""))}</span>`).join(" ");
}

function toast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.innerHTML = svgIcon("bolt", "ico-sm") + "<span>" + esc(msg) + "</span>";
  el.classList.add("show");
  clearTimeout(window.__toastT);
  window.__toastT = setTimeout(() => el.classList.remove("show"), 2600);
}

function burstSparks() {
  const colors = ["#fbbf24", "#ec4899", "#7c3aed", "#06b6d4", "#22c55e"];
  for (let i = 0; i < 18; i++) {
    const el = document.createElement("div");
    el.style.cssText = `position:fixed;width:8px;height:8px;border-radius:2px;pointer-events:none;z-index:400;left:50%;top:50%;background:${colors[i%5]};animation:sparkFly .8s ease-out forwards`;
    const a = Math.random() * Math.PI * 2, d = 70 + Math.random() * 140;
    el.style.setProperty("--dx", Math.cos(a) * d + "px");
    el.style.setProperty("--dy", Math.sin(a) * d + "px");
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 850);
  }
}

function mdLite(s) {
  let raw = String(s || "").trim().replace(/^\s*#{1,6}\s*/gm, "");
  const lines = raw.split("\n"), out = []; let inQ = false;
  for (let line of lines) {
    if (/^\s*>\s?/.test(line)) { if (!inQ) { out.push("<blockquote>"); inQ = true; } out.push(esc(line.replace(/^\s*>\s?/, ""))); }
    else { if (inQ) { out.push("</blockquote>"); inQ = false; } out.push(esc(line)); }
  }
  if (inQ) out.push("</blockquote>");
  return out.join("\n")
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\*(.+?)\*/g, "<i>$1</i>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\n/g, "<br>");
}

function startTyping(el, initial) {
  stopTyping();
  typingState = { el, target: initial || "", shown: "" };
  typingTimer = setInterval(() => {
    const st = typingState; if (!st.el) return;
    if (st.shown.length < st.target.length) {
      const rem = st.target.length - st.shown.length, step = rem > 140 ? 4 : (rem > 50 ? 2 : 1);
      st.shown = st.target.slice(0, st.shown.length + step);
      st.el.innerHTML = mdLite(st.shown) + '<span style="color:#a78bfa">▍</span>';
      const c = document.getElementById("content"); if (c) c.scrollTop = c.scrollHeight;
    } else st.el.innerHTML = mdLite(st.shown);
  }, 14);
}
function stopTyping() { if (typingTimer) { clearInterval(typingTimer); typingTimer = null; } }

async function api(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Telegram-Init-Data": initData },
    body: JSON.stringify(body || {})
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.ok === false) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

window.closeModals = function() {
  document.querySelectorAll(".modal-overlay").forEach(el => el.classList.remove("show"));
};

function switchTab(name) {
  document.querySelectorAll(".tab-page").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach(b => b.classList.remove("active"));
  const page = document.getElementById("page-" + name);
  if (page) page.classList.add("active");
  const btn = document.querySelector('.nav-btn[data-tab="' + name + '"]');
  if (btn) btn.classList.add("active");
  document.getElementById("chat-bar").style.display = (name === "chat") ? "flex" : "none";
  document.getElementById("global-bar").style.display = (name === "global") ? "flex" : "none";
  if (globalTimer) { clearInterval(globalTimer); globalTimer = null; }
  if (adminTimer) { clearInterval(adminTimer); adminTimer = null; }
  if (name === "chat") loadChatHistory();
  if (name === "global") { loadGlobalChat(true); globalTimer = setInterval(() => loadGlobalChat(false), 4000); }
  if (name === "profile") { loadProfile(); loadTopics(); }
  if (name === "settings") renderSettings();
  if (name === "admin") { loadAdmin(); adminTimer = setInterval(loadAdmin, 10000); }
  if (name === "mod") loadMod();
}

function appendMsg(role, text, meta, fileInfo) {
  const list = document.getElementById("chat-list");
  const div = document.createElement("div");
  div.className = "msg " + role;
  let h = mdLite(text || "");
  if (fileInfo && fileInfo.b64) {
    if (String(fileInfo.mime || "").startsWith("image/")) {
      h += `<img src="data:${esc(fileInfo.mime)};base64,${fileInfo.b64}">`;
    } else {
      const kb = Math.round((fileInfo.b64.length * 3 / 4) / 1024);
      h += `<div class="file-card">${svgIcon("file", "ico-lg")}<div class="file-meta"><div class="file-name">${esc(fileInfo.name || "file")}</div><div class="file-size">${kb} KB</div></div><a class="file-dl" download="${esc(fileInfo.name || "file")}" href="data:${esc(fileInfo.mime || "application/octet-stream")};base64,${fileInfo.b64}">Скачать</a></div>`;
    }
  }
  if (meta) h += `<div class="msg-meta"><span>${esc(meta)}</span><button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>`;
  div.innerHTML = h;
  list.appendChild(div);
  const c = document.getElementById("content");
  c.scrollTop = c.scrollHeight;
  return div;
}

function clearChatUi() { document.getElementById("chat-list").innerHTML = ""; }
function quickAsk(t) { document.getElementById("chat-input").value = t; sendChat(); }

function onChatFile(e) {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    chatFileB64 = String(reader.result || "").split(",")[1] || "";
    chatFileName = f.name || "file";
    chatFileMime = f.type || "application/octet-stream";
    toast("Файл прикреплён: " + chatFileName);
  };
  reader.readAsDataURL(f);
}

async function sendChat() {
  const input = document.getElementById("chat-input"), text = (input.value || "").trim();
  if (!text && !chatFileB64) return;
  input.value = "";
  const fInfo = chatFileB64 ? { b64: chatFileB64, name: chatFileName, mime: chatFileMime } : null;
  chatFileB64 = null;
  stopTyping();
  appendMsg("user", text || (fInfo ? "[файл] " + fInfo.name : ""), "", fInfo);
  const botDiv = appendMsg("bot", "");
  botDiv.innerHTML = '<div class="typing-dots"><span></span><span></span><span></span></div>';
  const payload = {
    message: text,
    file_b64: fInfo ? fInfo.b64 : "",
    file_name: fInfo ? fInfo.name : "",
    file_mime: fInfo ? fInfo.mime : ""
  };
  if (fInfo && fInfo.mime.startsWith("image/")) {
    payload.image_b64 = fInfo.b64;
    payload.image_mime = fInfo.mime;
  }
  try {
    const res = await fetch("/api/miniapp/chat_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Telegram-Init-Data": initData },
      body: JSON.stringify(payload)
    });
    if (!res.ok || !res.body) throw new Error(await res.text().catch(() => "") || ("HTTP " + res.status));
    const reader = res.body.getReader(), dec = new TextDecoder("utf-8");
    let buf = "", full = "", meta = "", imageOut = null, first = true;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) !== -1) {
        const raw = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of raw.split("\n")) {
          if (!line.startsWith("data:")) continue;
          let ev; try { ev = JSON.parse(line.slice(5).trim()); } catch { continue; }
          if (ev.type === "chunk") {
            if (first && ev.text) { first = false; botDiv.innerHTML = ""; }
            full += ev.text || "";
            typingState.target = full;
            if (!typingTimer) startTyping(botDiv, full);
          } else if (ev.type === "image") imageOut = ev.image_b64;
          else if (ev.type === "done") meta = ev.meta || "";
          else if (ev.type === "error") throw new Error(ev.error || "ошибка");
        }
      }
    }
    stopTyping();
    typingState.shown = full;
    let htmlOut = mdLite(full || "…");
    if (imageOut) htmlOut += `<img src="data:image/jpeg;base64,${imageOut}">`;
    htmlOut += `<div class="msg-meta"><span>${esc(meta)}</span><button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>`;
    botDiv.innerHTML = htmlOut;
  } catch (e) {
    stopTyping();
    botDiv.innerHTML = '<span class="err-txt">Ошибка: ' + esc(e.message) + '</span>';
  }
}

function copyMsg(btn) {
  try {
    const box = btn.closest(".msg");
    navigator.clipboard.writeText(box ? box.innerText.replace(/\nкопировать$/, "") : "");
    toast("Скопировано");
  } catch (e) {}
}

async function loadChatHistory(silent) {
  try {
    const r = await api("/api/miniapp/history");
    activeTopicId = r.active_topic || null;
    topicsCache = r.topics || [];
    renderChatTopics(topicsCache, activeTopicId);
    const list = document.getElementById("chat-list");
    if (!silent) {
      list.innerHTML = "";
      const msgs = r.messages || [];
      if (!msgs.length) list.innerHTML = '<div class="card muted" style="text-align:center">Напиши первое сообщение — история сохранится.</div>';
      else msgs.forEach(m => appendMsg(m.role === "user" ? "user" : "bot", m.content || ""));
    }
  } catch (e) {}
}

function renderChatTopics(topics, activeId) {
  const bar = document.getElementById("chat-topics");
  if (!bar) return;
  if (!topics || !topics.length) { bar.innerHTML = ""; return; }
  bar.innerHTML = topics.slice(0, 12).map(t =>
    `<div class="chip ${t.id === activeId ? "active" : ""}" onclick="switchTopicFromChat('${esc(t.id)}')">${svgIcon("brain", "ico-sm")}${esc((t.title || "Тема").slice(0, 22))}</div>`
  ).join("") + `<div class="chip" onclick="createTopicFromChat()">${svgIcon("bolt", "ico-sm")}Новая</div>`;
}

async function switchTopicFromChat(tid) { try { await api("/api/miniapp/topic_switch", { tid }); await loadChatHistory(); toast("Тема загружена"); } catch (e) { toast(e.message); } }
async function createTopicFromChat() { try { await api("/api/miniapp/topic_new"); await loadChatHistory(); toast("Новая тема"); } catch (e) { toast(e.message); } }

async function loadTopics() {
  const root = document.getElementById("topics-root");
  try {
    const r = await api("/api/miniapp/topics"), items = r.topics || [];
    if (!items.length) { root.innerHTML = '<div class="muted">Тем пока нет.</div>'; return; }
    root.innerHTML = items.map(t =>
      `<div class="list-item"><b>${t.active ? "• " : ""}${esc(t.title)}</b> · ${t.count} сообщ.<div class="row-btns"><button class="ok sm" onclick="openTopicAndChat('${esc(t.id)}')">Открыть</button><button class="danger sm" onclick="topicDel('${esc(t.id)}')">Удалить</button></div></div>`
    ).join("");
  } catch (e) { root.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}

async function openTopicAndChat(tid) { try { await api("/api/miniapp/topic_switch", { tid }); switchTab("chat"); } catch (e) {} }
async function topicDel(tid) { try { await api("/api/miniapp/topic_del", { tid }); loadTopics(); } catch (e) {} }

/* ONLINE MODAL */
window.openOnlineModal = async function() {
  const modal = document.getElementById("online-modal");
  const box = document.getElementById("online-modal-body");
  box.innerHTML = '<div class="modal-head"><span style="display:flex;align-items:center;gap:8px">' + svgIcon("users", "ico-lg") + 'Кто сейчас в сети</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="skeleton"></div><div class="skeleton"></div>';
  modal.classList.add("show");
  try {
    const r = await api("/api/miniapp/online_users", {});
    const list = r.online_users || [];
    window.__onlineUsers = list;
    box.innerHTML = `<div class="modal-head">
      <span style="display:flex;align-items:center;gap:8px">${svgIcon("users", "ico-lg")}Кто сейчас в сети (${list.length})</span>
      <button class="modal-close" onclick="closeModals()">Закрыть</button>
    </div>
    <input id="online-search" placeholder="Поиск по имени, @username или ID..." oninput="filterOnlineUsers()" style="margin-bottom:10px">
    <div id="online-users-list">${renderOnlineList(list)}</div>`;
  } catch (e) {
    box.innerHTML = '<div class="modal-head"><span>Ошибка</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="err-txt">' + esc(e.message) + '</div>';
  }
};

function renderOnlineList(users) {
  if (!users || !users.length) return '<div class="card muted" style="text-align:center">Сейчас никого нет в сети</div>';
  return users.map(u => {
    const initial = String(u.name || "U").trim().charAt(0).toUpperCase() || "U";
    const rk = stripEmoji(u.rank || getRankName(u.level || 1));
    return `<div class="online-item" data-search="${esc(((u.name || "") + " " + (u.username || "") + " " + u.uid).toLowerCase())}" onclick="openUserProfileModal(${u.uid})">
      <div class="avatar">${esc(initial)}<span class="online-dot"></span></div>
      <div style="flex:1;min-width:0">
        <div style="font-weight:800;font-size:14px">${esc(u.name || ("ID " + u.uid))}</div>
        <div class="muted">${u.username ? "@" + esc(u.username) : ("ID " + u.uid)}</div>
        <div style="margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;align-items:center">
          <span class="badge free">${svgIcon(rankIcon(u.level || 1), "ico-sm")}Lv.${u.level || 1} · ${esc(rk)}</span>
          ${renderBadges(u.badges)}
        </div>
      </div>
      <div class="muted" style="text-align:right;font-size:11px">онлайн</div>
    </div>`;
  }).join("");
}

function filterOnlineUsers() {
  const q = (document.getElementById("online-search").value || "").toLowerCase().trim();
  document.querySelectorAll("#online-users-list .online-item").forEach(el => {
    el.style.display = (!q || (el.dataset.search || "").includes(q)) ? "" : "none";
  });
}

function getRankName(level) {
  if (level >= 15) return "Легенда Доброго";
  if (level >= 10) return "Босс";
  if (level >= 7) return "Авторитет";
  if (level >= 5) return "Сисадмин";
  if (level >= 3) return "Гопник";
  return "Новичок";
}

/* GLOBAL CHAT */
async function loadGlobalChat(forceScroll) {
  const list = document.getElementById("global-list");
  if (!list) return;
  try {
    const r = await api("/api/miniapp/global_chat", { action: "list" });
    const msgs = r.messages || [];
    if (!forceScroll && msgs.length === globalLastCount) return;
    globalLastCount = msgs.length;
    const myUid = currentProfile ? currentProfile.uid : 0;
    const canMod = currentProfile && (currentProfile.is_admin || currentProfile.is_mod);
    if (!msgs.length) {
      list.innerHTML = '<div class="card muted" style="text-align:center">Пока никто ничего не написал. Будь первым!</div>';
      return;
    }
    list.innerHTML = msgs.map(m => {
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      const lv = m.level || 1;
      const rk = stripEmoji(m.rank || getRankName(lv));
      const initial = String(m.name || "U").trim().charAt(0).toUpperCase() || "U";
      const badges = [];
      if (m.is_admin) badges.push(`<span class="badge owner">${svgIcon("crown", "ico-sm")}Создатель</span>`);
      else if (m.is_mod) badges.push(`<span class="badge mod">${svgIcon("shield", "ico-sm")}Модер</span>`);
      if (m.vip) badges.push(`<span class="badge vip">${svgIcon("gem", "ico-sm")}VIP</span>`);
      if (m.muted) badges.push(`<span class="badge warn">${svgIcon("mute", "ico-sm")}Мут</span>`);
      if (m.banned) badges.push(`<span class="badge ban">${svgIcon("ban", "ico-sm")}Бан</span>`);
      if ((m.warns || 0) > 0) badges.push(`<span class="badge warn">${svgIcon("alert", "ico-sm")}Варны: ${m.warns}</span>`);

      let modBar = "";
      if (canMod && m.uid !== myUid) {
        modBar = `<div class="mod-bar">
          <button class="sm" onclick="event.stopPropagation();openUserProfileModal(${m.uid})">${svgIcon("user", "ico-sm")}Профиль и темы</button>
          ${m.muted
            ? `<button class="ok sm" onclick="event.stopPropagation();quickMod(${m.uid},'unmute')">${svgIcon("volume-on", "ico-sm")}Размут</button>`
            : `<button class="sm" onclick="event.stopPropagation();quickMod(${m.uid},'mute')">${svgIcon("mute", "ico-sm")}Мут</button>`}
          <button class="sm" onclick="event.stopPropagation();quickMod(${m.uid},'warn')">${svgIcon("alert", "ico-sm")}Варн</button>
          ${(m.warns || 0) > 0 ? `<button class="sm" onclick="event.stopPropagation();quickMod(${m.uid},'clear_warns')">${svgIcon("check", "ico-sm")}Снять варны</button>` : ""}
          ${m.banned
            ? `<button class="ok sm" onclick="event.stopPropagation();quickMod(${m.uid},'unban')">${svgIcon("unlock", "ico-sm")}Разбан</button>`
            : `<button class="danger sm" onclick="event.stopPropagation();quickMod(${m.uid},'ban')">${svgIcon("ban", "ico-sm")}Бан</button>`}
        </div>`;
      }
      return `<div class="g-msg ${isMe ? "me" : ""}">
        <div class="g-head" onclick="openUserProfileModal(${m.uid})">
          <div class="g-user">
            <div class="avatar">${esc(initial)}<span class="online-dot"></span></div>
            <div class="g-name">${esc(m.name || ("ID " + m.uid))}
              <span class="badge free">${svgIcon(rankIcon(lv), "ico-sm")}Ур.${lv} ${esc(rk)}</span> ${badges.join(" ")}
            </div>
          </div>
          <div class="g-time">${ts}</div>
        </div>
        <div class="g-text">${esc(m.text || "")}</div>
        ${modBar}
      </div>`;
    }).join("");
    if (forceScroll) {
      const c = document.getElementById("content");
      c.scrollTop = c.scrollHeight;
    }
  } catch (e) {
    if (forceScroll) list.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}

async function sendGlobalChat() {
  const input = document.getElementById("global-input"), text = (input.value || "").trim();
  if (!text) return;
  input.value = "";
  try {
    await api("/api/miniapp/global_chat", { action: "send", text });
    await loadGlobalChat(true);
  } catch (e) { toast(e.message); }
}

/* PICS */
async function genPicture() {
  const prompt = (document.getElementById("pic-prompt").value || "").trim();
  if (!prompt) return toast("Напиши промпт");
  const st = document.getElementById("pic-status"), out = document.getElementById("pic-result");
  st.textContent = "Рисую…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/generate_image", { prompt });
    st.textContent = (r.provider || "AI") + " · " + Number(r.elapsed || 0).toFixed(1) + "с";
    out.innerHTML = `<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,${r.image_b64}">`;
  } catch (e) { st.textContent = ""; out.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}

let editFileB64 = null;
function onEditFile(e) {
  const f = e.target.files && e.target.files[0]; if (!f) return;
  const rd = new FileReader();
  rd.onload = () => { editFileB64 = String(rd.result || "").split(",")[1] || ""; toast("Фото выбрано"); };
  rd.readAsDataURL(f);
}
async function editPhoto() {
  if (!editFileB64) return toast("Выбери фото");
  const instruction = (document.getElementById("edit-instruction").value || "").trim();
  if (!instruction) return toast("Напиши, что изменить");
  const st = document.getElementById("edit-status"), out = document.getElementById("edit-result");
  st.textContent = "Обрабатываю…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/edit_photo", { image_b64: editFileB64, instruction });
    st.textContent = (r.provider || "AI") + " · " + Number(r.elapsed || 0).toFixed(1) + "с";
    out.innerHTML = `<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,${r.image_b64}">`;
  } catch (e) { st.textContent = ""; out.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}
async function loadMyImages() {
  const root = document.getElementById("my-images");
  root.innerHTML = '<div class="skeleton"></div>';
  try {
    const r = await api("/api/miniapp/my_images"), items = r.images || [];
    root.innerHTML = items.length ? items.map(p => `<div class="list-item">${esc(p)}</div>`).join("") : '<div class="muted">Пусто</div>';
  } catch (e) { root.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}

/* PROFILE */
function renderProfile(p) {
  const root = document.getElementById("profile-root");
  const initial = (p.name || "Д").charAt(0).toUpperCase();
  const badgesHtml = renderBadges(p.badges);
  const vipDate = p.vip && p.premium_until ? " до " + esc(String(p.premium_until).slice(0, 16)) : "";
  root.innerHTML = `
    <div class="card flex" style="align-items:center;gap:12px">
      <div class="avatar" style="width:54px;height:54px;font-size:22px;flex:0 0 54px">${esc(initial)}</div>
      <div style="flex:1;min-width:0">
        <div style="font-weight:900;font-size:16px">${esc(p.name)}</div>
        <div class="muted">${p.username ? "@" + esc(p.username) : "ID " + p.uid}</div>
        <div style="margin-top:5px;display:flex;flex-wrap:wrap;gap:4px">${badgesHtml}</div>
        ${p.vip ? `<div class="ok-txt" style="margin-top:4px">VIP${vipDate}</div>` : ""}
      </div>
    </div>
    <div class="card"><div class="card-title">${svgIcon("trophy")}Ранг и XP</div>
      <div style="font-size:18px;font-weight:900;display:flex;align-items:center;gap:8px">${svgIcon(rankIcon(p.level || 1), "ico-lg")}${esc(stripEmoji(p.rank))}</div>
      <div class="bar-wrap"><div class="bar-fill" style="width:${p.xp_pct}%"></div></div>
      <div class="row"><span>Ур. ${p.level} · ${p.xp_prog}/${p.xp_need} XP</span><span>до ${p.level + 1}: ${p.xp_next} XP</span></div>
    </div>
    <div class="card"><div class="card-title">${svgIcon("bolt")}Активность</div><div class="grid2">
      <div class="stat"><div class="stat-label">${svgIcon("bolt", "ico-sm")}Осталось</div><div class="stat-val">${p.requests_total}</div><div class="stat-sub">дн: ${p.requests_daily} · доп: ${p.requests_extra}</div></div>
      <div class="stat"><div class="stat-label">${svgIcon("chat", "ico-sm")}Сегодня</div><div class="stat-val">${p.used_today}/${p.limit_val}</div></div>
      <div class="stat"><div class="stat-label">${svgIcon("fire", "ico-sm")}Стрик</div><div class="stat-val">${p.streak}</div></div>
      <div class="stat"><div class="stat-label">${svgIcon("users", "ico-sm")}Рефералы</div><div class="stat-val">${p.referrals}</div></div>
    </div>
    <button class="gold" style="width:100%;margin-top:10px" onclick="spinWheel()">${svgIcon("gift")}Крутить рулетку</button>
    <button class="primary" style="width:100%;margin-top:8px" onclick="openShopModal()">${svgIcon("cart")}Магазин VIP / Запросов</button></div>
    <div class="card"><div class="card-title">${svgIcon("cart")}Промокод</div>
      <input id="promo-code" placeholder="Введи промокод">
      <button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">${svgIcon("check")}Активировать</button>
      <div id="promo-res" class="muted" style="margin-top:6px"></div>
    </div>
    <div class="card"><div class="card-title">${svgIcon("users")}Реф-ссылка</div>
      <div class="muted" style="word-break:break-all">${esc(p.ref_link)}</div>
    </div>`;
}

async function loadProfile() {
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    renderProfile(r.profile);
    const pill = document.getElementById("status-pill");
    if (pill) {
      const mainBadge = (r.profile.badges || [])[0];
      const icon = r.profile.is_admin ? "crown" : (r.profile.is_mod ? "shield" : "user");
      pill.className = "pill" + (r.profile.is_admin ? " owner" : "");
      pill.innerHTML = svgIcon(icon, "ico-sm") + "<span>" + esc(stripEmoji(mainBadge ? mainBadge.text : "Участник")) + "</span>";
    }
    const vipPill = document.getElementById("vip-pill");
    if (vipPill) vipPill.style.display = r.profile.vip ? "inline-flex" : "none";
    document.getElementById("nav-admin").style.display = r.profile.is_admin ? "flex" : "none";
    document.getElementById("nav-mod").style.display = r.profile.is_mod ? "flex" : "none";
    const oc = document.getElementById("online-count");
    if (oc) oc.textContent = String(r.online || (r.online_users || []).length || 0);
    renderSettings();
  } catch (e) {
    document.getElementById("profile-root").innerHTML = '<div class="card err-txt">' + esc(e.message) + '</div>';
  }
}

async function spinWheel() {
  try {
    const r = await api("/api/miniapp/spin");
    if (r.bonus === -1) toast("Сегодня уже крутил");
    else { burstSparks(); toast("+" + r.bonus + " запросов!"); }
    loadProfile();
  } catch (e) { toast(e.message); }
}
async function applyPromo() {
  const code = (document.getElementById("promo-code").value || "").trim();
  if (!code) return toast("Введи код");
  const res = document.getElementById("promo-res");
  res.textContent = "Проверяю...";
  try {
    const r = await api("/api/miniapp/promo", { code });
    res.textContent = r.message || "Промокод активирован!";
    burstSparks();
    loadProfile();
  } catch (e) { res.textContent = "Ошибка: " + e.message; }
}

/* SETTINGS */
function renderSettings() {
  const root = document.getElementById("settings-root");
  if (!root || !currentProfile) return;
  const p = currentProfile;
  root.innerHTML = `<div class="card"><div class="card-title">${svgIcon("settings")}Настройки общения</div>
    <div class="list-item flex" style="justify-content:space-between;align-items:center">
      <div><b>Голосовые ответы</b><div class="muted">Озвучивать ответы бота</div></div>
      <div class="switch ${p.voice_reply ? "on" : ""}" onclick="toggleVoice()"></div>
    </div>
    <div class="list-item flex" style="justify-content:space-between;align-items:center">
      <div><b>VIP режим эксперта</b><div class="muted">Подробные ответы без матов</div></div>
      <div class="switch ${p.vip_mode ? "on" : ""}" onclick="toggleVipMode()"></div>
    </div></div>`;
}
async function toggleVoice() { try { await api("/api/miniapp/toggle_voice"); await loadProfile(); toast("Голос переключён"); } catch (e) { toast(e.message); } }
async function toggleVipMode() { try { await api("/api/miniapp/toggle_vipmode"); await loadProfile(); toast("VIP-режим переключён"); } catch (e) { toast(e.message); } }

/* SHOP MODAL */
window.openShopModal = function() {
  const box = document.getElementById("shop-modal-body");
  const shop = document.getElementById("shop-modal");
  if (!box || !shop) return;
  const isAdmin = currentProfile && currentProfile.is_admin;
  box.innerHTML = `
    <div class="modal-head">
      <span style="display:flex;align-items:center;gap:8px">${svgIcon("cart", "ico-lg")}Магазин</span>
      <button class="modal-close" onclick="closeModals()">Закрыть</button>
    </div>
    <div class="card-title">${svgIcon("gem")}VIP пропуск</div>
    <div class="grid2" style="margin-bottom:12px">
      <div class="shop-card vip">
        <div style="font-weight:900;font-size:15px;display:flex;align-items:center;gap:6px">${svgIcon("gem", "ico-sm")}VIP 1 день</div>
        <div class="muted">Безлимит · x2 XP · VIP-режим</div>
        <button class="gold sm" onclick="buyShopItem('vip',1)">${svgIcon("gem", "ico-sm")}Купить</button>
      </div>
      <div class="shop-card vip">
        <div style="font-weight:900;font-size:15px;display:flex;align-items:center;gap:6px">${svgIcon("gem", "ico-sm")}VIP 7 дней</div>
        <div class="muted">Безлимит · x2 XP · VIP-режим</div>
        <button class="gold sm" onclick="buyShopItem('vip',7)">${svgIcon("gem", "ico-sm")}Купить</button>
      </div>
      <div class="shop-card vip">
        <div style="font-weight:900;font-size:15px;display:flex;align-items:center;gap:6px">${svgIcon("crown", "ico-sm")}VIP 30 дней</div>
        <div class="muted">Максимальный комфорт</div>
        <button class="gold sm" onclick="buyShopItem('vip',30)">${svgIcon("gem", "ico-sm")}Купить</button>
      </div>
      <div class="shop-card vip">
        <div style="font-weight:900;font-size:15px;display:flex;align-items:center;gap:6px">${svgIcon("crown", "ico-sm")}VIP 365 дней</div>
        <div class="muted">Легендарный статус</div>
        <button class="gold sm" onclick="buyShopItem('vip',365)">${svgIcon("gem", "ico-sm")}Купить</button>
      </div>
    </div>
    <div class="card-title">${svgIcon("bolt")}Доп. запросы навсегда</div>
    <div class="grid3" style="margin-bottom:10px">
      <button class="ok" onclick="buyShopItem('requests',50)">${svgIcon("bolt", "ico-sm")}+50</button>
      <button class="ok" onclick="buyShopItem('requests',100)">${svgIcon("bolt", "ico-sm")}+100</button>
      <button class="ok" onclick="buyShopItem('requests',500)">${svgIcon("bolt", "ico-sm")}+500</button>
    </div>
    <div class="muted">${isAdmin ? "Режим Создателя: начисление сразу" : "Активация происходит моментально после нажатия"}</div>
    <button style="width:100%;margin-top:10px" onclick="window.open('https://t.me/idobrynia','_blank')">${svgIcon("chat")}Написать @idobrynia</button>`;
  shop.classList.add("show");
};

window.buyShopItem = async function(item, value) {
  try {
    const payload = item === "vip" ? { item, days: value } : { item, amount: value };
    const r = await api("/api/miniapp/shop_buy", payload);
    burstSparks();
    toast(r.message || "Покупка активирована!");
    await loadProfile();
  } catch (e) {
    toast("Ошибка: " + e.message);
  }
};

/* MOD ACTIONS */
window.quickMod = async function(uid, action) {
  try {
    const val = action === "mute" ? 60 : 1;
    const r = await api("/api/miniapp/mod_action", { uid, action, value: val });
    toast(r.message || "Выполнено");
    loadGlobalChat(true);
  } catch (e) { toast(e.message); }
};

window.modAction = async function(uid, action, value) {
  try {
    const r = await api("/api/miniapp/mod_action", { uid, action, value });
    toast(r.message || "Готово");
    openUserProfileModal(uid);
    if (document.getElementById("page-global").classList.contains("active")) loadGlobalChat(true);
  } catch (e) { toast(e.message); }
};

/* USER PROFILE + TOPICS MODAL */
window.openUserProfileModal = async function(uid) {
  const box = document.getElementById("user-modal-body");
  const modal = document.getElementById("user-modal");
  if (!box || !modal) return;
  box.innerHTML = '<div class="modal-head"><span>Профиль</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="skeleton"></div><div class="skeleton"></div>';
  modal.classList.add("show");
  try {
    const r = await api("/api/miniapp/user_view", { uid });
    const p = r.profile || {};
    const topics = r.topics || [];
    const canEdit = !!r.can_edit;
    const initial = (p.name || "U").charAt(0).toUpperCase();
    const badges = renderBadges(p.badges);
    const topicsHtml = topics.length
      ? topics.map(t => `<div class="list-item">
          <div class="flex" style="justify-content:space-between;align-items:center">
            <div><b>${svgIcon("brain", "ico-sm")} ${esc(t.title)}</b> <span class="muted">· ${t.count} сообщ.</span></div>
            <button class="ok sm" onclick="viewUserTopic(${uid}, '${esc(t.id)}')">Открыть</button>
          </div>
        </div>`).join("")
      : '<div class="muted">Тем пока нет</div>';

    const editHtml = canEdit ? `
      <div class="card-title" style="margin-top:14px">${svgIcon("shield")}Управление пользователем</div>
      <div class="row-btns">
        <button class="gold sm" onclick="modAction(${uid},'vip',7)">${svgIcon("gem", "ico-sm")}VIP 7д</button>
        <button class="gold sm" onclick="modAction(${uid},'vip',30)">${svgIcon("gem", "ico-sm")}VIP 30д</button>
        <button class="danger sm" onclick="modAction(${uid},'vip',0)">Снять VIP</button>
        <button class="ok sm" onclick="modAction(${uid},'requests',100)">${svgIcon("bolt", "ico-sm")}+100 запр.</button>
        <button class="ok sm" onclick="modAction(${uid},'xp_add',100)">${svgIcon("star", "ico-sm")}+100 XP</button>
        <button class="sm" onclick="modAction(${uid},'reset_limit',0)">Сброс лимита</button>
        <button class="sm" onclick="modAction(${uid},'mute',60)">${svgIcon("mute", "ico-sm")}Мут 1ч</button>
        <button class="ok sm" onclick="modAction(${uid},'unmute',0)">${svgIcon("volume-on", "ico-sm")}Размут</button>
        <button class="sm" onclick="modAction(${uid},'warn',1)">${svgIcon("alert", "ico-sm")}Варн</button>
        <button class="sm" onclick="modAction(${uid},'clear_warns',0)">${svgIcon("check", "ico-sm")}Снять варны</button>
        <button class="danger sm" onclick="modAction(${uid},'ban',1)">${svgIcon("ban", "ico-sm")}Бан</button>
        <button class="ok sm" onclick="modAction(${uid},'unban',0)">${svgIcon("unlock", "ico-sm")}Разбан</button>
      </div>` : "";

    box.innerHTML = `
      <div class="modal-head">
        <span style="display:flex;align-items:center;gap:8px">${svgIcon("user", "ico-lg")}${esc(p.name || ("ID " + uid))} <span class="muted">#${uid}</span></span>
        <button class="modal-close" onclick="closeModals()">Закрыть</button>
      </div>
      <div class="card flex" style="align-items:center;gap:12px">
        <div class="avatar" style="width:48px;height:48px;font-size:20px;flex:0 0 48px">${esc(initial)}</div>
        <div style="flex:1;min-width:0">
          <div style="font-weight:900">${esc(p.name || ("ID " + uid))}</div>
          <div class="muted">${p.username ? "@" + esc(p.username) : ("ID " + uid)}</div>
          <div style="margin-top:5px;display:flex;flex-wrap:wrap;gap:4px">${badges}</div>
        </div>
      </div>
      <div class="card">
        <div style="font-weight:900;display:flex;align-items:center;gap:6px">${svgIcon(rankIcon(p.level || 1), "ico-lg")}${esc(stripEmoji(p.rank || getRankName(p.level || 1)))} · Ур. ${p.level || 1}</div>
        <div class="bar-wrap"><div class="bar-fill" style="width:${p.xp_pct || 0}%"></div></div>
        <div class="row"><span>XP: ${p.xp || 0}</span><span>VIP: ${p.vip ? "да" : "нет"}</span></div>
      </div>
      <div class="grid2">
        <div class="stat"><div class="stat-label">${svgIcon("bolt", "ico-sm")}Запросы</div><div class="stat-val">${p.requests_total || 0}</div></div>
        <div class="stat"><div class="stat-label">${svgIcon("users", "ico-sm")}Рефералы</div><div class="stat-val">${p.referrals || 0}</div></div>
        <div class="stat"><div class="stat-label">${svgIcon("fire", "ico-sm")}Стрик</div><div class="stat-val">${p.streak || 0}</div></div>
        <div class="stat"><div class="stat-label">${svgIcon("alert", "ico-sm")}Варны</div><div class="stat-val">${p.warns || 0}</div></div>
      </div>
      ${editHtml}
      <div class="card-title" style="margin-top:14px">${svgIcon("brain")}Темы пользователя</div>
      <div id="user-topics-box">${topicsHtml}</div>
      <div id="user-topic-reader" style="margin-top:10px"></div>`;
  } catch (e) {
    box.innerHTML = '<div class="modal-head"><span>Ошибка</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="err-txt">' + esc(e.message) + '</div>';
  }
};

window.viewUserTopic = async function(uid, tid) {
  const reader = document.getElementById("user-topic-reader");
  if (!reader) return;
  reader.innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
  try {
    const r = await api("/api/miniapp/user_topic_messages", { uid, tid });
    const msgs = r.messages || [];
    reader.innerHTML = `<div class="card-title">${svgIcon("chat")}Сообщения темы</div>` + (
      msgs.length
        ? `<div class="chat-list">${msgs.map(m => `<div class="msg ${m.role === "user" ? "user" : "bot"}">${mdLite(m.content || "")}</div>`).join("")}</div>`
        : '<div class="muted">В этой теме пока пусто</div>'
    );
    reader.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (e) {
    reader.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>';
  }
};

/* ADMIN & MOD */
async function loadAdmin() {
  const root = document.getElementById("admin-root");
  if (!root) return;
  try {
    const r = await api("/api/miniapp/admin/overview");
    const users = r.users || [];
    root.innerHTML = `<div class="card">
      <div class="card-title">${svgIcon("crown")}Панель Создателя</div>
      <div class="grid2" style="margin-bottom:10px">
        <div class="stat"><div class="stat-label">${svgIcon("users", "ico-sm")}Всего юзеров</div><div class="stat-val">${r.total_users || users.length || 0}</div></div>
        <div class="stat"><div class="stat-label">${svgIcon("globe", "ico-sm")}Онлайн</div><div class="stat-val">${r.online || 0}</div></div>
      </div>
      <input id="admin-search" placeholder="Поиск по ID или имени..." oninput="filterAdminUsers()" style="margin-bottom:8px">
      <div id="admin-users-list">${renderAdminUsers(users)}</div>
    </div>`;
  } catch (e) {
    root.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}

function renderAdminUsers(users) {
  if (!users || !users.length) return '<div class="muted">Пользователей пока нет</div>';
  return users.map(u => `<div class="list-item admin-user" data-search="${esc(((u.uid || "") + " " + (u.name || "") + " " + (u.username || "")).toLowerCase())}">
    <div class="flex" style="justify-content:space-between">
      <div>
        <b>${esc(u.name || ("ID " + u.uid))}</b> <span class="muted">#${u.uid}</span>
        ${u.vip ? '<span class="badge vip">VIP</span>' : ""}
        ${u.banned ? '<span class="badge ban">Бан</span>' : ""}
        ${u.muted ? '<span class="badge warn">Мут</span>' : ""}
      </div>
      <div class="muted">Ур.${u.level || 1}</div>
    </div>
    <div class="row-btns">
      <button class="sm" onclick="openUserProfileModal(${u.uid})">${svgIcon("user", "ico-sm")}Профиль и темы</button>
      <button class="gold sm" onclick="modAction(${u.uid},'vip',7)">VIP 7д</button>
      <button class="ok sm" onclick="modAction(${u.uid},'requests',100)">+100 запр.</button>
      ${u.muted ? `<button class="ok sm" onclick="modAction(${u.uid},'unmute',0)">Размут</button>` : `<button class="sm" onclick="modAction(${u.uid},'mute',60)">Мут</button>`}
      ${u.banned ? `<button class="ok sm" onclick="modAction(${u.uid},'unban',0)">Разбан</button>` : `<button class="danger sm" onclick="modAction(${u.uid},'ban',1)">Бан</button>`}
      <button class="sm" onclick="modAction(${u.uid},'reset_limit',0)">Сброс лимита</button>
    </div>
  </div>`).join("");
}

function filterAdminUsers() {
  const q = (document.getElementById("admin-search").value || "").toLowerCase().trim();
  document.querySelectorAll(".admin-user").forEach(el => {
    el.style.display = (!q || (el.dataset.search || "").includes(q)) ? "" : "none";
  });
}

async function loadMod() {
  const root = document.getElementById("mod-root");
  root.innerHTML = `<div class="card">
    <div class="card-title">${svgIcon("shield")}Модерация</div>
    <div class="muted">Открой Глобальный чат или список онлайн-пользователей, чтобы управлять юзерами и смотреть их темы.</div>
    <button class="primary" style="width:100%;margin-top:10px" onclick="switchTab('global')">${svgIcon("globe")}Перейти в Глобальный чат</button>
    <button style="width:100%;margin-top:8px" onclick="openOnlineModal()">${svgIcon("users")}Кто сейчас в сети</button>
  </div>`;
}

async function startMiniApp() {
  try { await loadProfile(); } catch (e) {}
  try { await loadChatHistory(); } catch (e) {}
}
startMiniApp();
</script>
</body>
</html>"""


def setup_routes(app, bot, mm):
    from aiohttp import web

    @web.middleware
    async def cors_middleware(request, handler):
        method = getattr(request, "method", "")
        if method == "OPTIONS":
            return web.Response(status=204, headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Headers": "Content-Type, X-Telegram-Init-Data",
                "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
            })
        response = await handler(request)
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Telegram-Init-Data"
        response.headers["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
        return response

    if cors_middleware not in app.middlewares:
        app.middlewares.append(cors_middleware)

    def _err(msg, code=400):
        return web.json_response({"ok": False, "error": msg}, status=code, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def _read_body(request):
        if getattr(request, "can_read_body", False):
            try:
                return await request.json()
            except Exception:
                return {}
        return {}

    async def page_app(request):
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def api_telegram_web_app_js(request):
        return web.HTTPFound("https://telegram.org/js/telegram-web-app.js")

    async def api_heartbeat(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        online_list = _online_users_info(mm)
        return web.json_response({
            "ok": True,
            "online": len(online_list),
            "online_users": online_list,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_online_users(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        online_list = _online_users_info(mm)
        return web.json_response({
            "ok": True,
            "online": len(online_list),
            "online_users": online_list,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_profile(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        prof = _build_profile(mm, uid, user)
        onl = _online_users_info(mm)
        prof["online"] = len(onl)
        try:
            econ = mm.get_economy() or {}
        except Exception:
            econ = {}
        return web.json_response({
            "ok": True,
            "profile": prof,
            "online": len(onl),
            "online_users": onl,
            "economy": econ,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_history(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        topics = _list_user_topics(mm, uid)
        active_tid = None
        for t in topics:
            if t.get("active"):
                active_tid = t.get("id")
                break
        if not active_tid and topics:
            active_tid = topics[0].get("id")
            try:
                if hasattr(mm, "set_active_topic"):
                    mm.set_active_topic(uid, active_tid)
                for t in topics:
                    t["active"] = (t.get("id") == active_tid)
            except Exception:
                pass
        msgs = _normalize_topic_messages(mm, uid, active_tid)
        return web.json_response({
            "ok": True,
            "active_topic": active_tid,
            "topics": topics,
            "messages": msgs,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_topics(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(body.get("uid") or user["id"])
        topics = _list_user_topics(mm, uid)
        return web.json_response({"ok": True, "topics": topics}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_topic_switch(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        tid = body.get("tid")
        if tid and hasattr(mm, "set_active_topic"):
            try:
                mm.set_active_topic(uid, tid)
            except Exception:
                pass
        return web.json_response({"ok": True})

    async def api_topic_new(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        if hasattr(mm, "create_topic"):
            try:
                mm.create_topic(uid, "Новая тема")
            except Exception:
                pass
        return web.json_response({"ok": True})

    async def api_topic_del(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        tid = body.get("tid")
        if tid and hasattr(mm, "delete_topic"):
            try:
                mm.delete_topic(uid, tid)
            except Exception:
                pass
        return web.json_response({"ok": True})

    async def api_global_chat(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        action = str(body.get("action", "list"))
        try:
            msgs = mm.get_setting("global_chat_messages", []) or []
            if not isinstance(msgs, list):
                msgs = []
        except Exception:
            msgs = []

        if action == "send":
            text = str(body.get("text", "")).strip()
            if not text:
                return _err("Пустое сообщение")
            if len(text) > 600:
                text = text[:600]
            prof = _build_profile(mm, uid, user)
            if prof.get("banned"):
                return _err("Вы забанены")
            if prof.get("muted"):
                return _err("Вы в муте")
            rec = {
                "id": str(int(time.time() * 1000)),
                "uid": uid,
                "name": prof["name"],
                "username": prof["username"],
                "text": text,
                "ts": time.time(),
            }
            msgs.append(rec)
            if len(msgs) > 200:
                msgs = msgs[-200:]
            try:
                mm.set_setting("global_chat_messages", msgs)
            except Exception:
                pass
            return web.json_response({"ok": True, "message": "Отправлено"}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

        out = [_enrich_global_msg(mm, m) for m in msgs if isinstance(m, dict)]
        return web.json_response({
            "ok": True,
            "messages": out,
            "online": len(_online_users_info(mm)),
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_shop_buy(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        item = str(body.get("item", ""))
        try:
            if item == "vip":
                days = int(body.get("days", 7) or 7)
                _set_premium(mm, uid, days)
                msg = f"VIP на {days} дн. активирован!"
            elif item == "requests":
                amount = int(body.get("amount", 50) or 50)
                _add_extra_requests(mm, uid, amount)
                msg = f"+{amount} запросов начислено!"
            else:
                return _err("Неизвестный товар")
            try:
                if hasattr(mm, "admin_log"):
                    mm.admin_log(f"Shop buy: {item} {body} (by {uid})")
            except Exception:
                pass
            return web.json_response({"ok": True, "message": msg}, dumps=lambda x: json.dumps(x, ensure_ascii=False))
        except Exception as e:
            return _err(str(e), 500)

    async def api_mod_action(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        if not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _err("Недостаточно прав", 403)
        target = int(body.get("uid", 0) or 0)
        action = str(body.get("action", ""))
        value = body.get("value", 0)
        if not target:
            return _err("Не выбран пользователь")
        try:
            d = _safe_user_dict(mm, target)
            msg = "Готово"
            if action == "ban":
                if hasattr(mm, "ban_user"):
                    mm.ban_user(target, "модерация")
                else:
                    d["banned"] = True
                    _save_user_dict(mm, target, d)
                msg = "Забанен"
            elif action == "unban":
                if hasattr(mm, "unban_user"):
                    mm.unban_user(target)
                else:
                    d["banned"] = False
                    _save_user_dict(mm, target, d)
                msg = "Разбанен"
            elif action == "mute":
                mins = int(value or 60)
                if hasattr(mm, "mute_user"):
                    mm.mute_user(target, mins)
                else:
                    d["muted_until"] = time.time() + mins * 60
                    _save_user_dict(mm, target, d)
                msg = f"Мут на {mins} мин"
            elif action == "unmute":
                if hasattr(mm, "unmute_user"):
                    mm.unmute_user(target)
                else:
                    d["muted_until"] = None
                    _save_user_dict(mm, target, d)
                msg = "Мут снят"
            elif action == "warn":
                d["warns"] = int(d.get("warns", 0) or 0) + int(value or 1)
                _save_user_dict(mm, target, d)
                msg = "Варн выдан"
            elif action == "clear_warns":
                d["warns"] = 0
                _save_user_dict(mm, target, d)
                msg = "Варны сняты"
            elif action == "vip":
                days = int(value or 7)
                _set_premium(mm, target, days)
                msg = f"VIP на {days} дн." if days > 0 else "VIP снят"
            elif action == "requests":
                amt = int(value or 100)
                _add_extra_requests(mm, target, amt)
                msg = f"+{amt} запросов"
            elif action == "xp_add":
                amt = int(value or 100)
                _add_xp(mm, target, amt)
                msg = f"+{amt} XP"
            elif action == "reset_limit":
                if hasattr(mm, "reset_limits"):
                    mm.reset_limits(target)
                else:
                    d["daily_requests"] = 0
                    _save_user_dict(mm, target, d)
                msg = "Лимит сброшен"
            elif action == "del_msg":
                msgs = mm.get_setting("global_chat_messages", []) or []
                mid = str(body.get("msg_id", "") or "")
                msgs = [m for m in msgs if str(m.get("id", "")) != mid]
                mm.set_setting("global_chat_messages", msgs)
                msg = "Удалено"
            elif action == "wipe":
                msgs = mm.get_setting("global_chat_messages", []) or []
                msgs = [m for m in msgs if int(m.get("uid", 0) or 0) != target]
                mm.set_setting("global_chat_messages", msgs)
                msg = "Сообщения удалены"
            else:
                return _err("Неизвестное действие")
            return web.json_response({"ok": True, "message": msg}, dumps=lambda x: json.dumps(x, ensure_ascii=False))
        except Exception as e:
            return _err(str(e), 500)

    async def api_user_view(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        target = int(body.get("uid", 0) or 0)
        if not target:
            return _err("Не указан uid")
        u_obj = _safe_user_dict(mm, target)
        prof = _build_profile(mm, target, {"first_name": u_obj.get("name", ""), "username": u_obj.get("username", "")})
        topics = _list_user_topics(mm, target)
        can_edit = bool(uid == ADMIN_ID or _is_moderator(mm, uid))
        return web.json_response({
            "ok": True,
            "profile": prof,
            "topics": topics,
            "can_edit": can_edit,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_user_topic_messages(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        target = int(body.get("uid", 0) or 0)
        tid = body.get("tid")
        msgs = _normalize_topic_messages(mm, target, tid)
        return web.json_response({"ok": True, "messages": msgs}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_admin_overview(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not _is_admin(user):
            return _err("Только создатель", 403)
        users = _collect_all_users(mm)
        online = _online_users_info(mm)
        return web.json_response({
            "ok": True,
            "total_users": len(users),
            "online": len(online),
            "users": users,
            "online_users": online,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_chat_stream(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        message = str(body.get("message", "") or "")
        image_b64 = body.get("image_b64") or ""
        file_b64 = body.get("file_b64") or ""
        file_name = str(body.get("file_name") or "")
        reply_text = ""
        try:
            if hasattr(mm, "generate_ai_reply"):
                reply_text = str(mm.generate_ai_reply(uid, message, image_b64=image_b64, file_b64=file_b64, file_name=file_name))
            elif hasattr(mm, "ask_ai"):
                reply_text = str(mm.ask_ai(uid, message))
            elif hasattr(mm, "process_message"):
                reply_text = str(mm.process_message(uid, message))
        except Exception as e:
            reply_text = f"Ошибка генерации: {e}"
        if not reply_text:
            if file_name and not message:
                reply_text = f"Файл «{file_name}» получен и обработан."
            else:
                reply_text = f"Сообщение получено: {message}" if message else "Готово."
        resp = web.StreamResponse(status=200, headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })
        await resp.prepare(request)
        chunk_size = 28
        for i in range(0, len(reply_text), chunk_size):
            part = reply_text[i:i + chunk_size]
            payload = json.dumps({"type": "chunk", "text": part}, ensure_ascii=False)
            await resp.write(f"data: {payload}\n\n".encode("utf-8"))
            await asyncio.sleep(0.015)
        done_payload = json.dumps({"type": "done", "meta": "Добрый Дон"}, ensure_ascii=False)
        await resp.write(f"data: {done_payload}\n\n".encode("utf-8"))
        await resp.write_eof()
        return resp

    async def api_generate_image(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        prompt = str(body.get("prompt", "") or "").strip()
        if not prompt:
            return _err("Пустой промпт")
        _touch_online(mm, uid)
        try:
            t0 = time.time()
            if hasattr(mm, "generate_image"):
                res = mm.generate_image(uid, prompt)
                if isinstance(res, dict) and res.get("image_b64"):
                    res.setdefault("provider", "AI")
                    res.setdefault("elapsed", time.time() - t0)
                    return web.json_response({"ok": True, **res}, dumps=lambda x: json.dumps(x, ensure_ascii=False))
        except Exception as e:
            return _err(str(e), 500)
        return _err("Генератор изображений недоступен", 503)

    async def api_edit_photo(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        image_b64 = body.get("image_b64") or ""
        instruction = str(body.get("instruction", "") or "").strip()
        if not image_b64 or not instruction:
            return _err("Нужны фото и инструкция")
        _touch_online(mm, uid)
        try:
            t0 = time.time()
            if hasattr(mm, "edit_photo"):
                res = mm.edit_photo(uid, image_b64, instruction)
                if isinstance(res, dict) and res.get("image_b64"):
                    res.setdefault("provider", "AI")
                    res.setdefault("elapsed", time.time() - t0)
                    return web.json_response({"ok": True, **res}, dumps=lambda x: json.dumps(x, ensure_ascii=False))
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({
            "ok": True,
            "provider": "fallback",
            "elapsed": 0.1,
            "image_b64": image_b64,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_my_images(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        items = []
        try:
            if hasattr(mm, "get_user_images"):
                items = mm.get_user_images(uid) or []
            else:
                d = _safe_user_dict(mm, uid)
                items = d.get("images") or []
        except Exception:
            items = []
        return web.json_response({"ok": True, "images": items}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_spin(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        today = time.strftime("%Y-%m-%d")
        d = _safe_user_dict(mm, uid)
        if d.get("last_spin") == today:
            return web.json_response({"ok": True, "bonus": -1}, dumps=lambda x: json.dumps(x, ensure_ascii=False))
        bonus = 10 + (uid % 15)
        d["last_spin"] = today
        d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + bonus
        _save_user_dict(mm, uid, d)
        return web.json_response({"ok": True, "bonus": bonus}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_promo(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация", 401)
        uid = int(user["id"])
        code = str(body.get("code", "")).strip().upper()
        if not code:
            return _err("Пустой промокод")
        if hasattr(mm, "activate_promo"):
            try:
                res = mm.activate_promo(uid, code)
                if isinstance(res, dict):
                    return web.json_response({"ok": True, **res}, dumps=lambda x: json.dumps(x, ensure_ascii=False))
            except Exception as e:
                return _err(str(e), 400)
        d = _safe_user_dict(mm, uid)
        used = d.get("used_promos") or []
        if code in used:
            return _err("Промокод уже использован")
        used.append(code)
        d["used_promos"] = used
        d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + 25
        _save_user_dict(mm, uid, d)
        return web.json_response({"ok": True, "message": "Промокод активирован: +25 запросов!"}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_toggle_voice(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        us = {}
        try:
            us = mm.get_user_settings(uid) or {}
        except Exception:
            us = {}
        us["voice_reply"] = not bool(us.get("voice_reply"))
        if hasattr(mm, "set_user_settings"):
            try:
                mm.set_user_settings(uid, us)
            except Exception:
                pass
        return web.json_response({"ok": True, "voice_reply": us["voice_reply"]})

    async def api_toggle_vipmode(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        us = {}
        try:
            us = mm.get_user_settings(uid) or {}
        except Exception:
            us = {}
        us["vip_mode"] = not bool(us.get("vip_mode"))
        if hasattr(mm, "set_user_settings"):
            try:
                mm.set_user_settings(uid, us)
            except Exception:
                pass
        return web.json_response({"ok": True, "vip_mode": us["vip_mode"]})

    async def api_chat_mod(request):
        body = await _read_body(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        if not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _err("Недостаточно прав", 403)
        target = int(body.get("uid", 0) or 0)
        action = str(body.get("action", ""))
        value = body.get("value", 0)
        if action == "ban":
            if hasattr(mm, "ban_user"):
                mm.ban_user(target, "модерация чата")
            else:
                d = _safe_user_dict(mm, target)
                d["banned"] = True
                _save_user_dict(mm, target, d)
            return web.json_response({"ok": True, "message": "Забанен"})
        elif action == "unban":
            if hasattr(mm, "unban_user"):
                mm.unban_user(target)
            else:
                d = _safe_user_dict(mm, target)
                d["banned"] = False
                _save_user_dict(mm, target, d)
            return web.json_response({"ok": True, "message": "Разбанен"})
        elif action == "mute":
            mins = int(value or 60)
            if hasattr(mm, "mute_user"):
                mm.mute_user(target, mins)
            else:
                d = _safe_user_dict(mm, target)
                d["muted_until"] = time.time() + mins * 60
                _save_user_dict(mm, target, d)
            return web.json_response({"ok": True, "message": f"Мут на {mins} мин"})
        elif action == "unmute":
            if hasattr(mm, "unmute_user"):
                mm.unmute_user(target)
            else:
                d = _safe_user_dict(mm, target)
                d["muted_until"] = None
                _save_user_dict(mm, target, d)
            return web.json_response({"ok": True, "message": "Мут снят"})
        return _err("Неизвестное действие")

    routes = [
        ("GET", "/app", page_app),
        ("GET", "/telegram-web-app.js", api_telegram_web_app_js),
        ("POST", "/api/miniapp/heartbeat", api_heartbeat),
        ("POST", "/api/miniapp/online_users", api_online_users),
        ("POST", "/api/miniapp/profile", api_profile),
        ("POST", "/api/miniapp/history", api_history),
        ("POST", "/api/miniapp/topics", api_topics),
        ("POST", "/api/miniapp/topic_switch", api_topic_switch),
        ("POST", "/api/miniapp/topic_new", api_topic_new),
        ("POST", "/api/miniapp/topic_del", api_topic_del),
        ("POST", "/api/miniapp/global_chat", api_global_chat),
        ("POST", "/api/miniapp/chat_stream", api_chat_stream),
        ("POST", "/api/miniapp/generate_image", api_generate_image),
        ("POST", "/api/miniapp/edit_photo", api_edit_photo),
        ("POST", "/api/miniapp/my_images", api_my_images),
        ("POST", "/api/miniapp/spin", api_spin),
        ("POST", "/api/miniapp/promo", api_promo),
        ("POST", "/api/miniapp/toggle_voice", api_toggle_voice),
        ("POST", "/api/miniapp/toggle_vipmode", api_toggle_vipmode),
        ("POST", "/api/miniapp/shop_buy", api_shop_buy),
        ("POST", "/api/miniapp/mod_action", api_mod_action),
        ("POST", "/api/miniapp/user_view", api_user_view),
        ("POST", "/api/miniapp/user_topic_messages", api_user_topic_messages),
        ("POST", "/api/miniapp/admin/overview", api_admin_overview),
        ("POST", "/api/miniapp/chat_mod", api_chat_mod),
    ]

    for method, path, handler in routes:
        try:
            app.router.add_route(method, path, handler)
        except Exception:
            pass
