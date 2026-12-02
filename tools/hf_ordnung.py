"""Ordnung im HF-Dataset: alte Pfade auf das Jahresschema umziehen und die README schreiben (läuft bei jedem Start
des Loggers mit; tut nichts, wenn alles schon stimmt).

Schema:
  archiv/<JJJJ>/                 unsere Vorhersagen (Spiegel des Branches „archiv“, nach Jahr getrennt)
  cml/<JJJJ>/<MM>/<Tag>.csv      CML-Stationen direkt: Gera Lario, Lenno (realtime.txt), Pian di Spagna (Live-Seite)
  cml/stationen.csv
  ilmeteo/<JJJJ>/<MM>/<Tag>.csv  alle CML-Stationen am See aus den ilmeteo.it-Abzügen (~15 min, mit Richtung)
  arpa/<JJJJ>/<MM>/<Tag>.csv     ARPA Lombardia, 10-min-Werte rund um den See; arpa/sensoren.csv; arpa/historie/
  backup/data, backup/results    Sicherung der lokalen Daten und Trainingsergebnisse (tools/hf_sync.py)
"""
import io, os, re, sys

import pandas as pd
from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi, hf_hub_download

README = """---
pretty_name: wind-como Archiv
---
# wind-como: Messungen und Vorhersagen Comer See

Privates Archiv für die Breva-Vorhersage (github.com/c-ruprecht/wind-como). Neue Ordner je Jahr.

| Ordner | Inhalt | Takt |
|---|---|---|
| `archiv/<Jahr>/` | unsere Vorhersagen (7 Tage, heute, Ensemble, Merkmale) | 5× täglich |
| `cml/<Jahr>/<Monat>/<Tag>.csv` | Centro Meteo Lombardo direkt: Gera Lario, Lenno (realtime.txt, alle 43 Felder), Pian di Spagna (Live-Seite, ohne Richtung) | 2–3 min |
| `ilmeteo/<Jahr>/<Monat>/<Tag>.csv` | alle CML-Stationen am See über die Abzüge von ilmeteo.it (Wind in km/h, Richtung, Temperatur, Druck …), Zeiten UTC | ~15 min |
| `arpa/<Jahr>/<Monat>/<Tag>.csv` | ARPA Lombardia rund um den See, 10-min-Werte (Zeit UTC+1 wie bei ARPA); `arpa/sensoren.csv` erklärt die Sensor-IDs; `arpa/historie/` ältere Jahre | täglich |
| `ensemble/<Jahr>/<Monat>/` | ECMWF-Ensemble roh: 51 Mitglieder × Modellpunkte der App × 8 Tage stündlich (parquet); `ensemble/letzter.csv` listet die Abrufe | je neuem Lauf |
| `pi/neustarts.csv` | Neustarts des Raspberry Pi: sauber/unsauber, Lücke, Unterspannung im letzten Lauf | je Neustart |
| `backup/` | Sicherung der lokalen Daten (`data/`) und Trainingsergebnisse (`results/`) | von Hand |

Daten: © Centro Meteorologico Lombardo (nicht weitergeben), ARPA Lombardia (offene Daten, IODL 2.0).
"""


def neu(p):
    m = re.fullmatch(r"(daten|ilmeteo|arpa)/(\d{4})-(\d{2})/(.+\.csv)", p)
    if m:
        q = "cml" if m.group(1) == "daten" else m.group(1)
        return f"{q}/{m.group(2)}/{m.group(3)}/{m.group(4)}"
    if p == "stationen.csv":
        return "cml/stationen.csv"
    if p.startswith("arpa_historie/"):
        return "arpa/historie/" + p.split("/", 1)[1]
    if p.startswith("vorhersagen/"):
        return ""                                     # wird unter archiv/<Jahr>/ neu gespiegelt
    if re.match(r"(data|results)/", p):
        return "backup/" + p
    return None


def main():
    api = HfApi(token=os.environ["HF_TOKEN"])
    repo = os.environ["HF_REPO"]
    files = set(api.list_repo_files(repo, repo_type="dataset"))
    ops, umzug = [], 0
    for p in sorted(files):
        z = neu(p)
        if z is None:
            continue
        if z and p.endswith(".csv") and not p.startswith(("data/", "results/")):
            alt = pd.read_csv(hf_hub_download(repo, p, repo_type="dataset", token=api.token), dtype=str)
            if z in files:
                alt = pd.concat([pd.read_csv(hf_hub_download(repo, z, repo_type="dataset", token=api.token), dtype=str), alt]).drop_duplicates()
            ops.append(CommitOperationAdd(z, io.BytesIO(alt.to_csv(index=False).encode())))
        elif z:
            print("großer Bestand (data/ results/) bitte mit hf_sync.py neu nach backup/ laden:", p)
            continue
        ops.append(CommitOperationDelete(p))
        umzug += 1
    have = None
    if "README.md" in files:
        have = open(hf_hub_download(repo, "README.md", repo_type="dataset", token=api.token)).read()
    if have != README:
        ops.append(CommitOperationAdd("README.md", io.BytesIO(README.encode())))
    if ops:
        api.create_commit(repo, ops, commit_message=f"Ordnung: {umzug} Dateien ins Jahresschema", repo_type="dataset")
    print(f"{umzug} Dateien umgezogen" + (", README geschrieben" if have != README else ""))


if __name__ == "__main__":
    if not os.environ.get("HF_TOKEN") or not os.environ.get("HF_REPO"):
        sys.exit(print("HF_TOKEN/HF_REPO fehlen"))
    main()
