import datetime as dt, json, subprocess, time
import pytest
from app import db, engine, youtube, content, server
from app.registry import REGISTRY


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RENDER_SCALE", "0.25")
    monkeypatch.setenv("RENDERER", "landscape")
    monkeypatch.setenv("ADMIN_PASSWORD", "rahasia-panjang-123")
    for k in ("LLM_BASE_URL", "LLM_MODEL", "PIPER_MODEL", "GOOGLE_CLIENT_ID", "SECRET_KEY"):
        monkeypatch.delenv(k, raising=False)
    server.seed()


def drain(reg=REGISTRY):
    while engine.step(reg, "test"):
        pass


def fake_registry(fns):
    return {k: {"fn": v, "config": {}} for k, v in fns.items()}


def make(reg, edges, cfg=None):
    graph = {"nodes": [{"id": k, "type": k, "config": cfg or {}} for k in reg], "edges": edges}
    wid = db.x("INSERT INTO workflows(name,graph,updated) VALUES('t',?,0)", json.dumps(graph))
    return engine.create_run(wid, {}, reg)


def status(rid):
    return db.one("SELECT status FROM runs WHERE id=?", rid)["status"]


def test_retry_then_success_and_history():
    calls = []

    def flaky(ctx):
        calls.append(1)
        if len(calls) < 3:
            raise engine.NodeError("sementara")
        return {"ok": 1}

    reg = fake_registry({"a": flaky})
    rid = make(reg, [], {"retry_delay": 0})
    drain(reg)
    assert status(rid) == "success" and len(calls) == 3
    assert [r["status"] for r in db.q("SELECT status FROM attempts")] == ["failed", "failed", "success"]


def test_permanent_failure_and_retry_from():
    state = {"fail": True}

    def a(ctx):
        if state["fail"]:
            raise engine.NodeError("config", permanent=True)
        return {}

    reg = fake_registry({"a": a, "b": lambda c: {}})
    rid = make(reg, [["a", "b"]])
    drain(reg)
    assert status(rid) == "failed" and db.one("SELECT attempts FROM node_runs WHERE node_id='a'")["attempts"] == 1
    state["fail"] = False
    engine.retry_from(rid, "a")
    drain(reg)
    assert status(rid) == "success"


def test_pause_resume_and_crash_recovery():
    reg = fake_registry({"a": lambda c: {}})
    rid = make(reg, [])
    engine.set_state(rid, "pause")
    drain(reg)
    assert status(rid) == "paused"
    engine.set_state(rid, "resume")
    assert engine.claim("dead-worker")  # claimed, then the process "dies"
    assert engine.recover() == 0
    assert engine.recover(now=time.time() + engine.LEASE + 1) == 1
    drain(reg)
    assert status(rid) == "success"


def test_graph_validation():
    with pytest.raises(ValueError):
        engine.validate_graph({"nodes": [{"id": "qc", "type": "qc"}, {"id": "render", "type": "render"}],
                               "edges": [["qc", "render"], ["render", "qc"]]}, REGISTRY)
    with pytest.raises(ValueError):
        engine.validate_graph({"nodes": [{"id": "x", "type": "shell"}], "edges": []}, REGISTRY)


def test_autopilot_two_slots_once():
    db.kv_set("autopilot", {"enabled": True, "times": ["09:00", "17:00"]})
    at = lambda h, m: dt.datetime(2026, 12, 15, h, m, tzinfo=youtube.WIB)
    assert len(server.autopilot_tick(at(9, 1))) == 1
    assert server.autopilot_tick(at(9, 2)) == []
    assert len(server.autopilot_tick(at(17, 0))) == 1


def test_auth_and_csrf():
    c = server.create_app(start_workers=False).test_client()
    assert c.get("/api/runs").status_code == 401
    assert c.post("/api/login", json={"password": "salah"}).status_code == 401
    token = c.post("/api/login", json={"password": "rahasia-panjang-123"}).json["csrf"]
    assert c.get("/api/state").status_code == 200
    assert c.post("/api/runs", json={"workflow_id": 1}).status_code == 403
    assert c.post("/api/runs", json={"workflow_id": 1}, headers={"X-CSRF": token}).status_code == 200
    assert c.get("/api/runs/1/files/secret.key").status_code == 404


SCRIPT = ("Gunung ini pernah mengubah dunia. " + " ".join(
    f"Kalimat contoh nomor {i} menceritakan bagian berikutnya dari kisah panjang ini." for i in range(1, 9)))


class Resp:
    def __init__(self, code=200, body=None, headers=None):
        self.status_code, self.body, self.headers, self.text = code, body or {}, headers or {}, ""

    def json(self):
        return self.body


