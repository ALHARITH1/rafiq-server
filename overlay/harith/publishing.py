"""صفحة «النشر» في رفيق: اكتب المنشور مرة واحدة، اختر القنوات، وتابع النتيجة.

مبدأ الصدق: النشر الفعلي لا يحدث إلا للقناة المربوطة رسميًا (يوتيوب عبر OAuth الرسمي).
بقية القنوات تبقى «مسودة جاهزة»: النص مُعدّل لحدّ المنصة مع رابط يفتح صفحة النشر عندها،
ولا يُسجَّل «نُشر» إلا بعد أن يؤكد المستخدم ذلك بنفسه. لا نشر دون ضغطة «انشر».
طبقة إضافية بالكامل: جداول جديدة بالبادئة pub_ ولا يُغيَّر أي جدول قائم.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx
from starlette.responses import HTMLResponse, JSONResponse

from .db import iso, now_iso, parse_iso, utcnow
from .timeutil import parse_local, to_local_str

GOOGLE_AUTH = os.environ.get("PUB_GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
GOOGLE_TOKEN = os.environ.get("PUB_GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
YT_UPLOAD = os.environ.get("PUB_YT_UPLOAD_URL", "https://www.googleapis.com/upload/youtube/v3/videos")
YT_API = os.environ.get("PUB_YT_API_URL", "https://www.googleapis.com/youtube/v3")
YT_SCOPES = ("https://www.googleapis.com/auth/youtube.upload "
             "https://www.googleapis.com/auth/youtube.readonly")
MAX_MEDIA = 100 * 1024 * 1024
MEDIA_KEEP_DAYS = 7
ACCOUNTS = ["سدان ai", "ريادة", "الحساب الشخصي", "أخرى"]
# في وضع الاختبار لدى قوقل تنتهي صلاحية رمز التحديث بعد 7 أيام تقريبًا
YT_LINK_DAYS = 7

# kind: official = نشر فعلي عبر ربط رسمي · assist = مسودة/نسخ · off = غير مربوط
CHANNELS = [
    {"id": "youtube", "name": "يوتيوب", "kind": "official", "limit": 5000},
    {"id": "linkedin", "name": "لينكدإن", "kind": "assist", "limit": 3000,
     "sub": "يحتاج منتج Share on LinkedIn", "open": "https://www.linkedin.com/feed/?shareActive=true"},
    {"id": "instagram", "name": "إنستغرام", "kind": "assist", "limit": 2200,
     "sub": "بعد مراجعة ميتا وحساب احترافي", "open": "https://www.instagram.com/"},
    {"id": "tiktok", "name": "تيك توك", "kind": "assist", "limit": 2200,
     "sub": "النشر الرسمي خاص (لك فقط) حتى التدقيق", "open": "https://www.tiktok.com/upload"},
    {"id": "threads", "name": "ثريدز", "kind": "assist", "limit": 500,
     "sub": "لحسابات الاختبار حتى المراجعة", "open": "https://www.threads.net/"},
    {"id": "facebook", "name": "فيسبوك", "kind": "off", "limit": 5000,
     "sub": "الدخول مرفوض حاليًا", "why": "متوقف: الربط"},
    {"id": "telegram", "name": "تيليغرام", "kind": "off", "limit": 4000,
     "sub": "تُنشأ القناة من هاتفك", "why": "غير مربوط"},
    {"id": "x", "name": "إكس", "kind": "off", "limit": 280,
     "sub": "لا يوجد حساب · النشر مدفوع", "why": "غير مربوط"},
]
CH = {c["id"]: c for c in CHANNELS}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv", ".mpeg", ".mpg", ".3gp", ".wmv"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
BAD_EXT = {".exe", ".bat", ".cmd", ".com", ".scr", ".js", ".html", ".htm", ".svg", ".php", ".sh", ".msi", ".apk"}


# ——— مساعدات
def media_kind(name: str) -> str:
    ext = Path(name).suffix.lower()
    return "video" if ext in VIDEO_EXT else "image" if ext in IMAGE_EXT else "other"


def adapt(text: str, limit: int) -> tuple[str, bool]:
    """يُقصّ النص عند آخر مسافة قبل الحد مع «…»؛ يرجع (النص, قُصّ؟)."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text, False
    cut = text[: limit - 1]
    sp = max(cut.rfind(" "), cut.rfind("\n"))
    if sp > limit * 0.6:
        cut = cut[:sp]
    return cut.rstrip() + "…", True


def first_line(text: str, limit: int = 100) -> str:
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    return adapt(line, limit)[0] if line else ""


def safe_name(name: str) -> str:
    name = re.sub(r"[\\/\x00-\x1f]", "_", (name or "").strip())[:120] or "media"
    return name


