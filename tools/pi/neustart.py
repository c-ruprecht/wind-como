"""Einen Neustart des Pi in pi/neustarts.csv im HF-Dataset eintragen (aufgerufen von zustand.sh start)."""
import os, sys
from datetime import datetime, timezone

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cml_logger import Ziel  # noqa: E402

art, letzter, thr, temp, boot = (sys.argv[1:] + ["-"] * 5)[:5]
jetzt = datetime.now(timezone.utc)
try:
    luecke = round((jetzt - datetime.fromisoformat(letzter.replace("Z", "+00:00"))).total_seconds() / 60)
except ValueError:
    luecke = None
try:
    t = int(thr, 16)
    unterspannung = "ja" if t & 0x10001 else "nein"
    gedrosselt = "ja" if t & 0xE000E else "nein"
except ValueError:
    unterspannung = gedrosselt = "?"
zeile = dict(start_utc=jetzt.strftime("%Y-%m-%dT%H:%M:%SZ"), art=art, letzter_herzschlag_utc=letzter, luecke_min=luecke,
             unterspannung_im_letzten_lauf=unterspannung, gedrosselt_im_letzten_lauf=gedrosselt, throttled_hex=thr,
             temp_c=temp, boot_id=boot)
print(zeile)
ziel = Ziel()
alt = ziel.lesen("pi/neustarts.csv")
neu = pd.concat([alt, pd.DataFrame([zeile]).astype(str)], ignore_index=True) if alt is not None else pd.DataFrame([zeile])
ziel.schreiben({"pi/neustarts.csv": neu}, f"Pi-Neustart {zeile['start_utc']}: {art.split(' ')[0]}, Unterspannung {unterspannung}")
