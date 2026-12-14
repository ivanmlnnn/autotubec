"""Voice Director: choose a narrator per category and synthesize Indonesian speech."""
import base64, hashlib, shutil
from pathlib import Path
import requests
from .config import env
from .engine import NodeError

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
VOICES = ["Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
          "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
          "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
          "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat"]
PROFILES = {
    "Mitologi Indonesia": ("Orus", "pendongeng yang epik dan mantap, tidak berlebihan"),
    "Legenda dan sejarah": ("Charon", "narator dokumenter sejarah yang berwibawa"),
    "Misteri dan fakta unik": ("Algenib", "pelan, dalam, misterius, dengan jeda"),
    "Tragedi alam": ("Schedar", "tenang, serius, dan empatik"),
    "Mitologi dunia": ("Orus", "epik dan sinematik, gaya bercerita"),
    "Edukasi dan storytelling": ("Achird", "jelas, ramah, seperti mengobrol"),
}


def profile(category, config):
    voice, style = PROFILES.get(category, ("Charon", "narator yang natural dan hangat"))
    chosen = config.get("voice", "auto")
    return (voice if chosen in ("", "auto") else chosen), (config.get("style") or style)


def engine_name():
    """Which engine will be used: gemini, piper, espeak-ng (draft only) or None."""
    want = env("TTS_PROVIDER")
    ready = {"gemini": bool(env("GEMINI_API_KEY")),
             "piper": bool(shutil.which(env("PIPER_BIN", "piper")) and env("PIPER_MODEL")
                           and Path(env("PIPER_MODEL")).is_file()),
             "espeak-ng": bool(shutil.which("espeak-ng"))}
    if want:
        return want if ready.get(want) else None
    return next((k for k, v in ready.items() if v), None)


def gemini(text, voice, style, out: Path):
    if not env("GEMINI_API_KEY"):
        raise NodeError("GEMINI_API_KEY belum diisi", True)
    if voice not in VOICES:
        raise NodeError(f"Suara tidak dikenal: {voice}", True)
    r = requests.post(GEMINI_URL.format(env("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")), timeout=180,
                      headers={"x-goog-api-key": env("GEMINI_API_KEY")}, json={
                          "contents": [{"role": "user", "parts": [
                              {"text": text, "speech_metadata": {"style": style}}]}],
                          "generationConfig": {"responseModalities": ["AUDIO"],
                                               "speechConfig": {"voiceConfig": {"voice": voice}}}})
    if r.status_code >= 400:
        raise NodeError(f"Gemini TTS HTTP {r.status_code}: {r.text[:300]}", r.status_code in (400, 401, 403, 404))
    try:
        data = base64.b64decode(r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
    except (KeyError, IndexError, ValueError):
        raise NodeError("Gemini TTS tidak mengembalikan audio")
    if data[:4] != b"RIFF":
        raise NodeError("Format audio Gemini tidak dikenal")
    out.write_bytes(data)


def cache_key(*parts):
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
