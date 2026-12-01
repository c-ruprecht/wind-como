"""Einen Ordner (z. B. den Archiv-Branch mit den Vorhersagen) ins HF-Dataset spiegeln.

  python tools/hf_spiegel.py archiv-wt vorhersagen
Nur geänderte Dateien werden übertragen. HF_TOKEN / HF_REPO wie bei cml_logger.py.
"""
import os, sys

from huggingface_hub import HfApi

ordner, ziel = sys.argv[1], sys.argv[2]
if not os.environ.get("HF_TOKEN") or not os.environ.get("HF_REPO"):
    sys.exit(print("HF_TOKEN/HF_REPO fehlen – nichts gespiegelt"))
api = HfApi(token=os.environ["HF_TOKEN"])
repo = os.environ["HF_REPO"]
api.upload_folder(repo_id=repo, repo_type="dataset", folder_path=ordner, path_in_repo=ziel,
                  ignore_patterns=[".git", ".git/*", "*/.git/*"], commit_message=f"{ziel} gespiegelt")
print(f"{ordner} -> {repo}/{ziel}")
