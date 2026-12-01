"""MeteoSchweiz-Stationen südlich und nördlich der Alpen (offene Daten, ohne Zugang): Luftdruck, Wind, Temperatur.

Wozu: ARPA Lombardia veröffentlicht keinen Luftdruck. Das Druckgefälle über die Alpen (Lugano/Locarno gegen
Zürich/Altdorf/Chur) ist der klassische Anzeiger für Nordföhn – und trennt Föhn- von Breva-Tagen. MeteoSchweiz hält
die Reihen selbst vor (10-min ab 2000, stündlich ab 1980), darum ist hier kein laufendes Archiv nötig: dieses Skript
lädt bei Bedarf alles neu.

Quelle: https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn/<sta>/ogd-smn_<sta>_h_{historical_JJJJ-JJJJ,recent,now}.csv
(Trennzeichen ;  Zeit reference_timestamp in UTC; Kennungen wie tre200h0 = Temperatur 2 m, h = Stundenmittel)

  python training/download_meteoswiss.py [--ab 2014] [--nur lug,sma]
  -> data/meteoswiss/<sta>_stunde.csv  (time UTC, gewählte Größen), data/meteoswiss/stationen.json
"""
import argparse, io, json, os, re, time

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "meteoswiss")
STAC = "https://data.geo.admin.ch/api/stac/v1/collections/ch.meteoschweiz.ogd-smn/items/"
# Süd: Tessin / Misox / Bergell / Puschlav – Nord: Zürich, Reusstal, Rheintal – Höhe: Pässe
STATIONEN = {
    "lug": "Lugano", "otl": "Locarno / Monti", "mag": "Magadino / Cadenazzo", "sbo": "Stabio", "gro": "Grono",
    "rob": "Robbia (Puschlav)", "vio": "Vicosoprano (Bergell)", "sbe": "San Bernardino", "pio": "Piotta",
    "sma": "Zürich / Fluntern", "klo": "Zürich / Kloten", "alt": "Altdorf", "chu": "Chur", "sia": "Segl-Maria",
    "gue": "Gütsch ob Andermatt",
}
# Größen (Stundenwerte): Druck auf Stationshöhe, QFF, QNH; Temperatur, Feuchte; Wind Mittel, Richtung, Böe;
# Globalstrahlung, Niederschlag
GROESSEN = ["prestah0", "pp0qffh0", "pp0qnhh0", "tre200h0", "ure200h0", "fkl010h0", "dkl010h0", "fkl010h1",
            "gre000h0", "rre150h0"]


def get(url, raw=False):
    for i in range(5):
        try:
            r = requests.get(url, timeout=180, headers={"User-Agent": "wind-como (github.com/c-ruprecht/wind-como)"})
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.content if raw else r.json()
        except requests.RequestException as e:
            print("   ", e, "– neuer Versuch", flush=True)
            time.sleep(10 * (i + 1))
    raise RuntimeError(url)


def dateien(sta, ab):
    item = get(STAC + sta)
    if item is None:
        return [], {}
    hrefs = [a["href"] for a in item.get("assets", {}).values() if re.search(r"_h_(historical|recent|now)", a["href"])]
    keep = []
    for h in hrefs:
        m = re.search(r"historical_(\d{4})-(\d{4})", h)
        if m and int(m.group(2)) < ab:
            continue
        keep.append(h)
    info = {"name": item.get("properties", {}).get("title"), "geometry": item.get("geometry")}
    return sorted(keep), info


def lesen(href):
    b = get(href, raw=True)
    df = pd.read_csv(io.BytesIO(b), sep=";", encoding="latin-1", dtype=str)
    t = pd.to_datetime(df["reference_timestamp"], format="%d.%m.%Y %H:%M", utc=True)
    cols = [c for c in GROESSEN if c in df]
    out = df[cols].apply(pd.to_numeric, errors="coerce")
    out.insert(0, "time", t)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ab", type=int, default=2014)
    ap.add_argument("--nur")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    nur = a.nur.split(",") if a.nur else list(STATIONEN)
    meta = {}
    for sta in nur:
        hrefs, info = dateien(sta, a.ab)
        if not hrefs:
            print(f"{sta}: keine Stundendateien gefunden")
            continue
        D = pd.concat([lesen(h) for h in hrefs], ignore_index=True)
        D = D[D.time.dt.year >= a.ab].drop_duplicates("time", keep="last").sort_values("time")
        D.to_csv(os.path.join(OUT, f"{sta}_stunde.csv"), index=False, date_format="%Y-%m-%dT%H:%MZ")
        meta[sta] = {"name": STATIONEN.get(sta), **info, "von": str(D.time.min())[:10], "bis": str(D.time.max())[:16],
                     "groessen": [c for c in D.columns if c != "time"]}
        print(f"{sta:4s} {STATIONEN.get(sta, ''):24s} {len(D):7d} Stunden {meta[sta]['von']} – {meta[sta]['bis']}  "
              f"Druck {'ja' if 'pp0qffh0' in D else 'nein'}", flush=True)
    json.dump(meta, open(os.path.join(OUT, "stationen.json"), "w"), indent=1, ensure_ascii=False, default=str)


if __name__ == "__main__":
    main()
