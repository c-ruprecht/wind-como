"""Archiv aller CML-Stationen am Comer See in einem privaten Hugging Face Dataset.

Liest stationen/cml_stationen.csv (aus training/cml_stationen.py), fragt jede realtime.txt alle --takt Sekunden ab,
solange --minuten läuft, und hängt neue Messungen (neue Stationszeit) an die Tagesdatei im Dataset an:

  <HF_REPO>/daten/JJJJ-MM/JJJJ-MM-TT.csv      eine Zeile je Station und Stationszeit, alle 43 Felder + roh
  <HF_REPO>/stationen.csv                     Stationsliste (Lage, Höhe, Gerät, Quelle)

Umgebung: HF_TOKEN (Schreibrecht), HF_REPO (z. B. <name>/como-wetterstationen; fehlt es: <eigener Name>/como-wetterstationen).
Das Dataset wird beim ersten Lauf privat angelegt.

  python tools/cml_logger.py --minuten 12 --takt 150
  python tools/cml_logger.py --lokal /tmp/archiv --minuten 0      # ohne HF, nur ein Durchgang, Dateien lokal
"""
import argparse, io, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "training"))
import cml_lesen as C  # noqa: E402
import cml_bild as CB  # noqa: E402

LISTE = os.path.join(ROOT, "stationen", "cml_stationen.csv")
NOTFALL = pd.DataFrame([dict(key="geralario", name="Gera Lario", realtime="http://rete.centrometeolombardo.com/Como/geralario/public/realtime.txt")])
UA = {"User-Agent": "wind-como station archive (github.com/c-ruprecht/wind-como)"}
SPALTEN = ["key", "quelle", "time_utc", "zeit_lokal", "abgerufen_utc"] + [n for _, n, _ in C.FELDER] + ["wind_kn", "wind_max_kn", "wind_10min_kn", "roh"]


def tagespfad(quelle, tag):
    """einheitlich im Dataset: <quelle>/<JJJJ>/<MM>/<JJJJ-MM-TT>.csv"""
    return f"{quelle}/{tag[:4]}/{tag[5:7]}/{tag}.csv"


def stationen():
    S = pd.read_csv(LISTE) if os.path.exists(LISTE) else NOTFALL
    return S[S.realtime.notna()].drop_duplicates("key")


