"""YouTube OAuth, resumable upload, scheduling, analytics. Tokens are encrypted at rest."""
import base64, datetime as dt, hashlib, json, time
from urllib.parse import urlencode
import requests
from cryptography.fernet import Fernet, InvalidToken
from . import db
from .config import env, secret_key
from .engine import NodeError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
WIB = dt.timezone(dt.timedelta(hours=7))


def configured():
    return bool(env("GOOGLE_CLIENT_ID") and env("GOOGLE_CLIENT_SECRET"))


def redirect_uri():
    return env("PUBLIC_URL", "http://localhost:8000").rstrip("/") + "/oauth/callback"


def _fernet():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("tokens:" + secret_key()).encode()).digest()))


def save_tokens(t):
    db.kv_set("youtube_token", _fernet().encrypt(json.dumps(t).encode()).decode())


def load_tokens():
    blob = db.kv_get("youtube_token")
    if not blob:
        return None
    try:
        return json.loads(_fernet().decrypt(blob.encode()))
    except InvalidToken:
        return None


def disconnect():
    db.x("DELETE FROM kv WHERE k IN ('youtube_token','youtube_channel')")


def auth_url(state):
    return AUTH_URL + "?" + urlencode({"client_id": env("GOOGLE_CLIENT_ID"), "redirect_uri": redirect_uri(),
                                       "response_type": "code", "scope": " ".join(SCOPES), "state": state,
                                       "access_type": "offline", "prompt": "consent"})


def _token_request(data):
    r = requests.post(TOKEN_URL, timeout=30, data={"client_id": env("GOOGLE_CLIENT_ID"),
                                                   "client_secret": env("GOOGLE_CLIENT_SECRET"), **data})
    if r.status_code >= 400:
        raise NodeError(f"OAuth token ditolak ({r.status_code}). Hubungkan ulang YouTube.", r.status_code < 500)
    j = r.json()
    j["expires_at"] = time.time() + j.get("expires_in", 3600) - 60
    return j


