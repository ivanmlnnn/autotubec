"""Voiceover, animation, subtitles, SFX, music, final render, QC."""
import hashlib, json, re, shutil, subprocess, wave
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from . import render3d, voice, landscape, director
from .config import env
from .engine import NodeError

SR = 44100
ROOT = Path(__file__).resolve().parent.parent


def run(cmd, **kw):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if p.returncode:
        raise NodeError(f"{Path(str(cmd[0])).name} gagal: {p.stderr[-500:]}")
    return p


def probe(path):
    return json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]).stdout)


def write_wav(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def to_wav(src, dst, speed=1.0):
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vn", "-af", f"atempo={speed}", "-ar", SR, "-ac", 1,
         "-sample_fmt", "s16", dst])


def voiceover(ctx):
    shots = ctx.need("storyboard")["shots"]
    dub = ctx.dir / "dub.wav"
    if dub.exists():  # the user's own recording wins over any TTS
        audio = read_wav(dub)
        total = len(audio) / SR
        words = [len(s["narration"].split()) for s in shots]
        durations = [total * w / sum(words) for w in words]
        write_wav(ctx.dir / "narration.wav", audio)
        return {"engine": "rekaman", "narrated": True, "durations": durations, "seconds": round(total, 2)}
    engine = voice.engine_name()
    name, style = voice.profile(ctx.need("script")["category"], ctx.config)
    # Piper gets a slightly calmer default delivery; an explicit workflow speed still overrides it.\n    default_speed = 0.96 if engine == "piper" else 1.0\n    speed = max(.8, min(1.2, float(ctx.config.get("speed") or default_speed)))
    if not engine:
        ctx.log("Tidak ada TTS. Video dibuat TANPA suara: isi GEMINI_API_KEY atau unggah rekaman.", "warn")
    category = ctx.need("script")["category"]
    if engine == "edge":  # natural neural voice; if the service is unreachable, fall back to Piper (one voice per video)
        try:
            voice.edge("Tes suara.", category, ctx.config, ctx.dir / "edge_probe.mp3")
        except Exception as e:
            engine = "piper" if (shutil.which(env("PIPER_BIN", "piper")) and env("PIPER_MODEL")) else None
            ctx.log(f"Suara edge tidak bisa dipakai ({type(e).__name__}); pakai {engine or 'tanpa suara'}", "warn")
    def synth(engine):
      parts, durations = [], []
      for s in shots:
          if engine:
              raw = ctx.dir / f"tts_{voice.cache_key(engine, name, style, s['narration'])}_raw.wav"
              wav = ctx.dir / f"tts_{s['index']}.wav"
              if not raw.exists():  # cached so a retry does not spend quota again
                  tmp = raw.with_suffix(".part.wav")
                  if engine == "edge":
                      voice.edge(s["narration"], category, ctx.config, tmp)
                  elif engine == "gemini":
                      voice.gemini(s["narration"], name, style, tmp)
                  elif engine == "piper":
                      run([shutil.which(env("PIPER_BIN", "piper")), "--model", env("PIPER_MODEL"), "--output_file", tmp],
                          input=s["narration"])
                  else:
                      run([shutil.which("espeak-ng"), "-v", "id", "-s", "150", "-w", tmp, "--", s["narration"]])
                  tmp.replace(raw)
              to_wav(raw, wav, speed)
              audio = np.concatenate([read_wav(wav), np.zeros(int(SR * .2))])
          else:
              audio = np.zeros(int(SR * s["estimate"]))
          parts.append(audio)
          durations.append(len(audio) / SR)
      return parts, durations

    try:
        parts, durations = synth(engine)
    except Exception as e:
        if engine != "edge":
            raise
        for f in ctx.dir.glob("tts_*_raw.part.wav"):
            f.unlink()
        engine = "piper" if (shutil.which(env("PIPER_BIN", "piper")) and env("PIPER_MODEL")) else None
        ctx.log(f"Suara edge gagal di tengah jalan ({type(e).__name__}); seluruh narasi diulang dengan {engine or 'tanpa suara'}", "warn")
        parts, durations = synth(engine)
    write_wav(ctx.dir / "narration.wav", np.concatenate(parts))
    voice_label = name if engine == "gemini" else ("id_ID-news_tts-medium (pria)" if engine == "piper" else ("id-ID-ArdiNeural (pria)" if engine == "edge" else None))\n    return {"engine": engine, "voice": voice_label, "narrated": bool(engine),
            "durations": durations, "seconds": round(sum(durations), 2)}


