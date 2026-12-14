"""HTTP API, auth, OAuth callback, autopilot scheduler."""
import datetime as dt, hmac, json, secrets, threading, time
from functools import wraps
from flask import Flask, jsonify, request, session, redirect, send_from_directory, abort
from . import db, engine, youtube, content, media, voice
from .config import env, secret_key, data_dir, redact
from .registry import REGISTRY, DEFAULTS

FILES = {"final.mp4", "thumbnail.jpg", "subtitles.ass", "narration.wav"}
DEFAULT_AUTOPILOT = {"enabled": False, "times": ["09:00", "17:00"]}


def seed():
    db.init()
    for name, graph in DEFAULTS.items():
        if not db.one("SELECT id FROM workflows WHERE name=?", name):
            db.x("INSERT INTO workflows(name,graph,updated) VALUES(?,?,?)", name, json.dumps(graph), time.time())


def autopilot_tick(now=None):
    now = now or dt.datetime.now(youtube.WIB)
    cfg = db.kv_get("autopilot", DEFAULT_AUTOPILOT)
    jobs = []
    if cfg["enabled"]:
        for i, t in enumerate(cfg["times"]):
            h, m = map(int, t.split(":"))
            late = (now - now.replace(hour=h, minute=m, second=0, microsecond=0)).total_seconds()
            if 0 <= late < 3600:
                cat = content.CATEGORIES[(now.toordinal() * len(cfg["times"]) + i) % len(content.CATEGORIES)]
                jobs.append((f"{now.date()} {t}", "Produksi Shorts", {"category": cat}))
        if now.weekday() == 0 and now.hour == 8:
            jobs.append((f"{now.date()} weekly", "Evaluasi Mingguan", {}))
    made = []
    for slot, name, run_input in jobs:
        wf = db.one("SELECT id FROM workflows WHERE name=?", name)
        with db.db(write=True) as c:
            fresh = c.execute("INSERT OR IGNORE INTO slots(slot) VALUES(?)", (slot,)).rowcount
        if fresh and wf:
            rid = engine.create_run(wf["id"], run_input, REGISTRY)
            db.x("UPDATE slots SET run_id=? WHERE slot=?", rid, slot)
            made.append(rid)
    return made