def exchange(code):
    t = _token_request({"code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri()})
    if not t.get("refresh_token"):
        raise NodeError("Google tidak memberi refresh token; cabut akses aplikasi lalu ulangi.", True)
    save_tokens(t)
    return verify()


def headers():
    t = load_tokens()
    if not t:
        raise NodeError("YouTube belum terhubung. Buka Pengaturan lalu Hubungkan YouTube.", True)
    if t.get("expires_at", 0) < time.time():
        t = {**t, **_token_request({"refresh_token": t["refresh_token"], "grant_type": "refresh_token"})}
        save_tokens(t)
    return {"Authorization": "Bearer " + t["access_token"]}


def check(r, what):
    if r.status_code >= 400:
        transient = r.status_code >= 500 or r.status_code == 429
        raise NodeError(f"{what} gagal ({r.status_code}): {r.text[:300]}", not transient)
    return r


def verify():
    """The connection only counts as working after this real API call succeeds."""
    db.x("DELETE FROM kv WHERE k='youtube_channel'")
    r = check(requests.get(API + "/channels", headers=headers(), params={"part": "snippet", "mine": "true"}, timeout=30),
              "Verifikasi channel")
    items = r.json().get("items")
    if not items:
        raise NodeError("Akun Google ini tidak punya channel YouTube", True)
    ch = {"id": items[0]["id"], "title": items[0]["snippet"]["title"], "verified_at": time.time()}
    db.kv_set("youtube_channel", ch)
    return ch


def clean(text, limit):
    return str(text).replace("<", "").replace(">", "").encode()[:limit].decode(errors="ignore")


def metadata(sc):
    tags, size = [], 0
    for t in sc.get("tags", []):
        t = clean(t, 60).strip()
        if t and size + len(t) + 2 <= 450:
            tags.append(t)
            size += len(t) + 2
    return {"snippet": {"title": clean(sc["title"], 100)[:100] or "Shorts", "description": clean(sc.get("description", ""), 4900),
                        "tags": tags, "categoryId": "27", "defaultLanguage": "id"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}}


def upload(ctx):
    # approval is enforced from the database, so deleting the approval node cannot bypass it
    render, sc, qc = ctx.need("render"), ctx.need("script"), ctx.need("qc")
    appr = db.one("SELECT * FROM approvals WHERE run_id=?", ctx.run_id)
    if not appr or appr["decision"] != "approve":
        raise NodeError("Upload diblokir: belum ada persetujuan manusia", True)
    path = ctx.dir / render["file"]
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != appr["video_sha"]:
        raise NodeError("Upload diblokir: file video berubah setelah disetujui", True)
    if not qc["passed"] and not appr["override_qc"]:
        raise NodeError("Upload diblokir: QC gagal dan tidak di-override", True)
    row = db.one("SELECT * FROM uploads WHERE run_id=?", ctx.run_id)
    if row and row["video_id"]:
        return {"video_id": row["video_id"], "privacy": "private", "note": "sudah diunggah sebelumnya"}

    size, offset, result = len(data), 0, None
    if row and row["session_url"]:
        r = requests.put(row["session_url"], headers={**headers(), "Content-Range": f"bytes */{size}"}, timeout=60)
        if r.status_code in (200, 201):
            result = r.json()
        elif r.status_code == 308:
            offset = int(r.headers["Range"].split("-")[1]) + 1 if "Range" in r.headers else 0
        elif r.status_code in (404, 410):
            db.x("DELETE FROM uploads WHERE run_id=?", ctx.run_id)
            raise NodeError("Sesi upload kedaluwarsa. Cek YouTube Studio dulu agar tidak ganda, lalu jalankan ulang node.", True)
        else:
            check(r, "Cek sesi upload")
            raise NodeError("Status sesi upload tidak dikenal")
        session = row["session_url"]
    else:
        r = check(requests.post(UPLOAD + "/videos", params={"uploadType": "resumable", "part": "snippet,status"},
                                headers={**headers(), "X-Upload-Content-Length": str(size),
                                         "X-Upload-Content-Type": "video/mp4"}, json=metadata(sc), timeout=60), "Mulai upload")
        session = r.headers["Location"]
        db.x("INSERT OR REPLACE INTO uploads(run_id,session_url,title,category,created) VALUES(?,?,?,?,?)",
             ctx.run_id, session, sc["title"], sc["category"], time.time())
    if result is None:
        extra = {"Content-Range": f"bytes {offset}-{size - 1}/{size}"} if offset else {}
        r = requests.put(session, data=data[offset:], headers={**headers(), "Content-Type": "video/mp4", **extra}, timeout=900)
        if r.status_code == 308:
            raise NodeError("Upload belum lengkap; akan dilanjutkan")
        result = check(r, "Upload video").json()
    vid = result["id"]
    db.x("UPDATE uploads SET video_id=? WHERE run_id=?", vid, ctx.run_id)
    warnings = []
    try:
        check(requests.post(UPLOAD + "/thumbnails/set", params={"videoId": vid}, timeout=60,
                            headers={**headers(), "Content-Type": "image/jpeg"},
                            data=(ctx.dir / "thumbnail.jpg").read_bytes()), "Thumbnail")
    except Exception as e:
        warnings.append(str(e))
        ctx.log(f"Video terunggah, thumbnail gagal: {e}", "warn")
    return {"video_id": vid, "privacy": "private", "url": f"https://youtu.be/{vid}", "warnings": warnings}


def parse_publish_at(value):
    """'2026-12-15T19:00' (WIB) -> RFC3339 UTC; must be in the future."""
    if not value:
        return None
    t = dt.datetime.fromisoformat(value)
    t = t if t.tzinfo else t.replace(tzinfo=WIB)
    if t <= dt.datetime.now(dt.timezone.utc):
        raise ValueError("jadwal publikasi harus di masa depan")
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def schedule(ctx):
    up = ctx.need("upload")
    appr = db.one("SELECT * FROM approvals WHERE run_id=?", ctx.run_id)
    if not appr or appr["decision"] != "approve" or not appr["publish_at"]:
        return {"scheduled": False, "note": "Tetap private (tidak ada jadwal saat disetujui)"}
    when = appr["publish_at"]
    if dt.datetime.fromisoformat(when.replace("Z", "+00:00")) <= dt.datetime.now(dt.timezone.utc):
        raise NodeError("Jadwal sudah lewat; atur publikasi di YouTube Studio", True)
    r = check(requests.put(API + "/videos", params={"part": "status"}, headers=headers(), timeout=30, json={
        "id": up["video_id"], "status": {"privacyStatus": "private", "publishAt": when,
                                         "selfDeclaredMadeForKids": False}}), "Penjadwalan")
    if not r.json().get("status", {}).get("publishAt"):
        raise NodeError("YouTube tidak mengonfirmasi jadwal; periksa di Studio", True)
    db.x("UPDATE uploads SET publish_at=? WHERE run_id=?", when, ctx.run_id)
    return {"scheduled": True, "publish_at": when}


def analytics(ctx):
    videos = db.q("SELECT * FROM uploads WHERE video_id IS NOT NULL ORDER BY created DESC LIMIT 30")
    if not videos:
        return {"videos": [], "note": "Belum ada video yang diunggah"}
    out, today = [], dt.date.today()
    for v in videos:
        r = check(requests.get(ANALYTICS, headers=headers(), timeout=30, params={
            "ids": "channel==MINE", "filters": f"video=={v['video_id']}",
            "startDate": dt.date.fromtimestamp(v["created"]).isoformat(), "endDate": today.isoformat(),
            "metrics": "views,averageViewPercentage,averageViewDuration,likes,comments,shares"}), "Analytics")
        j = r.json()
        if not j.get("rows"):
            continue
        m = dict(zip([c["name"] for c in j["columnHeaders"]], j["rows"][0]))
        db.x("INSERT OR REPLACE INTO metrics VALUES(?,?,?)", v["video_id"], today.isoformat(), json.dumps(m))
        out.append({"video_id": v["video_id"], "title": v["title"], "category": v["category"], **m})
    return {"videos": out, "note": "CTR thumbnail belum diambil oleh integrasi ini"}


def optimize(ctx):
    videos = ctx.need("analytics")["videos"]
    if not videos:
        return {"insight": None, "note": "Belum ada data performa"}
    groups = {}
    for v in videos:
        groups.setdefault(v["category"], []).append(v)
    avg = lambda vs, k: sum(x.get(k, 0) for x in vs) / len(vs)
    ranked = sorted(groups.items(), key=lambda kv: -avg(kv[1], "views"))
    text = "Performa per kategori (rata-rata views / % ditonton): " + "; ".join(
        f"{c}: {avg(v, 'views'):.0f} / {avg(v, 'averageViewPercentage'):.0f}% ({len(v)} video)" for c, v in ranked)
    best = max(videos, key=lambda v: v.get("averageViewPercentage", 0))
    text += f". Retensi terbaik: '{best['title']}'."
    db.x("INSERT INTO insights(ts,text) VALUES(?,?)", time.time(), text)
    return {"insight": text}