def test_full_pipeline_real_render_stubbed_youtube(monkeypatch):
    """Real ffmpeg + renderer. Network is stubbed: this does NOT prove Google accepts the requests."""
    def offline(*a, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(content.requests, "get", offline)
    app = server.create_app(start_workers=False)
    c = app.test_client()
    head = {"X-CSRF": c.post("/api/login", json={"password": "rahasia-panjang-123"}).json["csrf"]}
    wid = db.one("SELECT id FROM workflows WHERE name='Produksi Shorts'")["id"]
    rid = c.post("/api/runs", headers=head, json={"workflow_id": wid, "title": "Uji Gunung", "script": SCRIPT}).json["id"]
    drain()
    d = c.get(f"/api/runs/{rid}").json
    assert d["status"] == "waiting_approval", [n for n in d["nodes"] if n["error"]]
    out = {n["type"]: n["output"] for n in d["nodes"]}
    path = db.data_dir() / "runs" / str(rid) / "final.mp4"
    streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "csv=p=0",
                              str(path)], capture_output=True, text=True).stdout
    assert "1080,1920" in streams and "audio" in streams
    assert out["qc"]["passed"] is False  # no Indonesian TTS in tests, and QC must say so
    assert c.post(f"/api/runs/{rid}/approve", headers=head, json={"approve": True}).status_code == 400
    future = (dt.datetime.now(youtube.WIB) + dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    r = c.post(f"/api/runs/{rid}/approve", headers=head,
               json={"approve": True, "override_qc": True, "publish_at": future})
    assert r.status_code == 200, r.json
    # not connected: upload must fail honestly
    drain()
    d = c.get(f"/api/runs/{rid}").json
    assert d["status"] == "failed" and "belum terhubung" in next(n["error"] for n in d["nodes"] if n["type"] == "upload")

    youtube.save_tokens({"access_token": "ya29.test", "refresh_token": "1//r", "expires_at": time.time() + 999})
    assert "ya29" not in db.kv_get("youtube_token")
    sent = []

    def post(url, **k):
        sent.append(("post", url, k))
        return Resp(headers={"Location": "https://upload.test/session"})

    def put(url, **k):
        sent.append(("put", url, k))
        return Resp(body={"status": {"publishAt": "x"}} if url.endswith("/videos") else {"id": "VID1"})

    monkeypatch.setattr(youtube.requests, "post", post)
    monkeypatch.setattr(youtube.requests, "put", put)
    monkeypatch.setattr(youtube.requests, "get", lambda *a, **k: Resp(body={"rows": []}))
    engine.retry_from(rid, "upload")
    drain()
    d = c.get(f"/api/runs/{rid}").json
    assert d["status"] == "success", [n for n in d["nodes"] if n["error"]]
    assert sent[0][2]["json"]["status"]["privacyStatus"] == "private"
    with pytest.raises(ValueError):
        engine.retry_from(rid, "render")
    engine.retry_from(rid, "upload")
    drain()
    assert sum(1 for m, u, _ in sent if u == "https://upload.test/session") == 1  # no double upload


def test_upload_blocked_without_approval_node():
    reg = dict(REGISTRY)
    reg.update({k: {**REGISTRY[k], "fn": (lambda c: {"file": "x", "passed": True, "title": "t"})} for k in ("render", "script", "qc")})
    graph = {"nodes": [{"id": k, "type": k, "config": {}} for k in ("render", "script", "qc", "upload")],
             "edges": [["render", "upload"], ["script", "upload"], ["qc", "upload"]]}
    wid = db.x("INSERT INTO workflows(name,graph,updated) VALUES('bypass',?,0)", json.dumps(graph))
    rid = engine.create_run(wid, {}, reg)
    drain(reg)
    assert "persetujuan" in db.one("SELECT error FROM node_runs WHERE run_id=? AND node_id='upload'", rid)["error"]


def test_dub_upload_and_gemini_adapter(monkeypatch, tmp_path):
    import base64, io
    from app import voice
    monkeypatch.setattr(content.requests, "get", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("offline")))
    c = server.create_app(start_workers=False).test_client()
    head = {"X-CSRF": c.post("/api/login", json={"password": "rahasia-panjang-123"}).json["csrf"]}
    tone = tmp_path / "tone.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=2",
                    "-ar", "24000", str(tone)], check=True)

    # Gemini request/response handling against a stubbed reply
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123456")
    sent = []

    def post(url, **k):
        sent.append(k["json"])
        audio = base64.b64encode(tone.read_bytes()).decode()
        return Resp(body={"candidates": [{"content": {"parts": [{"inlineData": {"data": audio}}]}}]})

    monkeypatch.setattr(voice.requests, "post", post)
    rid = c.post("/api/runs", headers=head, json={"workflow_id": 1, "script": "Satu kalimat. Dua kalimat.",
                 "hook": "Gunung ini bangun lagi.", "category": "Tragedi alam"}).json["id"]
    drain()
    d = c.get(f"/api/runs/{rid}").json
    out = {n["type"]: n["output"] for n in d["nodes"]}
    assert d["status"] == "waiting_approval", [n["error"] for n in d["nodes"]]
    assert out["voiceover"]["engine"] == "gemini" and out["voiceover"]["voice"] == "Schedar"
    assert len(sent) == 3 and sent[0]["contents"][0]["parts"][0]["text"] == "Gunung ini bangun lagi."

    # own recording replaces TTS and re-renders
    long = tmp_path / "rec.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=200:duration=32",
                    str(long)], check=True)
    bad = c.post(f"/api/runs/{rid}/dub", headers=head, data={"audio": (io.BytesIO(b"#EXTM3U\n/etc/passwd"), "a.mp3")})
    assert bad.status_code == 400
    ok = c.post(f"/api/runs/{rid}/dub", headers=head, data={"audio": (io.BytesIO(long.read_bytes()), "r.wav")})
    assert ok.status_code == 200, ok.json
    drain()
    d = c.get(f"/api/runs/{rid}").json
    out = {n["type"]: n["output"] for n in d["nodes"]}
    assert out["voiceover"]["engine"] == "rekaman" and out["qc"]["passed"], out["qc"]
    assert len(sent) == 3


