"""Rohwerte des ECMWF-Ensembles (alle 51 Mitglieder, stündlich, 8 Tage) für die Modellpunkte der App sichern.

Open-Meteo hebt das Ensemble nicht auf – später lässt es sich nicht mehr holen. ensemble.csv im Archiv enthält nur
die Zusammenfassung (Mittel, Streuung, Quantile der Breva-Chance); hier liegen die Werte, aus denen man später
neue Merkmale bauen oder die Unsicherheit neu eichen kann.

  -> HF-Dataset ensemble/<JJJJ>/<MM>/ecmwf_ifs025_<Abrufzeit>.parquet
     Spalten: punkt, time (Ortszeit Europe/Rome wie in der App), mitglied (0 = Kontrolllauf), MODEL_VARS (float32)
  Nur wenn sich die Werte seit dem letzten gespeicherten Abruf geändert haben (= neuer Ensemble-Lauf).

  python tools/ensemble_roh.py [--abstand 120] [--lokal /tmp/x]
"""
import argparse, hashlib, io, json, os, re, sys, time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from cml_logger import Ziel  # noqa: E402

MODELL = "ecmwf_ifs025"
MARKE = "/tmp/ensemble_roh_letzter"


def app_punkte():
    js = open(os.path.join(ROOT, "app", "spots.js"), encoding="utf-8").read()
    blk = re.search(r"const MODEL_POINTS = \{(.*?)\};", js, re.S).group(1)
    pts = {k: (float(a), float(b)) for k, a, b in re.findall(r"(\w+):\s*\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]", blk)}
    vars_ = re.findall(r'"(\w+)"', re.search(r"const MODEL_VARS = \[(.*?)\];", js, re.S).group(1))
    return pts, vars_


def holen(pts, vars_):
    p = {"latitude": ",".join(str(v[0]) for v in pts.values()), "longitude": ",".join(str(v[1]) for v in pts.values()),
         "hourly": ",".join(vars_), "models": MODELL, "wind_speed_unit": "kn", "timezone": "Europe/Rome", "forecast_days": 8}
    for i in range(6):
        try:
            r = requests.get("https://ensemble-api.open-meteo.com/v1/ensemble", params=p, timeout=120)
            if r.status_code == 200:
                res = r.json()
                return res if isinstance(res, list) else [res]
            print("Open-Meteo:", r.status_code, r.text[:120], flush=True)
        except requests.RequestException as e:
            print("Open-Meteo:", e, flush=True)
        time.sleep(30 * (i + 1))
    raise RuntimeError("Ensemble nicht erreichbar")


def tabelle(res, pts, vars_):
    teile = []
    for name, r in zip(pts, res):
        h = r.get("hourly") or {}
        if "time" not in h:
            continue
        n = 1 + sum(1 for c in h if c.startswith(vars_[0] + "_member"))
        for m in range(n):
            suf = "" if m == 0 else f"_member{m:02d}"
            d = {"punkt": name, "time": h["time"], "mitglied": m}
            for v in vars_:
                col = h.get(v + suf, h.get(f"{v}_member00") if m == 0 else None)
                d[v] = np.array([np.nan if x is None else x for x in col], dtype="float32") if col else np.nan
            teile.append(pd.DataFrame(d))
    T = pd.concat(teile, ignore_index=True)
    T["mitglied"] = T["mitglied"].astype("int16")
    return T


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--abstand", type=float, default=120, help="höchstens alle so viele Minuten abrufen (im Dauerlauf)")
    ap.add_argument("--lokal")
    a = ap.parse_args()
    if os.path.exists(MARKE) and time.time() - os.path.getmtime(MARKE) < a.abstand * 60:
        return
    open(MARKE, "w").close()
    pts, vars_ = app_punkte()
    T = tabelle(holen(pts, vars_), pts, vars_)
    # Kennung des Laufs: Werte ab morgen (die Stunden von heute füllt Open-Meteo teils aus älteren Läufen)
    morgen = T[T.time.str[:10] > T.time.min()[:10]]
    kenn = hashlib.sha1(pd.util.hash_pandas_object(morgen, index=False).values.tobytes()).hexdigest()[:16]
    ziel = Ziel(a.lokal)
    alt = ziel.lesen("ensemble/letzter.csv")
    if alt is not None and len(alt) and alt.kennung.iloc[-1] == kenn:
        print("Ensemble unverändert", flush=True)
        return
    jetzt = datetime.now(timezone.utc)
    pfad = f"ensemble/{jetzt:%Y}/{jetzt:%m}/{MODELL}_{jetzt:%Y-%m-%dT%H%M}Z.parquet"
    buf = io.BytesIO()
    T.to_parquet(buf, index=False, compression="zstd")
    L = pd.DataFrame([{"abruf_utc": jetzt.strftime("%Y-%m-%dT%H:%MZ"), "datei": pfad, "kennung": kenn,
                       "mitglieder": int(T.mitglied.max()) + 1, "punkte": T.punkt.nunique(), "stunden": T.time.nunique()}])
    L = pd.concat([alt, L], ignore_index=True) if alt is not None else L
    if a.lokal:
        os.makedirs(os.path.dirname(os.path.join(a.lokal, pfad)), exist_ok=True)
        open(os.path.join(a.lokal, pfad), "wb").write(buf.getvalue())
        ziel.schreiben({"ensemble/letzter.csv": L}, "")
    else:
        from huggingface_hub import CommitOperationAdd
        ziel.api.create_commit(ziel.repo, [CommitOperationAdd(pfad, buf.getvalue()),
                                           CommitOperationAdd("ensemble/letzter.csv", L.to_csv(index=False).encode())],
                               commit_message=f"Ensemble {jetzt:%Y-%m-%d %H:%M} UTC", repo_type="dataset")
    print(f"Ensemble gespeichert: {pfad} ({len(buf.getvalue()) / 1e6:.1f} MB, {L.mitglieder.iloc[-1]} Mitglieder)", flush=True)


if __name__ == "__main__":
    main()
