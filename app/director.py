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


# What the people in the scene do, chosen from the words of the sentence (first match wins).
ACT_RULES = [
    ("swept", r"tsunami|menyapu|diterjang|terseret|banjir"),
    ("stone", r"membatu|menjadi batu|jadi batu"),
    ("pray", r"berdoa|doanya|memohon|mengutuk|kutuk"),
    ("reject", r"menolak|malu dan|mengusir|durhaka"),
    ("meet", r"menyambut|berpelukan|pulang|rindu"),
    ("hero", r"perseus|pahlawan|memenggal|perisai|bertarung|perang|pasukan"),
    ("medusa", r"medusa|ular"),
    ("queen", r"ratu|nyi roro|putri|dewi"),
    ("sink", r"ditarik ombak|tenggelam|ditelan|hanyut"),
    ("mourn", r"meninggal|kehilangan nyawa|korban|tewas|kelaparan|punah|hancur"),
    ("cold", r"salju|beku|kedinginan|musim dingin|gagal panen|panen gagal"),
    ("boom", r"terdengar|suara|dentuman|gemuruh"),
    ("flee", r"meletus|meledak|letusan|ledakan|erupsi|melarikan|mengungsi|runtuh|gempa"),
    ("bite", r"gigit|mangsa|racun|menerkam|memburu"),
    ("dragonrun", r"berlari cepat|mengejar"),
    ("komodo", r"komodo|kadal"),
    ("dive", r"menyelam|turun sampai|kapal selam|terdalam|palung|titik"),
    ("build", r"dibangun|membangun|disusun|balok|pondasi"),
    ("dig", r"menggali|pembersihan|membersihkan|arkeolog|ditemukan|mencari|abu vulkanik|terbengkalai"),
    ("sail", r"kapal|perahu|merantau|berlayar|nelayan|pelaut"),
    ("travel", r"pergi|berjalan|perjalanan|datang ke"),
    ("celebrate", r"diakui|menang|kemenangan|berhasil|merayakan|luar biasa|saudagar"),
]


def act(text, setting, title=""):
    text = str(text).lower()
    for name, pattern in ACT_RULES:
        if re.search(rf"\b(?:{pattern})", text):
            return name
    if setting == "deep":
        return "fish"
    if "komodo" in title.lower():
        return "komodo"
    return "watch"


def region(*texts):
    text = " ".join(map(str, texts)).lower()
    for name, pattern in (("greek", r"yunani|medusa|perseus|atlantis|plato|zeus|olimpus|romawi|pompeii|troya|homer"),
                          ("minang", r"minang|sumatra barat|malin|padang"),
                          ("ntt", r"komodo|nusa tenggara|flores|kelimutu|sumbawa|tambora"),
                          ("jawa", r"jawa|borobudur|prambanan|nyi roro|merapi|yogya|jonggrang|sunda|tangkuban|bandung|banten")):
        if re.search(rf"\b(?:{pattern})", text):
            return name
    return "nusantara"