def test_headless_producer(monkeypatch, tmp_path):
    from app import auto
    monkeypatch.setattr(content.requests, "get", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("offline")))
    monkeypatch.setenv("INPUT_SCRIPT", SCRIPT)
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:token-rahasia")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    sent = []

    class Ok:
        def raise_for_status(self):
            pass

    monkeypatch.setattr(auto.requests, "post", lambda url, **k: sent.append(url) or Ok())
    auto.main()
    assert (tmp_path / "out/video.mp4").stat().st_size > 10000
    assert [u.rsplit("/", 1)[1] for u in sent] == ["sendVideo", "sendMessage"]
    assert len(json.loads((db.data_dir() / "history.json").read_text())) == 1


def test_bank_needs_no_api_key():
    from app import auto
    items = json.loads(auto.BANK.read_text(encoding="utf-8"))
    for i in items:
        assert all(a in content.ACTIONS and s in content.SETTINGS for _, a, s, _act in i["scenes"]), i["id"]
        assert 70 <= sum(len(n.split()) for n, *_ in i["scenes"]) <= 120, i["id"]
    assert auto.next_from_bank([items[0]["title"]])["title"] == items[1]["title"]
    used = [i["title"] for i in items]
    again = auto.next_from_bank(used)  # exhausted: replay the oldest instead of failing
    assert again["title"] == items[0]["title"] and again["repeat"] is True


def test_director_and_every_world_renders():
    from app import director, landscape
    assert director.direct(["Gunung itu meletus.", "Lalu tsunami datang.", "Semua hening."], [None] * 3) == \
        ["volcano", "tsunami", "tsunami"]
    assert director.direct(["Apa saja."], [None], forced="temple") == ["temple"]
    assert set(director.SETTINGS) == set(landscape.WORLDS)
    r = landscape.Renderer(90, 160)
    frames = {s: r.frame(s, "push", .5, 1.0) for s in director.SETTINGS}
    for name, f in frames.items():
        assert f.shape == (160, 90, 3) and f.std() > 8, name
        assert (r.frame(name, "orbit_left", .9, 3.0) != f).any(), name


def test_every_act_moves_and_matches_story():
    from app import actors, director, landscape, auto
    import numpy as np
    assert director.act("Tsunami menyapu desa.", "tsunami") == "swept"
    assert director.act("Malin membatu di pantai.", "sea") == "stone"
    assert director.region("Kisah Medusa") == "greek"
    R = landscape.Renderer(90, 160)
    for name in actors.ACTS:
        base = dict(setting="village", act=name, region="nusantara")
        a, b = (landscape.compose(R, base, "push", .5, t) for t in (1.0, 1.4))
        plain = R.frame("village", "push", .5, 1.0, .08)
        assert np.abs(a - plain).mean() > 2, name
        assert np.abs(a - b).mean() > .05, name
    for item in json.loads(auto.BANK.read_text(encoding="utf-8")):
        assert all(s[3] in actors.ACTS for s in item["scenes"]), item["id"]


def test_regions_and_outfits():
    from app import actors, director
    assert director.region("Malin Kundang") == "minang"
    assert director.region("Komodo") == "ntt"
    assert director.region("Candi Prambanan") == "jawa"
    assert director.region("Gunung biasa") == "nusantara"
    for r in ("jawa", "minang", "ntt", "greek", "nusantara"):
        assert all(v in actors.OUTFITS for k, v in actors.cast(r).items() if k not in ("region", "variant"))


def test_reel_renderer_and_no_images_fallback(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from app import reel
    img = tmp_path / "a.jpg"
    Image.fromarray((np.random.default_rng(1).random((300, 200, 3)) * 255).astype("uint8")).save(img)
    monkeypatch.setattr(reel.aiimage, "fetch", lambda *a, **k: img)
    shots = [{"setting": "sea", "act": "watch"}, {"setting": "volcano", "act": "flee"}]
    out = reel.render(shots, [2.0, 2.0], tmp_path / "r.mp4", title="Tes", cache=tmp_path)
    assert out.stat().st_size > 5000
    monkeypatch.setattr(reel.aiimage, "fetch", lambda *a, **k: None)
    import pytest
    with pytest.raises(reel.NoImages):
        reel.render(shots, [2.0, 2.0], tmp_path / "r2.mp4", title="Tes", cache=tmp_path)
