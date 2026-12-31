"""Offline story builder: deterministic templates over a curated, sourced fact bank.

This is not a language model. It never invents facts: narration is assembled from
editor-reviewed fact sentences, hook variants, and closing lines in the local bank.
"""
import json
import random
from pathlib import Path

BANK = Path(__file__).resolve().parent.parent / "content" / "hidden_gems.json"


def load_bank():
    items = json.loads(BANK.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not items:
        raise ValueError("Bank Hidden Gem kosong atau formatnya salah")
    for item in items:
        required = ("id", "title", "category", "kind", "hooks", "facts", "closing", "sources")
        if any(not item.get(k) for k in required):
            raise ValueError(f"Data Hidden Gem tidak lengkap: {item.get('id', 'unknown')}")
        if len(item["hooks"]) < 1 or len(item["facts"]) < 3 or not item["sources"]:
            raise ValueError(f"Bank fakta perlu hook, minimal 3 fakta, dan sumber: {item['id']}")
    return items


def next_story(used_titles, category=None, seed=None):
    """Pick an unused story; rotate hooks/facts deterministically per run seed."""
    items = load_bank()
    used = {str(x).casefold() for x in used_titles}
    fresh = [x for x in items if x["title"].casefold() not in used and x["id"].casefold() not in used]
    if category and category not in ("", "otomatis"):
        filtered = [x for x in fresh if x["category"] == category]
        if filtered:
            fresh = filtered
    pool = fresh or items
    rng = random.Random(seed)
    item = rng.choice(pool)
    hook = rng.choice(item["hooks"])
    # Preserve editorial order; cap the narration to Shorts-friendly length.
    facts = list(item["facts"])
    narration = [hook]
    for fact in facts:
        candidate = " ".join(narration + [fact, item["closing"]])
        if len(candidate.split()) <= 110 or len(narration) < 4:
            narration.append(fact)
    narration.append(item["closing"])
    script = " ".join(narration)
    words = len(script.split())
    return {
        "id": item["id"],
        "title": item["title"],
        "category": item["category"],
        "kind": item["kind"],
        "hook": hook,
        "script": script,
        "description": (
            f"{item['title']} — {item['kind']}.\n\n"
            "Naskah disusun dari bank fakta editorial lokal AutoTube. "
            "Periksa kembali sumber sebelum publikasi.\n\nSumber:\n"
            + "\n".join(item["sources"])
        ),
        "sources": item["sources"],
        "word_count": words,
        "repeat": not bool(fresh),
    }
