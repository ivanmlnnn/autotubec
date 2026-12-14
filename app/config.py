import os, re, secrets
from pathlib import Path


def env(name, default=""):
    return os.environ.get(name, default).strip()


def data_dir() -> Path:
    p = Path(env("DATA_DIR", "data")).resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def secret_key() -> str:
    if env("SECRET_KEY"):
        return env("SECRET_KEY")
    f = data_dir() / "secret.key"
    if not f.exists():
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as h:
            h.write(secrets.token_hex(32))
    return f.read_text().strip()


SECRET_NAMES = ("TELEGRAM_BOT_TOKEN", "ADMIN_PASSWORD", "SECRET_KEY", "LLM_API_KEY", "GEMINI_API_KEY", "YOUTUBE_API_KEY", "GOOGLE_CLIENT_SECRET")


def redact(text) -> str:
    text = str(text)
    for n in SECRET_NAMES:
        v = env(n)
        if len(v) >= 6:
            text = text.replace(v, "***")
    return re.sub(r"(ya29\.|1//|Bearer |[?&](?:key|access_token|upload_id)=)[\w\-.]+", r"\1***", text)
