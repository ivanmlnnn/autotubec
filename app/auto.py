"""Headless production of ONE video (for GitHub Actions or cron). Stops at human approval and delivers the file."""
import json, os, random, shutil, sys, time
from pathlib import Path
import requests
from . import db, engine, content, offline_story
from .config import env, data_dir, redact
from .registry import REGISTRY
from .server import seed


def produce(run_input, timeout=8400):
    seed()
    wid = db.one("SELECT id FROM workflows WHERE name='Produksi Shorts'")["id"]
    rid = engine.create_run(wid, run_input, REGISTRY)
    end = time.time() + timeout
    while time.time() < end:
        engine.recover()
        if not engine.step(REGISTRY, "auto"):
            if db.one("SELECT status FROM runs WHERE id=?", rid)["status"] not in ("queued", "running"):
                break
            time.sleep(2)
    status = db.one("SELECT status FROM runs WHERE id=?", rid)["status"]
    if status != "waiting_approval":
        errors = db.q("SELECT node_id,error FROM node_runs WHERE run_id=? AND error IS NOT NULL", rid)
        raise RuntimeError(f"Produksi berhenti ({status}): " + "; ".join(f"{e['node_id']}: {e['error']}" for e in errors))
    return rid, {r["type"]: json.loads(r["output"] or "{}") for r in
                 db.q("SELECT type,output FROM node_runs WHERE run_id=? AND status='success'", rid)}


def describe(out):
    sc, qc = out["script"], out["qc"]
    failed = [c["check"] for c in qc["checks"] if not c["ok"]]
    return "\n".join([f"JUDUL: {sc['title']}", "", f"DESKRIPSI:\n{sc.get('description', '')}", "",
                      "TAG: " + ", ".join(str(t) for t in sc.get("tags", [])), "",
                      "QC: " + ("LOLOS" if qc["passed"] else "GAGAL"), *[f"- {f}" for f in failed],
                      *[f"- klaim tanpa sumber: {c}" for c in qc["unsupported_claims"]]])


def telegram(video, text):
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return False
    base = f"https://api.telegram.org/bot{token}/"
    try:
        with open(video, "rb") as f:
            requests.post(base + "sendVideo", data={"chat_id": chat, "supports_streaming": True},
                          files={"video": f}, timeout=300).raise_for_status()
        requests.post(base + "sendMessage", data={"chat_id": chat, "text": text[:4000]}, timeout=60).raise_for_status()
    except requests.RequestException as e:
        raise RuntimeError(f"Kirim Telegram gagal ({getattr(e.response, 'status_code', 'jaringan')})") from None
    return True


BANK = Path(__file__).resolve().parent.parent / "content/naskah.json"


def next_from_bank(used):
    items = json.loads(BANK.read_text(encoding="utf-8"))
    fresh = [i for i in items if i["title"] not in used]
    if fresh:
        item, repeat = fresh[0], False
    else:
        item, repeat = min(items, key=lambda i: max(n for n, t in enumerate(used) if t == i["title"])), True
        print("::warning title=Naskah diulang::Stok naskah habis, memutar ulang " + item["title"])
    return {"title": item["title"], "category": item["category"], "scenes": item["scenes"],
            "script": " ".join(s[0] for s in item["scenes"]), "repeat": repeat}


def main():
    history = data_dir() / "history.json"
    titles = json.loads(history.read_text()) if history.exists() else []
    seed()
    for t in titles[-30:]:
        db.x("INSERT INTO uploads(run_id,title,created) VALUES((SELECT COALESCE(MIN(run_id),0)-1 FROM uploads),?,0)", t)
    run_input = {k: env("INPUT_" + k.upper()) for k in ("title", "topic", "script", "hook", "category", "setting", "style")}
    run_input = {k: v for k, v in run_input.items() if v}
    if not (run_input.get("topic") or run_input.get("script") or env("LLM_API_KEY")):
        if run_input.get("title") or run_input.get("hook"):
            stock = [i for i in json.loads(BANK.read_text(encoding="utf-8")) if i["title"] == run_input.get("title")]
            if stock:
                run_input = {**{k: v for k, v in run_input.items() if k in ("setting", "style")},
                             "title": stock[0]["title"], "category": stock[0]["category"], "scenes": stock[0]["scenes"],
                             "script": " ".join(x[0] for x in stock[0]["scenes"])}
            else:
                raise RuntimeError("Tanpa GEMINI_API_KEY, kosongkan Judul dan Hook agar AutoTube memilih Hidden Gem otomatis, atau isi Cerita sendiri.")
        else:
            category = run_input.get("category")
            story = offline_story.next_story(titles, category=category, seed=len(titles))
            run_input = {
                **{k: v for k, v in run_input.items() if k in ("setting", "style")},
                "title": story["title"], "category": story["category"],
                "script": story["script"], "description": story["description"],
                "offline_story_id": story["id"], "offline_word_count": story["word_count"],
                "offline_sources": [
                    {"title": story["title"], "url": url, "extract": "Curated editorial reference; review before publication."}
                    for url in story["sources"]
                ],
            }
            if story["repeat"]:
                print("::warning title=Hidden Gem diulang::Bank Hidden Gem habis, cerita dipilih ulang.")
            print(f"::notice title=Offline Story Builder::{story['title']} | {story['word_count']} kata | {story['kind']} | tanpa LLM API")
    for k in ("category", "setting", "style"):
        if run_input.get(k) == "otomatis":
            del run_input[k]
    run_input.setdefault("category", random.choice(content.CATEGORIES))
    rid, out = produce(run_input)
    vo = out["voiceover"]
    if env("REQUIRE_VOICE") and not vo["narrated"]:
        raise RuntimeError("Video tanpa suara: dubbing tidak aktif, hasil tidak dikirim")
    print(f"::notice title=Hasil::{out['script']['title']} | dubbing={vo['engine']} | durasi={vo['seconds']}s | render={out.get('animate', {}).get('renderer')} | "
          f"QC={'lolos' if out['qc']['passed'] else 'gagal'}")
    dest = Path(env("OUT_DIR", "out"))
    dest.mkdir(exist_ok=True)
    folder = data_dir() / "runs" / str(rid)
    shutil.copy(folder / "final.mp4", dest / "video.mp4")
    shutil.copy(folder / "thumbnail.jpg", dest / "thumbnail.jpg")
    text = describe(out)
    if run_input.get("offline_story_id"):
        text = "MODE: OFFLINE HIDDEN GEM (tanpa LLM/API generatif)\n" + text
    (dest / "metadata.txt").write_text(text, encoding="utf-8")
    history.write_text(json.dumps((titles + [out["script"]["title"]])[-100:], ensure_ascii=False))
    sent = telegram(dest / "video.mp4", text)
    print("Terkirim ke Telegram" if sent else f"Hasil ada di folder {dest}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(redact(e), file=sys.stderr)
        sys.exit(1)
