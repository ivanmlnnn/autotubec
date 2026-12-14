"""Visual director: pick the scenery for each sentence from its words (keyword rules, not AI)."""
import re

RULES = [  # first match wins
    ("tsunami", r"tsunami|gelombang raksasa|ombak raksasa|banjir bandang"),
    ("volcano", r"letus|meletus|ledakan|meledak|lava|magma|kawah|gunung api|gunung berapi|vulkanik|abunya|krakatau|erupsi"),
    ("deep", r"palung|dasar (laut|samudra)|terdalam|kedalaman|bawah laut|laut dalam|gelap total|menyelam"),
    ("lake", r"danau|kaldera|toba|samosir"),
    ("temple", r"candi|borobudur|prambanan|kuil|istana|kerajaan|relief|prasasti|piramida|peradaban|perseus|medusa"),
    ("sea", r"laut|pantai|samudra|ombak|pulau|kapal|pesisir|atlantis|nelayan|selat"),
    ("night", r"malam|bintang|bulan purnama|angkasa|langit|hantu|kutukan"),
    ("mountain", r"gunung|puncak|pegunungan|salju|lereng|sumbawa"),
    ("forest", r"hutan|pohon|rimba|komodo|hewan|satwa|habitat"),
    ("village", r"desa|kampung|rumah|kota|warga|panen|ibu|saudagar"),
]
SETTINGS = ["volcano", "mountain", "sea", "tsunami", "lake", "temple", "village", "forest", "night", "deep"]
# the stickman and Blender renderers only know the older set
SIMPLE = {"tsunami": "sea", "lake": "sea", "temple": "village", "deep": "night"}


def match(text):
    text = str(text).lower()
    return next((name for name, pattern in RULES if re.search(rf"\b(?:{pattern})", text)), None)


def direct(narrations, hints, title="", forced=None):
    """One setting per scene: forced choice, else words, else the writer's hint, else keep the last one."""
    if forced in SETTINGS:
        return [forced] * len(narrations)
    out, last = [], match(title) or match(" ".join(narrations)) or "mountain"
    for text, hint in zip(narrations, hints):
        last = match(text) or (hint if hint in SETTINGS else last)
        out.append(last)
    return out