class Fernet2:
    """تشفير الرموز: مفتاح TOKEN_ENC_KEY إن وُجد وإلا مشتق من BACKUP_PASSPHRASE."""

    @staticmethod
    def get():
        from cryptography.fernet import Fernet
        k = os.environ.get("TOKEN_ENC_KEY", "").strip()
        if k:
            return Fernet(k.encode())
        p = os.environ.get("BACKUP_PASSPHRASE", "").strip()
        if not p:
            return None
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("rafiq-publishing|" + p).encode()).digest()))


def enc(v: str) -> str:
    f = Fernet2.get()
    if not f:
        raise RuntimeError("no key")
    return f.encrypt(v.encode()).decode()


def dec(v: str) -> str:
    f = Fernet2.get()
    if not f:
        raise RuntimeError("no key")
    return f.decrypt(v.encode()).decode()


def init_schema(db):
    stm = [
        """CREATE TABLE IF NOT EXISTS pub_media(id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL, path TEXT NOT NULL, mime TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS pub_posts(id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        account TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '', media_id INTEGER,
        media_name TEXT NOT NULL DEFAULT '', schedule_at TEXT NOT NULL DEFAULT '',
        channels TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'draft',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS pub_posts_user ON pub_posts(user_id,id)",
        """CREATE TABLE IF NOT EXISTS pub_results(id INTEGER PRIMARY KEY,
        post_id INTEGER NOT NULL REFERENCES pub_posts(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        channel TEXT NOT NULL, status TEXT NOT NULL, url TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '', adapted TEXT NOT NULL DEFAULT '', ext_id TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL, UNIQUE(post_id,channel))""",
    ]
    with db.tx():
        for s in stm:
            db.execute(s)


# ——— يوتيوب
class YouTube:
    def __init__(self, app):
        self.app = app
        self.db = app.db

    # إعداد العميل (عام): من البيئة أو من الإعدادات المشفّرة
    def client(self) -> tuple[str, str] | None:
        cid, sec = self.app.s.google_client_id, self.app.s.google_client_secret
        if cid and sec:
            return cid, sec
        raw = self.db.get_setting(0, "pub_yt_client", None)
        if raw:
            try:
                return raw["id"], dec(raw["secret_enc"])
            except Exception:  # noqa: BLE001
                return None
        return None

    def set_client(self, cid: str, secret: str, redirect: str = "") -> None:
        self.db.set_setting(0, "pub_yt_client", {"id": cid, "secret_enc": enc(secret), "redirect": redirect})

    def redirect_override(self) -> str:
        raw = self.db.get_setting(0, "pub_yt_client", None) or {}
        return raw.get("redirect", "")

    def link(self, uid: int) -> dict | None:
        return self.db.get_setting(uid, "pub_yt", None)

    # حالة موقّعة لا تُخزَّن
    def _skey(self) -> bytes:
        c = self.client()
        return (("pub|" + (c[1] if c else "")) + "|" + os.environ.get("BACKUP_PASSPHRASE", "")
                + os.environ.get("TOKEN_ENC_KEY", "")).encode()

    def make_state(self, uid: int, account: str) -> str:
        exp = int((utcnow() + timedelta(minutes=15)).timestamp())
        acc = base64.urlsafe_b64encode(account.encode()).decode().rstrip("=")
        body = f"yt:{uid}:{exp}:{secrets.token_urlsafe(6)}:{acc}"
        sig = hmac.new(self._skey(), body.encode(), hashlib.sha256).hexdigest()[:24]
        return base64.urlsafe_b64encode(f"{body}:{sig}".encode()).decode()

    def check_state(self, state: str) -> tuple[int, str] | None:
        try:
            raw = base64.urlsafe_b64decode(state.encode()).decode()
            body, sig = raw.rsplit(":", 1)
            good = hmac.new(self._skey(), body.encode(), hashlib.sha256).hexdigest()[:24]
            kind, uid, exp, _rnd, acc = body.split(":")
            if kind != "yt" or not hmac.compare_digest(good, sig) or int(exp) < int(utcnow().timestamp()):
                return None
            account = base64.urlsafe_b64decode(acc + "=" * (-len(acc) % 4)).decode()
            return int(uid), account
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def is_state(state: str) -> bool:
        try:
            return base64.urlsafe_b64decode(state.encode()).decode().startswith("yt:")
        except Exception:  # noqa: BLE001
            return False

    def start_url(self, uid: int, account: str, redirect: str) -> str:
        c = self.client()
        q = urlencode({"client_id": c[0], "redirect_uri": redirect, "response_type": "code",
                       "scope": YT_SCOPES, "access_type": "offline", "prompt": "consent select_account",
                       "include_granted_scopes": "false", "state": self.make_state(uid, account)})
        return f"{GOOGLE_AUTH}?{q}"

    async def finish(self, code: str, state: str, redirect: str) -> tuple[bool, str]:
        st = self.check_state(state)
        if not st:
            return False, "رابط الربط منتهي أو غير صالح. أعد المحاولة من صفحة النشر."
        uid, account = st
        c = self.client()
        if not c:
            return False, "ربط يوتيوب غير مُعدّ على الخادم."
        async with httpx.AsyncClient(timeout=30) as h:
            t = await h.post(GOOGLE_TOKEN, data={"client_id": c[0], "client_secret": c[1], "code": code,
                                                 "grant_type": "authorization_code", "redirect_uri": redirect})
            if t.status_code != 200:
                return False, "رفضت قوقل رمز الربط. أعد المحاولة من صفحة النشر."
            tok = t.json()
            scopes = tok.get("scope", "").split()
            if not tok.get("refresh_token"):
                return False, "لم تمنح قوقل رمزًا دائمًا. أعد المحاولة ووافق على كل الصلاحيات."
            if "https://www.googleapis.com/auth/youtube.upload" not in scopes:
                return False, "لم تُمنح صلاحية رفع الفيديو. أعد المحاولة وفعّل كل الخانات في صفحة موافقة قوقل."
            ch = await h.get(f"{YT_API}/channels", params={"part": "snippet", "mine": "true"},
                             headers={"Authorization": f"Bearer {tok['access_token']}"})
            title, cid = "", ""
            if ch.status_code == 200 and ch.json().get("items"):
                it = ch.json()["items"][0]
                title, cid = it["snippet"].get("title", ""), it["id"]
            if not cid:
                return False, "لا توجد قناة يوتيوب على الحساب الذي اخترته. اختر الحساب أو القناة الصحيحة وأعد المحاولة."
        self.db.set_setting(uid, "pub_yt", {
            "refresh_enc": enc(tok["refresh_token"]), "channel_id": cid, "channel_title": title,
            "account": account, "linked_at": now_iso(), "status": "ok"})
        return True, title

    def unlink(self, uid: int) -> None:
        self.db.set_setting(uid, "pub_yt", None)

    def state(self, uid: int) -> dict:
        lk = self.link(uid)
        cfg = bool(self.client()) and Fernet2.get() is not None
        out = {"configured": cfg, "linked": False, "channel": "", "account": "", "renew_by": "", "expired": False}
        if lk:
            la = parse_iso(lk.get("linked_at"))
            exp = (la + timedelta(days=YT_LINK_DAYS)) if la else None
            out.update(linked=True, channel=lk.get("channel_title", ""), account=lk.get("account", ""),
                       renew_by=iso(exp) if exp else "",
                       expired=lk.get("status") == "expired" or bool(exp and exp < utcnow()))
        return out

    async def access_token(self, uid: int, h: httpx.AsyncClient) -> str:
        lk = self.link(uid)
        c = self.client()
        if not lk or not c:
            raise PubError("يوتيوب غير مربوط")
        r = await h.post(GOOGLE_TOKEN, data={"client_id": c[0], "client_secret": c[1],
                                             "refresh_token": dec(lk["refresh_enc"]), "grant_type": "refresh_token"})
        if r.status_code != 200:
            if "invalid_grant" in r.text:
                lk["status"] = "expired"
                self.db.set_setting(uid, "pub_yt", lk)
                raise PubError("انتهى ربط يوتيوب (يُجدَّد كل 7 أيام). اضغط «جدّد الربط» ثم أعد المحاولة.", expired=True)
            raise PubError(f"تعذّر تجديد دخول يوتيوب (HTTP {r.status_code}).")
        return r.json()["access_token"]

    async def upload(self, uid: int, path: Path, mime: str, title: str, desc: str, publish_at: str | None) -> dict:
        size = path.stat().st_size
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=600, write=600)) as h:
            tok = await self.access_token(uid, h)
            status = {"selfDeclaredMadeForKids": False,
                      "privacyStatus": "private" if publish_at else "public"}
            if publish_at:
                status["publishAt"] = publish_at
            meta = {"snippet": {"title": title or "منشور", "description": desc, "categoryId": "22"}, "status": status}
            init = await h.post(YT_UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"},
                                headers={"Authorization": f"Bearer {tok}", "X-Upload-Content-Type": mime or "video/*",
                                         "X-Upload-Content-Length": str(size)}, json=meta)
            if init.status_code != 200 or not init.headers.get("location"):
                raise PubError(_yt_err(init))

            async def chunks():
                with path.open("rb") as f:
                    while True:
                        b = f.read(1024 * 1024)
                        if not b:
                            break
                        yield b
            up = await h.put(init.headers["location"], content=chunks(),
                             headers={"Content-Length": str(size), "Content-Type": mime or "video/*"})
            if up.status_code not in (200, 201):
                raise PubError(_yt_err(up))
            vid = up.json()
            vid_id = vid.get("id", "")
            # نتحقق مما طبّقه يوتيوب فعليًا (الخصوصية)
            priv = (vid.get("status") or {}).get("privacyStatus", "")
            try:
                chk = await h.get(f"{YT_API}/videos", params={"part": "status", "id": vid_id},
                                  headers={"Authorization": f"Bearer {tok}"})
                if chk.status_code == 200 and chk.json().get("items"):
                    priv = chk.json()["items"][0]["status"].get("privacyStatus", priv)
            except httpx.HTTPError:
                pass
            return {"id": vid_id, "privacy": priv}


class PubError(Exception):
    def __init__(self, msg: str, expired: bool = False):
        super().__init__(msg)
        self.msg, self.expired = msg, expired


def _yt_err(r: httpx.Response) -> str:
    try:
        e = r.json().get("error", {})
        reason = (e.get("errors") or [{}])[0].get("reason", "")
        msg = e.get("message", "")
    except Exception:  # noqa: BLE001
        reason, msg = "", r.text[:120]
    if reason in ("quotaExceeded", "dailyLimitExceeded"):
        return "تجاوز حصة يوتيوب اليومية للرفع. حاول غدًا."
    if reason in ("uploadLimitExceeded",):
        return "بلغت الحد اليومي لرفع الفيديوهات على قناتك."
    if reason in ("youtubeSignupRequired", "channelNotFound"):
        return "الحساب المربوط لا يملك قناة يوتيوب."
    if reason == "forbidden" or r.status_code == 403:
        return f"رفض يوتيوب الطلب (403 {reason}). {msg[:100]}"
    return f"فشل يوتيوب (HTTP {r.status_code} {reason}). {msg[:100]}"


# ——— الوحدة
def register(app):
    init_schema(app.db)
    app.pub_youtube = YouTube(app)
    # أي نشر عالق «قيد التنفيذ» بعد إعادة تشغيل الخادم يُعلَّم فاشلًا بصدق
    app.db.execute("UPDATE pub_results SET status='failed', detail=?, updated_at=? WHERE status='running'",
                   ("انقطع الرفع بإعادة تشغيل الخادم. تحقق من قناتك قبل إعادة المحاولة كي لا يتكرر الفيديو.", now_iso()))
    _cleanup(app)


def _cleanup(app):
    cutoff = iso(utcnow() - timedelta(days=MEDIA_KEEP_DAYS))
    try:
        for r in app.db.all("SELECT id,path FROM pub_media WHERE created_at<?", (cutoff,)):
            try:
                Path(r["path"]).unlink(missing_ok=True)
            except OSError:
                pass
            app.db.execute("DELETE FROM pub_media WHERE id=?", (r["id"],))
    except Exception:  # noqa: BLE001
        pass


def routes(app, R, HTTPError, STATIC):
    db = app.db
    yt = app.pub_youtube
    J = JSONResponse
    media_dir = app.s.data_dir / "publish_media"
    locks: dict[int, asyncio.Lock] = {}
    tasks: set = set()

    OWNERS = {x.strip().lower() for x in os.environ.get("PUBLISHING_OWNERS", "alharith89").split(",") if x.strip()}

    def owner(u):
        """المدير أو حساب المالك المسمّى: كلاهما يعمل على بيانات النشر الخاصة بحساب المدير (نفس الربط والملفات)."""
        if u.get("role") == "admin":
            return u
        if str(u.get("username", "")).lower() in OWNERS:
            a = db.one("SELECT id FROM users WHERE role='admin' AND disabled=0 ORDER BY id LIMIT 1")
            if a:
                return dict(u, id=a["id"])
        raise HTTPError(403, "صفحة النشر لحساب المالك حاليًا")

    async def body_json(req, limit=60000):
        raw = await req.body()
        if len(raw) > limit:
            raise HTTPError(413, "الطلب كبير جدًا")
        b = json.loads(raw) if raw else {}
        if not isinstance(b, dict):
            raise HTTPError(400, "صيغة الطلب غير صحيحة")
        return b

    def redirect_uri(req):
        o = yt.redirect_override()
        if o:
            return o
        host = req.headers.get("x-forwarded-host") or req.headers.get("host") or ""
        proto = req.headers.get("x-forwarded-proto") or ("http" if host.startswith(("127.", "localhost")) else "https")
        return f"{proto}://{host}/oauth/youtube/callback"

    def channel_view(u, account):
        st = yt.state(u["id"])
        out = []
        for c in CHANNELS:
            v = {"id": c["id"], "name": c["name"], "limit": c["limit"], "kind": c["kind"], "selectable": True,
                 "sub": c.get("sub", ""), "badge": "", "tone": "warn", "open": c.get("open", "")}
            if c["id"] == "youtube":
                if st["linked"] and not st["expired"]:
                    if account and st["account"] and account != st["account"]:
                        v.update(selectable=False, badge="غير مربوط لهذا الحساب", tone="off",
                                 sub=f"المربوط: «{st['channel']}» لحساب {st['account']}")
                    else:
                        rb = to_local_str(st["renew_by"], u.get("timezone") or "Asia/Riyadh", False)
                        v.update(badge="جاهز للنشر الرسمي", tone="ok",
                                 sub=f"رسمي · قناة «{st['channel']}» · يُجدَّد الربط قبل {rb}")
                elif st["linked"]:
                    v.update(selectable=False, kind="off", badge="متوقف: جدّد الربط", tone="off",
                             sub=f"قناة «{st['channel']}» · انتهى الربط (يُجدَّد كل 7 أيام)")
                elif st["configured"]:
                    v.update(selectable=False, kind="off", badge="غير مربوط", tone="off",
                             sub="اربط قناتك مرة واحدة (موافقة قوقل الرسمية)")
                else:
                    v.update(selectable=False, kind="off", badge="غير مُعدّ", tone="off",
                             sub="ربط يوتيوب غير مُعدّ على الخادم بعد")
            elif c["kind"] == "assist":
                v.update(badge="مسودة / نسخ فقط", tone="warn")
            else:
                v.update(selectable=False, badge=c.get("why", "غير مربوط"), tone="off")
            out.append(v)
        return out, st

    def post_view(p, tzname):
        res = db.all("SELECT channel,status,url,detail,adapted,updated_at FROM pub_results WHERE post_id=? ORDER BY id",
                     (p["id"],))
        for r in res:
            r["name"] = CH.get(r["channel"], {}).get("name", r["channel"])
            r["open"] = CH.get(r["channel"], {}).get("open", "")
        med = db.one("SELECT id,name,size,mime FROM pub_media WHERE id=?", (p["media_id"],)) if p["media_id"] else None
        have = bool(med and Path(db.one("SELECT path FROM pub_media WHERE id=?", (med["id"],))["path"]).exists())
        return {"id": p["id"], "account": p["account"], "body": p["body"], "media_id": p["media_id"],
                "media_name": p["media_name"], "media_ok": have,
                "media_kind": media_kind(p["media_name"]) if p["media_name"] else "",
                "schedule_at": p["schedule_at"], "schedule_local": to_local_str(p["schedule_at"], tzname, False),
                "channels": json.loads(p["channels"] or "[]"), "status": p["status"],
                "created_at": p["created_at"], "results": res}

    async def overview(req, u):
        u = owner(u)
        tz = u.get("timezone") or "Asia/Riyadh"
        account = req.query_params.get("account", "")
        chans, st = channel_view(u, account)
        posts = db.all("SELECT * FROM pub_posts WHERE user_id=? ORDER BY id DESC LIMIT 15", (u["id"],))
        return J({"channels": chans, "accounts": ACCOUNTS, "youtube": st, "timezone": tz,
                  "paused": app.is_paused(u["id"]), "posts": [post_view(p, tz) for p in posts]})

    async def upload_media(req, u):
        u = owner(u)
        name = safe_name(req.query_params.get("name", "media"))
        if Path(name).suffix.lower() in BAD_EXT:
            raise HTTPError(400, "نوع الملف غير مسموح")
        d = media_dir / f"u{u['id']}"
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / (secrets.token_hex(8) + ".part")
        n = 0
        try:
            with tmp.open("wb") as f:
                async for chunk in req.stream():
                    n += len(chunk)
                    if n > MAX_MEDIA:
                        raise HTTPError(413, "الملف أكبر من 100 ميجابايت")
                    f.write(chunk)
            if n == 0:
                raise HTTPError(400, "الملف فارغ")
            final = d / (secrets.token_hex(6) + "-" + name)
            tmp.rename(final)
        finally:
            if tmp.exists():
                tmp.unlink()
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        mid = db.insert("INSERT INTO pub_media(user_id,name,path,mime,size,created_at) VALUES(?,?,?,?,?,?)",
                        (u["id"], name, str(final), mime, n, now_iso()))
        return J({"id": mid, "name": name, "size": n, "mime": mime, "kind": media_kind(name)})

    def parse_schedule(u, raw):
        raw = (raw or "").strip()
        if not raw:
            return ""
        try:
            dt = parse_local(raw, u.get("timezone") or "Asia/Riyadh")
        except ValueError:
            raise HTTPError(400, "وقت الجدولة غير صحيح")
        if dt <= utcnow() + timedelta(minutes=2):
            return ""  # وقت حاضر أو ماضٍ يعني الآن
        if dt > utcnow() + timedelta(days=180):
            raise HTTPError(400, "الجدولة أبعد من 180 يومًا")
        return iso(dt)

    async def save_post(req, u):
        u = owner(u)
        b = await body_json(req)
        text = b.get("body", "")
        if not isinstance(text, str) or len(text) > 20000:
            raise HTTPError(400, "نص المنشور غير صحيح")
        account = b.get("account", "")
        if not isinstance(account, str) or len(account) > 60:
            raise HTTPError(400, "الحساب غير صحيح")
        chans = b.get("channels", [])
        if not isinstance(chans, list) or any(c not in CH for c in chans):
            raise HTTPError(400, "قناة غير معروفة")
        mid = b.get("media_id")
        mname = ""
        if mid:
            m = db.one("SELECT id,name FROM pub_media WHERE id=? AND user_id=?", (mid, u["id"]))
            if not m:
                raise HTTPError(400, "الملف المرفوع غير موجود. ارفعه مرة أخرى")
            mname = m["name"]
        sched = parse_schedule(u, b.get("schedule", ""))
        now = now_iso()
        pid = b.get("post_id")
        if pid:
            p = db.one("SELECT * FROM pub_posts WHERE id=? AND user_id=?", (pid, u["id"]))
            if not p:
                raise HTTPError(404, "المنشور غير موجود")
            if p["status"] not in ("draft", "partial", "failed"):
                raise HTTPError(409, "هذا المنشور اكتمل. أنشئ منشورًا جديدًا")
            db.execute("UPDATE pub_posts SET account=?,body=?,media_id=?,media_name=?,schedule_at=?,channels=?,updated_at=? WHERE id=?",
                       (account, text, mid or None, mname, sched, json.dumps(chans), now, pid))
        else:
            pid = db.insert("INSERT INTO pub_posts(user_id,account,body,media_id,media_name,schedule_at,channels,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,'draft',?,?)",
                            (u["id"], account, text, mid or None, mname, sched, json.dumps(chans), now, now))
        p = db.one("SELECT * FROM pub_posts WHERE id=?", (pid,))
        return J({"ok": True, "post": post_view(p, u.get("timezone") or "Asia/Riyadh")})

    def set_result(pid, uid, channel, status, url="", detail="", adapted="", ext_id=""):
        db.execute("""INSERT INTO pub_results(post_id,user_id,channel,status,url,detail,adapted,ext_id,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?)
                      ON CONFLICT(post_id,channel) DO UPDATE SET status=excluded.status,url=excluded.url,
                      detail=excluded.detail,adapted=excluded.adapted,ext_id=excluded.ext_id,updated_at=excluded.updated_at""",
                   (pid, uid, channel, status, url, detail, adapted, ext_id, now_iso()))

    def refresh_status(pid):
        rows = db.all("SELECT status FROM pub_results WHERE post_id=?", (pid,))
        st = {r["status"] for r in rows}
        if "running" in st:
            s = "running"
        elif not rows:
            s = "draft"
        elif st <= {"published", "uploaded_private", "scheduled", "draft_ready", "posted_manually", "skipped"}:
            s = "done"
        elif st & {"published", "uploaded_private", "scheduled", "draft_ready", "posted_manually"}:
            s = "partial"
        else:
            s = "failed"
        db.execute("UPDATE pub_posts SET status=?,updated_at=? WHERE id=?", (s, now_iso(), pid))

    async def do_youtube(p, uid, tz):
        pid = p["id"]
        try:
            m = db.one("SELECT * FROM pub_media WHERE id=?", (p["media_id"],)) if p["media_id"] else None
            path = Path(m["path"]) if m else None
            title = first_line(p["body"]) or "منشور"
            desc = adapt(p["body"], 5000)[0]
            at = p["schedule_at"] or None
            r = await yt.upload(uid, path, m["mime"], title, desc, at)
            url = f"https://youtu.be/{r['id']}"
            studio = f"https://studio.youtube.com/video/{r['id']}/edit"
            if at:
                set_result(pid, uid, "youtube", "scheduled", url,
                           f"رُفع إلى يوتيوب وجدولته عنده للنشر في {to_local_str(at, tz, False)} (الحالة الآن: {r['privacy']}).",
                           ext_id=r["id"])
            elif r["privacy"] == "public":
                set_result(pid, uid, "youtube", "published", url, "نُشر علنًا على قناتك.", ext_id=r["id"])
            else:
                set_result(pid, uid, "youtube", "uploaded_private", url,
                           f"رُفع إلى قناتك لكن يوتيوب جعله «{r['privacy']}» وليس علنيًا (مشروع قوقل غير مُدقَّق). "
                           f"غيّر الخصوصية من الاستوديو: {studio}", ext_id=r["id"])
        except PubError as e:
            set_result(pid, uid, "youtube", "failed", "", e.msg)
        except (httpx.HTTPError, OSError) as e:
            set_result(pid, uid, "youtube", "failed", "", f"تعذّر الاتصال بيوتيوب: {type(e).__name__}")
        except Exception as e:  # noqa: BLE001
            set_result(pid, uid, "youtube", "failed", "", f"خطأ غير متوقع: {type(e).__name__}")
        refresh_status(pid)

    async def publish(req, u):
        u = owner(u)
        pid = req.path_params["id"]
        b = await body_json(req)
        p = db.one("SELECT * FROM pub_posts WHERE id=? AND user_id=?", (pid, u["id"]))
        if not p:
            raise HTTPError(404, "المنشور غير موجود")
        if app.is_paused(u["id"]):
            raise HTTPError(409, "التنفيذ موقوف (زر الإيقاف الطارئ). استأنفه ثم انشر")
        if not p["body"].strip() and not p["media_id"]:
            raise HTTPError(400, "اكتب نصًا أو ارفع ملفًا أولًا")
        tz = u.get("timezone") or "Asia/Riyadh"
        want = b.get("channels") or json.loads(p["channels"] or "[]")
        if not want or any(c not in CH for c in want):
            raise HTTPError(400, "اختر قناة واحدة على الأقل")
        lock = locks.setdefault(pid, asyncio.Lock())
        if lock.locked():
            raise HTTPError(409, "هذا المنشور قيد النشر الآن")
        chans, st = channel_view(u, p["account"])
        by = {c["id"]: c for c in chans}
        started = []
        async with lock:
            prev = {r["channel"]: r["status"] for r in db.all("SELECT channel,status FROM pub_results WHERE post_id=?", (pid,))}
            for cid in want:
                c, meta = by[cid], CH[cid]
                if prev.get(cid) in ("published", "uploaded_private", "scheduled", "running", "posted_manually"):
                    continue  # لا نكرّر نشرًا ناجحًا
                if not c["selectable"]:
                    set_result(pid, u["id"], cid, "blocked", "", c["badge"] + (": " + c["sub"] if c["sub"] else ""))
                    continue
                if meta["kind"] == "official":
                    if not p["media_id"] or media_kind(p["media_name"]) != "video":
                        set_result(pid, u["id"], cid, "failed", "", "يوتيوب يحتاج ملف فيديو. أضف فيديو أو ألغِ اختيار يوتيوب.")
                        continue
                    m = db.one("SELECT path FROM pub_media WHERE id=?", (p["media_id"],))
                    if not m or not Path(m["path"]).exists():
                        set_result(pid, u["id"], cid, "failed", "", "الفيديو لم يعد على الخادم. ارفعه مرة أخرى ثم انشر.")
                        continue
                    set_result(pid, u["id"], cid, "running", "", "جارٍ الرفع إلى يوتيوب…")
                    started.append(cid)
                else:
                    text, cut = adapt(p["body"], meta["limit"])
                    det = f"قُصّ النص إلى {meta['limit']} حرفًا." if cut else "النص يناسب حدّ المنصة."
                    det += " لم يُنشر شيء: انسخ النص وافتح الصفحة وانشر بنفسك، ثم أكّد هنا."
                    if p["media_name"]:
                        det += f" ارفع الملف نفسه («{p['media_name']}») من جهازك."
                    if p["schedule_at"]:
                        det += f" سيذكّرك رفيق في {to_local_str(p['schedule_at'], tz, False)}."
                    set_result(pid, u["id"], cid, "draft_ready", meta.get("open", ""), det, adapted=text)
            if p["schedule_at"] and any(CH[c]["kind"] == "assist" for c in want):
                names = "، ".join(CH[c]["name"] for c in want if CH[c]["kind"] == "assist")
                try:
                    app.reminders.create(u["id"], f"انشر منشورك على {names} (افتح رفيق ← النشر ← المنشور #{pid})",
                                         p["schedule_at"])
                except Exception:  # noqa: BLE001
                    pass
            db.execute("UPDATE pub_posts SET channels=?,updated_at=? WHERE id=?", (json.dumps(want), now_iso(), pid))
            refresh_status(pid)
        if "youtube" in started:
            async def job():
                async with locks.setdefault(pid, asyncio.Lock()):
                    p2 = db.one("SELECT * FROM pub_posts WHERE id=?", (pid,))
                    await do_youtube(p2, u["id"], tz)
            t = asyncio.create_task(job())
            tasks.add(t)
            t.add_done_callback(tasks.discard)
        p = db.one("SELECT * FROM pub_posts WHERE id=?", (pid,))
        return J({"ok": True, "post": post_view(p, tz)})

    async def get_post(req, u):
        u = owner(u)
        p = db.one("SELECT * FROM pub_posts WHERE id=? AND user_id=?", (req.path_params["id"], u["id"]))
        if not p:
            raise HTTPError(404, "المنشور غير موجود")
        return J({"post": post_view(p, u.get("timezone") or "Asia/Riyadh")})

    async def mark_done(req, u):
        u = owner(u)
        pid = req.path_params["id"]
        b = await body_json(req)
        ch = b.get("channel", "")
        url = b.get("url", "")
        if not isinstance(url, str) or len(url) > 500 or (url and not re.match(r"^https?://", url)):
            raise HTTPError(400, "رابط غير صحيح")
        r = db.one("SELECT status FROM pub_results WHERE post_id=? AND user_id=? AND channel=?", (pid, u["id"], ch))
        if not r or r["status"] != "draft_ready":
            raise HTTPError(409, "لا توجد مسودة جاهزة لهذه القناة")
        db.execute("UPDATE pub_results SET status='posted_manually',url=CASE WHEN ?<>'' THEN ? ELSE url END,detail=?,updated_at=? WHERE post_id=? AND channel=?",
                   (url, url, "أكّدتَ أنك نشرته بنفسك. رفيق لا يتحقق من الصفحة.", now_iso(), pid, ch))
        refresh_status(pid)
        p = db.one("SELECT * FROM pub_posts WHERE id=?", (pid,))
        return J({"ok": True, "post": post_view(p, u.get("timezone") or "Asia/Riyadh")})

    async def delete_post(req, u):
        u = owner(u)
        pid = req.path_params["id"]
        p = db.one("SELECT status FROM pub_posts WHERE id=? AND user_id=?", (pid, u["id"]))
        if not p:
            raise HTTPError(404, "المنشور غير موجود")
        if p["status"] == "running":
            raise HTTPError(409, "قيد النشر الآن")
        db.execute("DELETE FROM pub_posts WHERE id=? AND user_id=?", (pid, u["id"]))
        return J({"ok": True, "note": "حُذف السجل من رفيق فقط. ما نُشر على المنصات يبقى هناك."})

    # ——— ربط يوتيوب
    async def yt_start(req, u):
        u = owner(u)
        if not yt.client() or Fernet2.get() is None:
            raise HTTPError(404, "ربط يوتيوب غير مُعدّ على هذا الخادم بعد")
        account = (req.query_params.get("account") or "سدان ai")[:60]
        return J({"url": yt.start_url(u["id"], account, redirect_uri(req)), "redirect_uri": redirect_uri(req)})

    async def yt_unlink(req, u):
        u = owner(u)
        yt.unlink(u["id"])
        return J({"ok": True})

    async def yt_config(req, u):
        u = owner(u)
        b = await body_json(req, 4000)
        cid, sec = b.get("client_id", ""), b.get("client_secret", "")
        red = b.get("redirect_uri", "")
        if not (isinstance(cid, str) and isinstance(sec, str) and cid.strip() and sec.strip()):
            raise HTTPError(400, "معرّف العميل وسرّه مطلوبان")
        if red and not re.match(r"^https://[A-Za-z0-9.-]+(:\d+)?/oauth/youtube/callback$", red):
            raise HTTPError(400, "عنوان العودة غير صحيح")
        if Fernet2.get() is None:
            raise HTTPError(409, "مفتاح التشفير غير مضبوط على الخادم")
        yt.set_client(cid.strip(), sec.strip(), red)
        return J({"ok": True, "configured": True})

    def page(msg, ok):
        col = "#2E7D4F" if ok else "#C0392B"
        return HTMLResponse(f"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>رفيق — ربط يوتيوب</title>
<body style="font-family:sans-serif;background:#0A2530;color:#fff;display:grid;place-items:center;min-height:100vh;margin:0">
<div style="max-width:420px;padding:28px;text-align:center"><h2 style="color:{'#E0BC62' if ok else '#FF8A7A'}">{'تم الربط' if ok else 'تعذّر الربط'}</h2>
<p style="line-height:1.9">{msg}</p><a href="/#publishing" style="display:inline-block;margin-top:14px;padding:10px 22px;border-radius:999px;background:#E0BC62;color:#1E1E1E;text-decoration:none;font-weight:700">العودة إلى صفحة النشر</a></div>""",
                            headers={"Cache-Control": "no-store"})

    async def yt_callback(req):
        p = req.query_params
        if p.get("error"):
            return page("لم تكتمل الموافقة على قوقل. يمكنك المحاولة من جديد.", False)
        ok, res = await yt.finish(p.get("code", ""), p.get("state", ""), redirect_uri(req))
        from html import escape
        return page(("تم ربط قناة «" + escape(res) + "». يمكنك الآن النشر عليها من صفحة النشر.") if ok else escape(res), ok)

    return [R("/api/publishing", overview),
            R("/api/publishing/media", upload_media, ["POST"]),
            R("/api/publishing/posts", save_post, ["POST"]),
            R("/api/publishing/posts/{id:int}", get_post),
            R("/api/publishing/posts/{id:int}/publish", publish, ["POST"]),
            R("/api/publishing/posts/{id:int}/mark", mark_done, ["POST"]),
            R("/api/publishing/posts/{id:int}/delete", delete_post, ["POST"]),
            R("/api/publishing/youtube/start", yt_start),
            R("/api/publishing/youtube/unlink", yt_unlink, ["POST"]),
            R("/api/publishing/youtube/config", yt_config, ["PUT"]),
            R("/oauth/youtube/callback", yt_callback, auth=False)]