def animate(ctx):
    shots, chars = ctx.need("storyboard")["shots"], ctx.need("character")["characters"]
    durations = ctx.need("voiceover")["durations"]
    if sum(durations) > 90:
        raise NodeError("Naskah terlalu panjang (lebih dari 90 detik). Perpendek lalu jalankan ulang.", True)
    out = ctx.dir / "animation.mp4"
    mode = ctx.config.get("renderer", "auto")
    if mode == "auto":
        if ctx.input.get("style") == "stickman":
            mode = "stickman"
        else:
            want = env("RENDERER", "reel")
            if want == "reel":
                mode = "reel"
            else:
                try:
                    import bpy  # noqa: F401
                    mode = "film" if want == "film" else "landscape"
                except Exception:
                    mode = "landscape"
    progress = lambda i, n: ctx.log(f"Adegan {i}/{n} selesai")
    if mode == "reel":
        from . import reel

        def proc_frame(shot, n):
            R = landscape.Renderer(540, 960)
            return landscape.compose(R, shot, "push", .5, 0.0)
        try:
            reel.render(shots, durations, out, progress, title=ctx.need("script")["title"], cache=ctx.dir,
                        log=ctx.log, fallback_frame=proc_frame)
            return {"renderer": "reel-ai", "file": out.name, "settings": [s["setting"] for s in shots]}
        except reel.NoImages as e:
            ctx.log(f"{e}; pindah ke renderer 3D lokal", "warn")
            try:
                import bpy  # noqa: F401
                mode = "film"
            except Exception:
                mode = "landscape"
    if mode == "film":
        from blender import film  # noqa: real 3D (bpy + Cycles)
        film.render(shots, durations, out, progress)
        return {"renderer": "film-3d-bpy", "file": out.name, "settings": [s["setting"] for s in shots]}
    if mode == "landscape":
        landscape.render(shots, durations, out, progress)
        return {"renderer": "lanskap-3d", "file": out.name, "settings": [s["setting"] for s in shots]}
    shots = [{**s, "setting": director.SIMPLE.get(s["setting"], s["setting"])} for s in shots]
    blender = shutil.which(env("BLENDER_BIN", "blender"))
    if mode == "blender" and not blender:
        raise NodeError("Blender tidak ditemukan (BLENDER_BIN)", True)
    if blender and mode == "blender":
        frames = ctx.dir / "frames"
        shutil.rmtree(frames, ignore_errors=True)
        frames.mkdir()
        job = ctx.dir / "blender_job.json"
        job.write_text(json.dumps({"shots": shots, "durations": durations, "characters": chars, "fps": 24,
                                   "samples": int(float(ctx.config.get("samples", 16))), "app_root": str(ROOT)}))
        run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", ROOT / "blender/stickman.py",
             "--", job, frames])
        run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", 24, "-i", frames / "%06d.png",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", out])
        shutil.rmtree(frames)
        return {"renderer": "blender", "file": out.name}
    render3d.render(shots, durations, chars, out, progress)
    return {"renderer": "builtin-3d", "file": out.name}


def _ts(t):
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: S,Roboto,88,&H00FFFFFF,&H00101010,&H80000000,-1,1,8,3,2,70,70,340
Style: Hook,Roboto,104,&H0000E6FF,&H00101010,&H80000000,-1,1,9,3,2,60,60,340

