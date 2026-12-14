from . import content as c, media as m, youtube as y, voice
from .engine import NodeError


def approval(ctx):
    raise NodeError("Node approval hanya diselesaikan oleh manusia", True)


def N(fn, label, inputs, output, config=None):
    return {"fn": fn, "label": label, "in": inputs, "out": output, "config": config or {}}


REGISTRY = {
    "research": N(c.research, "Research Trends", "topik (opsional)", "kandidat tren",
                  {"category": ["", *c.CATEGORIES], "geo": "ID"}),
    "factcheck": N(c.factcheck, "Fact Checking", "kandidat", "sumber Wikipedia"),
    "idea": N(c.idea, "Idea Generation", "tren + sumber", "judul"),
    "script": N(c.script, "Script Writing", "judul + sumber", "adegan narasi"),
    "storyboard": N(c.storyboard, "Storyboard", "adegan", "shot list"),
    "character": N(c.character, "Character", "shot list", "desain tokoh"),
    "voiceover": N(m.voiceover, "Voice Director", "shot list + kategori", "narration.wav",
                   {"voice": ["auto", *voice.VOICES], "style": "", "speed": "1.0"}),
    "animate": N(m.animate, "3D Animation", "shot + tokoh + durasi", "animation.mp4",
                 {"renderer": ["auto", "landscape", "stickman", "blender"], "samples": "16"}),
    "subtitles": N(m.subtitles, "Subtitles", "narasi + durasi", "subtitles.ass"),
    "sfx": N(m.sfx, "Sound Effects", "durasi", "sfx.wav"),
    "music": N(m.music, "Background Music", "durasi", "music.wav"),
    "render": N(m.render, "Rendering", "animasi + audio + subtitle", "final.mp4"),
    "qc": N(m.qc, "Quality Control", "final.mp4", "hasil cek"),
    "approval": N(approval, "Human Approval", "video + QC", "keputusan"),
    "upload": N(y.upload, "YouTube Upload", "video disetujui", "video_id (private)"),
    "schedule": N(y.schedule, "Scheduling", "video_id", "publishAt"),
    "analytics": N(y.analytics, "Analytics", "video terunggah", "metrik"),
    "optimize": N(y.optimize, "Optimization", "metrik", "insight"),
}

EDGES = [("research", "factcheck"), ("factcheck", "idea"), ("idea", "script"), ("script", "storyboard"),
         ("storyboard", "character"), ("storyboard", "voiceover"), ("character", "animate"), ("voiceover", "animate"),
         ("voiceover", "subtitles"), ("voiceover", "sfx"), ("voiceover", "music"), ("animate", "render"),
         ("subtitles", "render"), ("sfx", "render"), ("music", "render"), ("render", "qc"), ("qc", "approval"),
         ("approval", "upload"), ("upload", "schedule"), ("schedule", "analytics"), ("analytics", "optimize")]

POS = {"research": (0, 1), "factcheck": (1, 1), "idea": (2, 1), "script": (3, 1), "storyboard": (4, 1),
       "character": (5, 0), "voiceover": (5, 1), "animate": (6, 0), "subtitles": (6, 1), "sfx": (6, 2), "music": (6, 3),
       "render": (7, 1), "qc": (8, 1), "approval": (9, 1), "upload": (10, 1), "schedule": (11, 1),
       "analytics": (12, 1), "optimize": (13, 1)}


def node(t, x, y):
    return {"id": t, "type": t, "x": 30 + x * 190, "y": 30 + y * 120, "config": {}}


DEFAULTS = {
    "Produksi Shorts": {"nodes": [node(t, *POS[t]) for t in REGISTRY], "edges": [list(e) for e in EDGES]},
    "Evaluasi Mingguan": {"nodes": [node("analytics", 0, 0), node("optimize", 1, 0)], "edges": [["analytics", "optimize"]]},
}