def abruf(row):
    seite = getattr(row, "format", "") == "seite"
    try:
        r = requests.get(row.realtime, timeout=20, headers=UA)
        if r.status_code != 200:
            return None
        if seite:                                            # nur Live-Seite: Text ohne HTML, Zeit = Abrufzeit
            txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", r.text, flags=re.S | re.I)
            txt = re.sub(r"<[^>]+>", "\n", txt).replace("&deg;", "°").replace("&nbsp;", " ").replace("&#39;", "'")
            p = C.parse_seite(txt)
            roh = ""                                       # Seitentext nicht speichern (groß, alles steht in den Spalten)
            u = CB.bild_url(r.text)                        # aktuelle Werte + Windrichtung stehen nur im Wertebild
            if u:
                try:
                    b = CB.lesen(requests.get(u, timeout=20, headers=UA).content)
                    roh = b.pop("bild_roh")
                    p.update({k: v for k, v in b.items() if v is not None})
                except Exception as e:
                    roh = f"bild: {str(e)[:60]}"
        else:
            p = C.parse(r.text)
            roh = "|".join(C.zeilen(r.text)).strip("|")
    except Exception:
        return None
    p.update(key=row.key, quelle="seite" if seite else "datei", roh=roh,
             abgerufen_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return p


def durchgang(S, gesehen):
    with ThreadPoolExecutor(8) as ex:
        res = [p for p in ex.map(abruf, S.itertuples()) if p]
    neu = [p for p in res if (p["key"], p["time_utc"]) not in gesehen]
    for p in neu:
        gesehen.add((p["key"], p["time_utc"]))
    print(f"{datetime.now(timezone.utc):%H:%M:%S}  {len(res)}/{len(S)} erreichbar, {len(neu)} neu", flush=True)
    return neu


class Ziel:
    """Tagesdateien lesen/schreiben – im HF-Dataset oder lokal"""

    def __init__(self, lokal=None):
        self.lokal = lokal
        if lokal:
            return
        from huggingface_hub import HfApi
        self.api = HfApi(token=os.environ["HF_TOKEN"])
        self.repo = os.environ.get("HF_REPO") or f"{self.api.whoami()['name']}/como-wetterstationen"
        try:                                 # Token nur für dieses Repo darf keine Repos anlegen -> dann muss es schon existieren
            self.api.create_repo(self.repo, repo_type="dataset", private=True, exist_ok=True)
        except Exception as e:
            print("create_repo übersprungen:", str(e)[:120], flush=True)

    def lesen(self, pfad):
        if self.lokal:
            f = os.path.join(self.lokal, pfad)
            return pd.read_csv(f, dtype=str) if os.path.exists(f) else None
        from huggingface_hub import hf_hub_download
        from huggingface_hub.utils import EntryNotFoundError
        try:
            f = hf_hub_download(self.repo, pfad, repo_type="dataset", token=self.api.token, force_download=True)
        except EntryNotFoundError:
            return None
        return pd.read_csv(f, dtype=str)

    def schreiben(self, dateien, nachricht):
        if self.lokal:
            for pfad, df in dateien.items():
                f = os.path.join(self.lokal, pfad)
                os.makedirs(os.path.dirname(f) or ".", exist_ok=True)
                df.to_csv(f, index=False)
            return
        from huggingface_hub import CommitOperationAdd
        ops = [CommitOperationAdd(pfad, io.BytesIO(df.to_csv(index=False).encode())) for pfad, df in dateien.items()]
        for i in range(4):
            try:
                self.api.create_commit(self.repo, ops, commit_message=nachricht, repo_type="dataset")
                return
            except Exception as e:
                print("Commit fehlgeschlagen, neuer Versuch:", str(e)[:200], flush=True)
                time.sleep(10 * (i + 1))
        raise RuntimeError("HF-Commit nicht möglich")


def speichern(ziel, rows, S):
    if not rows:
        print("nichts Neues")
        return
    N = pd.DataFrame(rows).reindex(columns=SPALTEN).astype(str).replace({"None": "", "nan": ""})
    N["tag"] = N.time_utc.str[:10]
    dateien = {}
    for tag, g in N.groupby("tag"):
        pfad = tagespfad("cml", tag)
        alt = ziel.lesen(pfad)
        D = pd.concat([alt, g.drop(columns="tag")], ignore_index=True) if alt is not None else g.drop(columns="tag")
        D = D.drop_duplicates(["key", "time_utc"], keep="first").sort_values(["time_utc", "key"])
        werte = [c for c in D.columns if c not in ("time_utc", "zeit_lokal", "abgerufen_utc", "roh")]
        s = D.quelle == "seite"                            # Live-Seite ohne Messzeit: nur Zeilen mit geänderten Werten
        dateien[pfad] = pd.concat([D[~s], D[s].drop_duplicates(werte, keep="first")]).sort_values(["time_utc", "key"])
    if ziel.lesen("cml/stationen.csv") is None or os.path.exists(LISTE):
        dateien["cml/stationen.csv"] = S
    ziel.schreiben(dateien, f"{len(rows)} Messungen {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC")
    print(f"{len(rows)} Messungen gespeichert:", ", ".join(k for k in dateien if k.startswith("cml/2")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minuten", type=float, default=12, help="so lange abfragen (0 = ein Durchgang)")
    ap.add_argument("--takt", type=float, default=150, help="Sekunden zwischen den Durchgängen")
    ap.add_argument("--lokal", help="statt HF in diesen Ordner schreiben")
    a = ap.parse_args()
    S = stationen()
    print(f"{len(S)} Stationen", flush=True)
    ziel = Ziel(a.lokal)
    gesehen, rows, ende = set(), [], time.time() + a.minuten * 60
    while True:
        rows += durchgang(S, gesehen)
        if time.time() + a.takt > ende:
            break
        time.sleep(a.takt)
    speichern(ziel, rows, S)


if __name__ == "__main__":
    main()
