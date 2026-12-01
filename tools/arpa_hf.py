"""ARPA-Lombardia-Messungen rund um den Comer See ins HF-Dataset (gleiches Dataset wie cml_logger.py).

Täglich: alle aktiven ARPA-Sensoren im Gebiet BBOX (See, Täler im Norden, Ebene bis Mailand/Bergamo) für die Größen
in ART, 10-Minuten-Werte der letzten Tage aus „Dati sensori meteo“ (647i-nhxk, offen, ohne Zugang)
  -> arpa/JJJJ-MM/JJJJ-MM-TT.csv  (idsensore, data = UTC+1 wie bei ARPA, valore, idoperatore, stato), ohne Doppelte
  -> arpa/sensoren.csv            (Sensor, Station, Größe, Einheit, Lage, Höhe)
Einmalig (lokal): python tools/arpa_hf.py --historie data/arpa/raw  -> lädt die schon geladenen Jahresdateien
  von download_arpa.py / arpa_extra.py nach arpa_historie/ hoch.

  python tools/arpa_hf.py [--tage 3] [--lokal /tmp/a]
"""
import argparse, glob, os, sys
from datetime import datetime, timedelta, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "training"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import download_arpa as A  # noqa: E402
from cml_logger import Ziel, tagespfad  # noqa: E402

BBOX = (8.95, 45.40, 9.95, 46.45)
ART = ("velocit", "direzione", "temperatura", "umidit", "radiazione", "precipitazione", "pressione", "neve")


def sensoren():
    reg = A.soql(A.REGISTRY, **{"$where": f"lng between {BBOX[0]} and {BBOX[2]} AND lat between {BBOX[1]} and {BBOX[3]}"})
    R = pd.DataFrame(reg)
    R = R[R.tipologia.str.lower().str.contains("|".join(ART)) & R.get("datastop", pd.Series(index=R.index)).isna()]
    keep = [c for c in ("idsensore", "idstazione", "nomestazione", "tipologia", "unit_dimisura", "lat", "lng", "quota",
                        "provincia", "datastart") if c in R]
    return R[keep].sort_values(["nomestazione", "tipologia"])


def messungen(ids, tage):
    seit = (datetime.now(timezone.utc) + timedelta(hours=1) - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M:%S")
    teile = []
    for i in range(0, len(ids), 40):
        chunk = ",".join(f"'{s}'" for s in ids[i:i + 40])
        teile += A.soql(A.MAIN, **{"$where": f"idsensore in({chunk}) AND data > '{seit}'"})
    D = pd.DataFrame(teile)
    if D.empty:
        return D
    keep = [c for c in ("idsensore", "data", "valore", "idoperatore", "stato") if c in D]
    D = D[keep].astype(str)
    D["data"] = D["data"].str[:19]
    return D


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tage", type=float, default=3)
    ap.add_argument("--lokal")
    ap.add_argument("--historie", help="Ordner mit den Jahresdateien aus download_arpa.py (data/arpa/raw) hochladen")
    a = ap.parse_args()
    ziel = Ziel(a.lokal)
    if a.historie:
        files = sorted(glob.glob(os.path.join(a.historie, "*.csv")))
        for i in range(0, len(files), 100):              # in Paketen, damit ein Commit nicht zu groß wird
            ziel.schreiben({f"arpa/historie/{os.path.basename(f)}": pd.read_csv(f, dtype=str) for f in files[i:i + 100]},
                           f"ARPA Historie {i + 1}–{min(i + 100, len(files))} von {len(files)}")
            print(f"{min(i + 100, len(files))}/{len(files)} hochgeladen", flush=True)
        return
    S = sensoren()
    print(f"{len(S)} Sensoren an {S.idstazione.nunique()} Stationen", flush=True)
    D = messungen(list(S.idsensore), a.tage)
    print(f"{len(D)} Messwerte", flush=True)
    if D.empty:
        return
    out = {"arpa/sensoren.csv": S}
    for tag, g in D.groupby(D.data.str[:10]):
        pfad = tagespfad("arpa", tag)
        alt = ziel.lesen(pfad)
        M = pd.concat([alt, g], ignore_index=True) if alt is not None else g
        M = M.drop_duplicates(["idsensore", "data", "idoperatore"], keep="last").sort_values(["data", "idsensore"])
        if alt is None or len(M) != len(alt):
            out[pfad] = M
    ziel.schreiben(out, f"ARPA {datetime.now(timezone.utc):%Y-%m-%d}")
    print("gespeichert:", {k: len(v) for k, v in out.items()})


if __name__ == "__main__":
    main()
