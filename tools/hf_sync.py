"""Lokale Daten und Trainingsergebnisse ins private HF-Dataset sichern (data/ und results/ -> gleiche Pfade im Dataset).

Überträgt nur Neues/Geändertes, setzt nach Abbruch fort (upload_large_folder), löscht im Dataset nichts.
Dateien, die nach Zugangsdaten aussehen (Name oder Inhalt), werden nie hochgeladen – sie werden aufgelistet.

  python tools/hf_sync.py --zeige                  # nur anzeigen: was, wie groß, was übersprungen wird
  python tools/hf_sync.py                          # sichern
  python tools/hf_sync.py --ordner data/arpa       # nur einen Teil

Anmeldung: einmal `hf auth login` (Token mit Schreibrecht auf das Dataset) oder HF_TOKEN in der Umgebung.
Dataset: --repo oder HF_REPO.
"""
import argparse, fnmatch, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDNER = ["data", "results"]
NIE = ["*token*", "*secret*", "*credential*", "*password*", "*passwort*", "*.env", ".env*", "*.key", "*.pem", "*.p12",
       ".netrc", "*apikey*", "*api_key*", "*.cdsapirc*", "*auth*.json"]
WEG = ["*/.DS_Store", "*/__pycache__/*", "*.pyc", "*/.ipynb_checkpoints/*", "*/.cache/*", "*.tmp", "*.part"]
VERDACHT = re.compile(rb"client_secret|refresh_token|access_token|api[_-]?key|password|passwd|BEGIN (RSA |EC )?PRIVATE", re.I)


def pruefen(rel, pfad):
    name = os.path.basename(rel).lower()
    if any(fnmatch.fnmatch(name, p) for p in NIE):
        return "Name"
    if any(fnmatch.fnmatch(rel, p) for p in WEG):
        return "weg"
    if os.path.getsize(pfad) < 200_000 and name.endswith((".json", ".txt", ".yml", ".yaml", ".ini", ".cfg", ".toml", ".conf", "")):
        with open(pfad, "rb") as f:
            if VERDACHT.search(f.read()):
                return "Inhalt"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ordner", nargs="*", default=ORDNER)
    ap.add_argument("--repo", default=os.environ.get("HF_REPO"))
    ap.add_argument("--zeige", action="store_true")
    a = ap.parse_args()
    dateien, gesperrt, summe = [], [], 0
    for o in a.ordner:
        for d, _, fs in os.walk(os.path.join(ROOT, o)):
            for f in fs:
                p = os.path.join(d, f)
                rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
                grund = pruefen(rel, p)
                if grund in ("Name", "Inhalt"):
                    gesperrt.append(f"{rel} ({grund})")
                elif grund is None:
                    dateien.append(rel)
                    summe += os.path.getsize(p)
    print(f"{len(dateien)} Dateien, {summe / 1e9:.2f} GB")
    for o in a.ordner:
        n = sum(r.startswith(o.rstrip("/") + "/") for r in dateien)
        print(f"  {o}: {n} Dateien")
    if gesperrt:
        print("NICHT hochgeladen (sieht nach Zugangsdaten aus):", *gesperrt, sep="\n  ")
    if a.zeige:
        return
    if not a.repo:
        sys.exit("Dataset fehlt: --repo <name>/como-wetterstationen oder HF_REPO")
    from huggingface_hub import HfApi
    api = HfApi(token=os.environ.get("HF_TOKEN"))
    ignore = WEG + [g.rsplit(" (", 1)[0] for g in gesperrt] + ["**/" + p for p in NIE]
    if hasattr(api, "upload_large_folder"):          # huggingface_hub < 2
        api.upload_large_folder(repo_id=a.repo, repo_type="dataset", folder_path=ROOT, print_report=False,
                                allow_patterns=[o.rstrip("/") + "/**" for o in a.ordner], ignore_patterns=ignore)
    else:                                             # ab 2.x: upload_folder teilt große Ordner selbst auf, setzt fort
        for o in a.ordner:
            o = o.rstrip("/")
            print(f"lade {o} …", flush=True)
            ign = [p[len(o) + 1:] if p.startswith(o + "/") else p for p in ignore]
            api.upload_folder(repo_id=a.repo, repo_type="dataset", folder_path=os.path.join(ROOT, o), path_in_repo=o,
                              ignore_patterns=ign, commit_message=f"Sicherung {o}")
    print(f"gesichert in {a.repo}: {', '.join(a.ordner)}")


if __name__ == "__main__":
    main()
