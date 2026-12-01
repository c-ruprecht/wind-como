"""Unser Vorhersage-Archiv (Branch „archiv“) nach Jahren getrennt ins HF-Dataset spiegeln: archiv/<JJJJ>/…

  python tools/hf_spiegel.py archiv-wt
CSV-Dateien werden nach dem Jahr der ersten Spalte (lauf_id / Zeit) aufgeteilt; Dateien mit einem Jahr im Namen
(merkmale/2026-11.jsonl) kommen in dieses Jahr; alles andere ins laufende Jahr. Nur Geändertes wird übertragen.
HF_TOKEN / HF_REPO wie bei cml_logger.py.
"""
import os, re, shutil, sys, tempfile
from datetime import datetime, timezone

import pandas as pd


def aufteilen(quelle, ziel):
    jetzt = str(datetime.now(timezone.utc).year)
    for d, dirs, fs in os.walk(quelle):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in fs:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, quelle)
            m = re.search(r"(20\d\d)-\d\d", rel)
            if f.endswith(".csv") and not m:
                D = pd.read_csv(p, dtype=str)
                jahr = D.iloc[:, 0].str[:4] if len(D) else pd.Series([], dtype=str)
                for j, g in D.groupby(jahr):
                    if re.fullmatch(r"20\d\d", j):
                        os.makedirs(os.path.dirname(os.path.join(ziel, j, rel)), exist_ok=True)
                        g.to_csv(os.path.join(ziel, j, rel), index=False)
            else:
                j = m.group(1) if m else jetzt
                os.makedirs(os.path.dirname(os.path.join(ziel, j, rel)), exist_ok=True)
                shutil.copy(p, os.path.join(ziel, j, rel))


if __name__ == "__main__":
    if not os.environ.get("HF_TOKEN") or not os.environ.get("HF_REPO"):
        sys.exit(print("HF_TOKEN/HF_REPO fehlen – nichts gespiegelt"))
    from huggingface_hub import HfApi
    tmp = tempfile.mkdtemp()
    aufteilen(sys.argv[1], tmp)
    HfApi(token=os.environ["HF_TOKEN"]).upload_folder(repo_id=os.environ["HF_REPO"], repo_type="dataset", folder_path=tmp,
                                                      path_in_repo="archiv", commit_message="Vorhersage-Archiv gespiegelt")
    print("gespiegelt:", sorted(os.listdir(tmp)))
