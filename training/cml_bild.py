"""Aktuelle Werte einer CML-Station aus ihrem Wertebild lesen (für Stationen ohne öffentliche realtime.txt).

Die Live-Seite moduli/stazioni.php?<key> zeigt Temperatur, Feuchte, Taupunkt, Wind mit Richtung und Luftdruck als
Bild: rete.centrometeolombardo.com/<Provinz>/<key>/immagini/v.png (1532×40 px, eine Zeile, Ziffern grün).
Die Schrift ist immer dieselbe – darum genügt ein Vergleich mit gespeicherten Zeichen (cml_glyphen.json), ohne OCR.
Geprüft an Gera Lario gegen die realtime.txt derselben Station (siehe __main__).

  python training/cml_bild.py <key> [<Provinz>]        # z. B. dervio Lecco
"""
import base64, io, json, os, re

import numpy as np

HIER = os.path.dirname(os.path.abspath(__file__))
FELDER = [("temp_c", 0, 190), ("rh", 190, 370), ("taupunkt_c", 370, 545), ("wind", 545, 860), ("druck_hpa", 860, 1110),
          ("regen_tag_mm", 1110, 1320), ("regen_rate_mm_h", 1320, 1600)]
RICHTUNG = {r: i * 22.5 for i, r in enumerate("N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split())}
_T = None


def vorlagen():
    """Zeichenvorlagen laden. Erst vollständig aufbauen, dann zuweisen: mehrere Threads rufen das gleichzeitig auf."""
    global _T
    if _T is None:
        t_ = []
        for t in json.load(open(os.path.join(HIER, "cml_glyphen.json"))):
            bits = np.unpackbits(np.frombuffer(base64.b64decode(t["b"]), dtype=np.uint8))[: t["h"] * t["w"]]
            t_.append((t["z"], bits.reshape(t["h"], t["w"]).astype(bool)))
        _T = t_
    return _T


def gruen(png):
    from PIL import Image
    a = np.array(Image.open(io.BytesIO(png)).convert("RGBA")).astype(int)
    r, g, b, al = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    return (al > 100) & (g > b + 30) & (g > r)


def zeichen(bm):
    """bestes Zeichen: gleiche Größe, größte Übereinstimmung (exakt = 1.0)"""
    best, score = "?", 0.0
    for z, t in vorlagen():
        if abs(t.shape[0] - bm.shape[0]) > 1 or abs(t.shape[1] - bm.shape[1]) > 2:
            continue
        h, w = min(t.shape[0], bm.shape[0]), min(t.shape[1], bm.shape[1])
        a, b = t[:h, :w], bm[:h, :w]
        s = (a == b).mean() - 0.5 * (a ^ b)[a | b].mean() if (a | b).any() else 0
        if s > score:
            best, score = z, s
    return best if score > 0.85 else "?"


def lesen(png):
    """PNG-Bytes -> dict mit temp_c, rh, taupunkt_c, wind_kmh, wind_kn, dir_txt, dir, druck_hpa, regen…; '?' -> None"""
    m = gruen(png)
    xs = np.where(m.any(0))[0]
    if not len(xs):
        raise ValueError("keine Werte im Bild")
    texte = {f: "" for f, _, _ in FELDER}
    for run in np.split(xs, np.where(np.diff(xs) > 1)[0] + 1):
        sub = m[:, run[0]: run[-1] + 1]
        ys = np.where(sub.any(1))[0]
        z = zeichen(sub[ys[0]: ys[-1] + 1])
        for f, a, b in FELDER:
            if a <= run[0] < b:
                texte[f] += z
    out = {"bild_roh": "|".join(texte[f] for f, _, _ in FELDER)}
    num = lambda s: float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s or "") else None
    for f in ("temp_c", "rh", "taupunkt_c", "druck_hpa", "regen_tag_mm", "regen_rate_mm_h"):
        out[f] = num(texte[f])
    w = texte["wind"]
    m2 = re.fullmatch(r"(\d+(?:\.\d+)?)([NESW]{1,3})?", w)
    out["wind_kmh"] = float(m2.group(1)) if m2 else None
    out["dir_txt"] = m2.group(2) if m2 and m2.group(2) else None
    out["dir"] = RICHTUNG.get(out["dir_txt"])
    out["wind_kn"] = None if out["wind_kmh"] is None else round(out["wind_kmh"] * 0.539957, 1)
    return out


def bild_url(html):
    m = re.search(r"(https?://rete\.centrometeolombardo\.com/[^'\"()\s?]+/immagini/)v\.png", html)
    return m.group(1) + "v.png" if m else None


if __name__ == "__main__":
    import sys, requests
    key = sys.argv[1] if len(sys.argv) > 1 else "geralario"
    prov = sys.argv[2] if len(sys.argv) > 2 else "Como"
    png = requests.get(f"http://rete.centrometeolombardo.com/{prov}/{key}/immagini/v.png", timeout=20).content
    print(lesen(png))
    if key == "geralario":
        sys.path.insert(0, HIER)
        import cml_lesen as C
        p = C.parse(requests.get("http://rete.centrometeolombardo.com/Como/geralario/public/realtime.txt", timeout=20).text)
        print({k: p[k] for k in ("zeit_lokal", "temp_c", "rh", "taupunkt_c", "wind_kmh", "wind_10min_kmh", "dir_txt", "druck_hpa", "regen_tag_mm")})