[Events]
Format: Layer, Start, End, Style, Text
"""


def subtitles(ctx):
    shots, durations = ctx.need("storyboard")["shots"], ctx.need("voiceover")["durations"]
    lines, t = [], 0.0
    for index, (s, dur) in enumerate(zip(shots, durations)):
        words = re.sub(r"[{}\\]", "", s["narration"]).split()
        chunks = [words[i:i + 3] for i in range(0, len(words), 3)]
        total = sum(len(" ".join(c)) for c in chunks) or 1
        for c in chunks:
            d = dur * len(" ".join(c)) / total
            lines.append(f"Dialogue: 0,{_ts(t)},{_ts(t + d)},{'Hook' if index == 0 else 'S'},{{\\fad(40,0)\\fscx88\\fscy88\\t(0,140,\\fscx100\\fscy100)}}{' '.join(c).upper()}")
            t += d
    (ctx.dir / "subtitles.ass").write_text(ASS_HEAD + "\n".join(lines) + "\n", encoding="utf-8")
    return {"file": "subtitles.ass", "cues": len(lines)}


def sfx(ctx):
    """Sound design locked to the picture cuts: hook hit, swept whooshes on slides/zooms, sub-boom on flashes."""
    import math
    from . import reel
    durations = ctx.need("voiceover")["durations"]
    track = np.zeros(int(SR * sum(durations)) + SR)
    rng = np.random.default_rng(ctx.run_id)

    def put(at, fx):
        i = max(0, int(SR * at))
        j = min(len(track), i + len(fx))
        track[i:j] += fx[:j - i]

    def whoosh(n, vol, up=True):
        x = np.linspace(0, 1, n)
        noise = rng.uniform(-1, 1, n)
        out = np.zeros(n)
        k = 4
        for b in range(k):  # crude swept band: moving average length shrinks (brighter) over time
            w = int(40 - 30 * (x[n // 2] if up else 1 - x[n // 2]) - 4 * b) or 2
            out += np.convolve(noise, np.ones(max(2, w)) / max(2, w), "same") / k
        return out * np.sin(np.pi * x) ** 2 * vol

    def boom(n, vol):
        x = np.linspace(0, 1, n)
        return np.sin(2 * np.pi * (70 - 45 * x) * x * .5) * np.exp(-6 * x) * vol

    t = 0.0
    boundaries = []
    for dur in durations:
        parts = max(1, math.ceil(dur / reel.CLIP_MAX - .05))
        for j in range(parts):
            boundaries.append(t + dur * j / parts)
        t += dur
    put(0.0, boom(int(SR * .8), .6))  # hook hit
    for c, at in enumerate(boundaries[1:]):
        kind = ["dissolve", "zoom", "slide", "dissolve", "flash"][c % 5]
        if kind == "dissolve":
            put(at - .3, whoosh(int(SR * .5), .08))
        elif kind == "flash":
            put(at - .12, boom(int(SR * .6), .4))
            put(at - .25, whoosh(int(SR * .4), .15))
        else:
            put(at - .25, whoosh(int(SR * .45), .2))
    write_wav(ctx.dir / "sfx.wav", track)
    return {"file": "sfx.wav", "source": "disintesis lokal, dikunci ke potongan gambar", "cuts": len(boundaries)}


def music(ctx):
    n = int(SR * sum(ctx.need("voiceover")["durations"])) + 1
    chords = [(220, 261.6, 329.6), (174.6, 220, 261.6), (196, 246.9, 293.7), (164.8, 196, 246.9)]
    out = np.zeros(n)
    bar = SR * 4
    for k, start in enumerate(range(0, n, bar)):
        size = min(bar, n - start)
        ts = np.arange(size) / SR
        fade = np.minimum(1, ts / .6) * np.clip((size / SR - ts) / .6, 0, 1)
        out[start:start + size] = sum(np.sin(2 * np.pi * f * ts) + .35 * np.sin(2 * np.pi * f * .5 * ts) for f in chords[k % 4]) / 4 * fade * (.75 + .25 * np.sin(2 * np.pi * ts / 4))
    write_wav(ctx.dir / "music.wav", out * .22)
    return {"file": "music.wav", "source": "disintesis lokal (orisinal)"}


def render(ctx):
    for name in ("animate", "subtitles", "sfx", "music"):
        ctx.need(name)
    vo = ctx.need("voiceover")
    total = sum(vo["durations"])
    if vo["narrated"]:
        # clear speech first: cleanup + compress + presence, music low-passed and ducked hard under the voice
        mix = ("[1:a]highpass=f=90,acompressor=threshold=0.08:ratio=3:attack=5:release=120,"
               "equalizer=f=3200:t=q:w=1:g=3,volume=1.5,asplit=2[v][key];"
               "[3:a]lowpass=f=1500,volume=.55[mu];[mu][key]sidechaincompress=threshold=0.015:ratio=12:attack=15:release=450[m];"
               "[2:a]lowpass=f=4500,volume=.5[fx];"
               "[v][fx][m]amix=inputs=3:duration=first:normalize=0,")
    else:
        mix = "[1:a]anullsink;[2:a]lowpass=f=4500,volume=.5[fx];[3:a]lowpass=f=1500[mu];[fx][mu]amix=inputs=2:duration=longest:normalize=0,"
    mix += "loudnorm=I=-14:TP=-1.5:LRA=7,aresample=48000[a]"
    out = ctx.dir / "final.mp4"
    # relative filenames with cwd: the ass filter cannot take arbitrary paths safely
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", "animation.mp4", "-i", "narration.wav", "-i", "sfx.wav",
         "-i", "music.wav", "-filter_complex",
         "[0:v]scale=1080:1920:flags=lanczos,fps=30,ass=subtitles.ass[vout];" + mix,
         "-map", "[vout]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-t", f"{total:.3f}", "-movflags", "+faststart", out.name], cwd=ctx.dir)
    make_thumbnail(out, ctx.need("script")["title"], ctx.dir / "thumbnail.jpg")
    return {"file": out.name, "sha256": hashlib.sha256(out.read_bytes()).hexdigest()}


def make_thumbnail(video, title, out):
    frame = out.with_name("frame.png")
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.5", "-i", video, "-frames:v", "1", "-vf", "scale=720:1280", frame])
    img = Image.open(frame).convert("RGB")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(env("FONT_BOLD", "DejaVuSans-Bold.ttf"), 64)
    except OSError:
        font = ImageFont.load_default(64)
    lines, cur = [], ""
    for w in title.split():
        if cur and d.textlength(f"{cur} {w}", font=font) > 640:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    for i, line in enumerate((lines + [cur])[:4]):
        d.text((360, 130 + i * 78), line, font=font, anchor="mm", fill=(255, 230, 60), stroke_width=6, stroke_fill=(0, 0, 0))
    img.save(out, quality=90)
    frame.unlink()


GREETING = re.compile(r"\W*(halo|hai|hello|selamat|assalamu|di video ini|kali ini|welcome)\b", re.I)


def qc(ctx):
    r = ctx.need("render")
    info = probe(ctx.dir / r["file"])
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    dur = float(info["format"]["duration"])
    sc, vo = ctx.need("script"), ctx.need("voiceover")
    hook = sc["scenes"][0]["narration"]
    checks = [
        ("Resolusi 1080x1920", v["width"] == 1080 and v["height"] == 1920, True),
        (f"Durasi 30-60 detik ({dur:.1f}s)", 30 <= dur <= 60.5, True),
        ("Ada audio", any(s["codec_type"] == "audio" for s in info["streams"]), True),
        (f"Dubbing Indonesia ({vo['engine'] or 'tidak ada suara'})", vo["engine"] in ("gemini", "edge", "piper", "rekaman"), True),
        ("Pembuka tanpa salam/perkenalan", not GREETING.match(hook), False),
        ("Subtitle terpasang", ctx.need("subtitles")["cues"] > 0, True),
        (f"Hook singkat ({len(hook.split())} kata)", len(hook.split()) <= 10, False),
        ("Sumber fakta tersedia", ctx.need("factcheck")["verified_sources"], False),
        ("Klaim diperiksa terhadap sumber", sc["claims_checked"] and not sc["unsupported_claims"], False),
    ]
    out = [{"check": n, "ok": bool(ok), "critical": c} for n, ok, c in checks]
    return {"checks": out, "passed": all(x["ok"] for x in out if x["critical"]),
            "unsupported_claims": sc["unsupported_claims"]}