def create_app(start_workers=True):
    password = env("ADMIN_PASSWORD")
    if len(password) < 10:
        raise SystemExit("ADMIN_PASSWORD wajib diisi, minimal 10 karakter")
    seed()
    app = Flask(__name__, static_folder=None)
    app.secret_key = secret_key()
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=25_000_000,
                      SESSION_COOKIE_SECURE=env("PUBLIC_URL").startswith("https://"),
                      PERMANENT_SESSION_LIFETIME=dt.timedelta(hours=12))
    failures = []

    def auth(f):
        @wraps(f)
        def wrapper(*a, **k):
            if not session.get("user"):
                return jsonify(error="belum login"), 401
            if request.method != "GET" and not hmac.compare_digest(
                    request.headers.get("X-CSRF", "").encode(), session.get("csrf", "-").encode()):
                return jsonify(error="CSRF token tidak valid"), 403
            return f(*a, **k)
        return wrapper

    def body():
        b = request.get_json(silent=True)
        if not isinstance(b, dict):
            raise ValueError("body harus JSON object")
        return b

    @app.errorhandler(ValueError)
    @app.errorhandler(KeyError)
    @app.errorhandler(TypeError)
    @app.errorhandler(engine.NodeError)
    def bad(e):
        return jsonify(error=redact(e)), 400

    @app.after_request
    def secure(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'"
        return r

    @app.get("/")
    def index():
        return send_from_directory(media.ROOT / "app/static", "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(media.ROOT / "app/static", name)

    @app.post("/api/login")
    def login():
        now = time.time()
        failures[:] = [t for t in failures if now - t < 300]
        if len(failures) >= 10:
            return jsonify(error="terlalu banyak percobaan, tunggu 5 menit"), 429
        if not hmac.compare_digest(str(body().get("password", "")).encode(), password.encode()):
            failures.append(now)
            return jsonify(error="password salah"), 401
        session.clear()
        session.permanent = True
        session.update(user="admin", csrf=secrets.token_urlsafe(24))
        return jsonify(csrf=session["csrf"])

    @app.post("/api/logout")
    @auth
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/state")
    @auth
    def state():
        tts = voice.engine_name()
        import shutil
        return jsonify(
            csrf=session["csrf"], categories=content.CATEGORIES,
            types={k: {x: v[x] for x in ("label", "in", "out", "config")} for k, v in REGISTRY.items()},
            integrations={
                "LLM": env("LLM_MODEL") if content.llm_ready() else None,
                "TTS": tts, "Blender": shutil.which(env("BLENDER_BIN", "blender")),
                "YouTube API key (tren)": bool(env("YOUTUBE_API_KEY")) or None,
                "Google OAuth client": youtube.configured() or None,
                "Channel YouTube (terverifikasi)": db.kv_get("youtube_channel")},
            autopilot=db.kv_get("autopilot", DEFAULT_AUTOPILOT),
            insight=(db.one("SELECT text FROM insights ORDER BY id DESC LIMIT 1") or {}).get("text"))

    @app.get("/api/workflows")
    @auth
    def workflows():
        return jsonify([{**w, "graph": json.loads(w["graph"])} for w in db.q("SELECT * FROM workflows ORDER BY id")])

    @app.route("/api/workflows", methods=["POST"], defaults={"wid": None})
    @app.route("/api/workflows/<int:wid>", methods=["PUT"])
    @auth
    def save_workflow(wid):
        b = body()
        name = str(b["name"]).strip()[:80]
        if not name:
            raise ValueError("nama wajib diisi")
        engine.validate_graph(b["graph"], REGISTRY)
        if wid is None:
            wid = db.x("INSERT INTO workflows(name,graph,updated) VALUES(?,?,?)", name, json.dumps(b["graph"]), time.time())
        else:
            db.x("UPDATE workflows SET name=?,graph=?,updated=? WHERE id=?", name, json.dumps(b["graph"]), time.time(), wid)
        return jsonify(id=wid)

    @app.get("/api/runs")
    @auth
    def runs():
        out = db.q("SELECT r.id,r.status,r.created,r.input,w.name,"
                   "(SELECT COUNT(*) FROM node_runs n WHERE n.run_id=r.id AND n.status='success') done,"
                   "(SELECT COUNT(*) FROM node_runs n WHERE n.run_id=r.id) total "
                   "FROM runs r LEFT JOIN workflows w ON w.id=r.workflow_id ORDER BY r.id DESC LIMIT 50")
        return jsonify(out)

    @app.post("/api/runs")
    @auth
    def new_run():
        b = body()
        limits = {"hook": 150, "setting": 20, "style": 20, "topic": 200, "title": 100, "script": 3000, "category": 60, "description": 2000}
        run_input = {k: str(b[k]).strip()[:n] for k, n in limits.items() if b.get(k)}
        return jsonify(id=engine.create_run(int(b["workflow_id"]), run_input, REGISTRY))

    @app.get("/api/runs/<int:rid>")
    @auth
    def run_detail(rid):
        run = db.one("SELECT * FROM runs WHERE id=?", rid)
        if not run:
            abort(404)
        nodes = db.q("SELECT node_id,type,status,attempts,output,error,started,finished FROM node_runs WHERE run_id=?", rid)
        for n in nodes:
            n["output"] = json.loads(n["output"]) if n["output"] else None
        folder = data_dir() / "runs" / str(rid)
        return jsonify(
            id=rid, status=run["status"], input=json.loads(run["input"]), graph=json.loads(run["graph"]), nodes=nodes,
            logs=db.q("SELECT node_id,ts,level,message FROM logs WHERE run_id=? ORDER BY id DESC LIMIT 300", rid)[::-1],
            history=db.q("SELECT node_id,attempt,status,error,started,finished FROM attempts WHERE run_id=? ORDER BY id", rid),
            approval=db.one("SELECT decision,note,publish_at,ts FROM approvals WHERE run_id=?", rid),
            files=sorted(f for f in FILES if (folder / f).exists()))

    @app.post("/api/runs/<int:rid>/<any(pause,resume,cancel):action>")
    @auth
    def control(rid, action):
        engine.set_state(rid, action)
        return jsonify(ok=True)

    @app.post("/api/runs/<int:rid>/retry")
    @auth
    def retry(rid):
        engine.retry_from(rid, str(body()["node"]))
        return jsonify(ok=True)

    @app.post("/api/runs/<int:rid>/approve")
    @auth
    def approve(rid):
        b = body()
        approved = b.get("approve") is True
        out = {r["type"]: json.loads(r["output"] or "{}") for r in
               db.q("SELECT type,output FROM node_runs WHERE run_id=? AND status='success'", rid)}
        sha = out.get("render", {}).get("sha256")
        override = b.get("override_qc") is True
        if approved:
            if not sha:
                raise ValueError("tidak ada video hasil render untuk disetujui")
            if not out.get("qc", {}).get("passed") and not override:
                raise ValueError("QC gagal. Perbaiki, atau centang override jika sudah Anda tonton.")
        publish_at = youtube.parse_publish_at(b.get("publish_at")) if approved else None
        engine.approve(rid, approved, str(b.get("note", ""))[:500], sha, override, publish_at)
        return jsonify(ok=True)

    @app.post("/api/runs/<int:rid>/dub")
    @auth
    def dub(rid):
        '''Use the user's own recording as the voiceover, then re-render.'''
        node = db.one("SELECT node_id FROM node_runs WHERE run_id=? AND type='voiceover'", rid)
        f = request.files.get("audio")
        if not node or not f:
            raise ValueError("run tidak punya node suara, atau file kosong")
        if db.one("SELECT 1 FROM node_runs WHERE run_id=? AND status='running'", rid):
            raise ValueError("tunggu node yang sedang berjalan selesai")
        if db.one("SELECT 1 FROM uploads WHERE run_id=? AND video_id IS NOT NULL", rid):
            raise ValueError("video sudah diunggah; buat run baru")
        folder = data_dir() / "runs" / str(rid)
        folder.mkdir(parents=True, exist_ok=True)
        src, tmp = folder / "dub_source", folder / "dub.part.wav"
        f.save(src)
        try:
            # demuxer whitelist: a playlist disguised as audio must not make ffmpeg open other files
            media.run(["ffmpeg", "-y", "-loglevel", "error", "-protocol_whitelist", "file",
                       "-format_whitelist", "wav,mp3,mov,ogg,matroska,flac,aac,amr", "-i", src, "-vn",
                       "-ar", media.SR, "-ac", 1, "-sample_fmt", "s16", tmp], timeout=120)
            seconds = len(media.read_wav(tmp)) / media.SR
            if not 5 <= seconds <= 90:
                raise ValueError(f"rekaman harus 5-90 detik (ini {seconds:.0f} detik)")
            tmp.replace(folder / "dub.wav")
        finally:
            src.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
        engine.retry_from(rid, node["node_id"])
        return jsonify(seconds=round(seconds, 1))

    @app.post("/api/tts/preview")
    @auth
    def preview():
        b = body()
        name, style = voice.profile(str(b.get("category", "")), {"voice": str(b.get("voice") or "auto"),
                                                                 "style": str(b.get("style", ""))[:200]})
        text = str(b.get("text") or "Di balik gunung ini tersimpan sebuah rahasia.")[:200]
        out = data_dir() / f"preview_{voice.cache_key(name, style, text)}.wav"
        if not out.exists():
            voice.gemini(text, name, style, out)
        return send_from_directory(out.parent, out.name)

    @app.get("/api/runs/<int:rid>/files/<name>")
    @auth
    def files(rid, name):
        if name not in FILES:
            abort(404)
        return send_from_directory(data_dir() / "runs" / str(rid), name, conditional=True)

    @app.get("/oauth/start")
    @auth
    def oauth_start():
        if not youtube.configured():
            raise ValueError("Isi GOOGLE_CLIENT_ID dan GOOGLE_CLIENT_SECRET dulu")
        session["oauth_state"] = secrets.token_urlsafe(24)
        return redirect(youtube.auth_url(session["oauth_state"]))

    @app.get("/oauth/callback")
    @auth
    def oauth_callback():
        expected = session.pop("oauth_state", None)
        if not expected or request.args.get("state") != expected or not request.args.get("code"):
            raise ValueError("OAuth state tidak valid atau dibatalkan")
        youtube.exchange(request.args["code"])
        return redirect("/")

    @app.post("/api/youtube/<any(verify,disconnect):action>")
    @auth
    def yt(action):
        if action == "disconnect":
            youtube.disconnect()
            return jsonify(ok=True)
        return jsonify(youtube.verify())

    @app.put("/api/autopilot")
    @auth
    def autopilot():
        b = body()
        times = [dt.datetime.strptime(str(t).strip(), "%H:%M").strftime("%H:%M") for t in b["times"]]
        if not 1 <= len(set(times)) <= 4:
            raise ValueError("isi 1 sampai 4 jam berbeda")
        enabled = b.get("enabled") is True
        if enabled and not content.llm_ready():
            raise ValueError("Autopilot butuh LLM (LLM_BASE_URL, LLM_MODEL)")
        db.kv_set("autopilot", {"enabled": enabled, "times": sorted(set(times))})
        return jsonify(ok=True)

    if start_workers:
        stop = threading.Event()
        for _ in range(max(1, int(env("WORKERS", "1")))):
            threading.Thread(target=engine.worker_loop, args=(REGISTRY, stop), daemon=True).start()

        def scheduler():
            while not stop.wait(30):
                try:
                    autopilot_tick()
                except Exception as e:
                    print("scheduler error:", redact(e))

        threading.Thread(target=scheduler, daemon=True).start()
    return app
