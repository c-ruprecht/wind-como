"""CML-Stationen über die Abzüge von ilmeteo.it (alle ~15 min alle Stationen, mit Windrichtung und Böe).

ilmeteo.it holt die Werte aller Centro-Meteo-Lombardo-Stationen etwa alle 15 min und legt sie offen ab:
  https://data-cdn.ilmeteo.it/data/observed_data/sources/centro_meteo_lombardo/scraping_files/   (nur der laufende Tag)
  https://data-cdn.ilmeteo.it/data/observed_data/sources/centro_meteo_lombardo/by_day/           (Tagesdateien)
Dieses Skript holt alle Abzüge des Tages, behält die Stationen am Comer See (Umriss BBOX) und hängt sie an die
Tagesdatei im HF-Dataset an: ilmeteo/JJJJ-MM/JJJJ-MM-TT.csv (alle Spalten, ohne Doppelte je Station und Messzeit).

  python tools/ilmeteo_cml.py --zeige          # neuesten Abzug ansehen: Spalten, Stationen am See, Beispielwerte
  python tools/ilmeteo_cml.py                  # ins HF-Dataset (HF_TOKEN, HF_REPO wie cml_logger.py)
  python tools/ilmeteo_cml.py --lokal /tmp/a   # stattdessen lokal
"""
import argparse, io, os, re, sys

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cml_logger import Ziel, UA, tagespfad  # noqa: E402

QUELLE = "https://data-cdn.ilmeteo.it/data/observed_data/sources/centro_meteo_lombardo/"
BBOX = (9.00, 45.78, 9.50, 46.25)                     # lon_min, lat_min, lon_max, lat_max: Comer See + Pian di Spagna


def spalte(df, *namen):
    for n in namen:
        if n in df.columns:
            return n
    return None


def dateien(ordner="scraping_files/"):
    r = requests.get(QUELLE + ordner, timeout=30, headers=UA)
    r.raise_for_status()
    return sorted(set(re.findall(r'href="([^"]+\.parquet)"', r.text)))


def lesen(name, ordner="scraping_files/"):
    """None, wenn der Abzug schon gelöscht ist (ilmeteo behält nur ein paar Stunden)"""
    r = requests.get(QUELLE + ordner + name, timeout=60, headers=UA)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    df = pd.read_parquet(io.BytesIO(r.content))
    df["abzug"] = name
    return df


def am_see(df):
    la, lo = spalte(df, "latitude", "lat"), spalte(df, "longitude", "lon")
    if la is None:
        return df
    x, y = pd.to_numeric(df[lo], errors="coerce"), pd.to_numeric(df[la], errors="coerce")
    return df[(x >= BBOX[0]) & (x <= BBOX[2]) & (y >= BBOX[1]) & (y <= BBOX[3])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zeige", action="store_true")
    ap.add_argument("--lokal")
    ap.add_argument("--abdeckung", action="store_true", help="alle Abzüge des Tages: wie oft ist jede Seestation dabei")
    a = ap.parse_args()
    liste = dateien()
    print(f"{len(liste)} Abzüge: {liste[0] if liste else ''} … {liste[-1] if liste else ''}", flush=True)
    if a.zeige:
        df = lesen(liste[-1])
        if df is None:
            sys.exit("neuester Abzug nicht abrufbar")
        print("\nSpalten:", list(df.columns), "\nZeilen gesamt:", len(df))
        S = am_see(df)
        nm = spalte(S, "name", "nome")
        pd.set_option("display.width", 250, "display.max_columns", 40)
        print(f"\n{len(S)} Stationen am See:\n", S.sort_values(nm).to_string(max_rows=80) if nm else S.head(40))
        return
    if a.abdeckung:
        teile = [lesen(n) for n in liste]
        print(f"{sum(t is None for t in teile)} Abzüge schon gelöscht")
        A = pd.concat([am_see(t) for t in teile if t is not None], ignore_index=True)
        A["datetime"] = pd.to_datetime(A["datetime"], utc=True)
        T = A.groupby(["id", "name"]).agg(abzuege=("abzug", "nunique"), messzeiten=("datetime", "nunique"),
                                          erste=("datetime", "min"), letzte=("datetime", "max"),
                                          wind_max=("wind_speed", "max"), wind_werte=("wind_speed", lambda x: sorted(set(x.dropna()))[:8]))
        pd.set_option("display.width", 250, "display.max_colwidth", 60)
        print(f"{len(liste)} Abzüge, {len(T)} Seestationen\n", T.sort_values("abzuege").to_string())
        return
    teile = []
    for n in liste:
        try:
            t = lesen(n)
            if t is not None:
                teile.append(am_see(t))
        except Exception as e:
            print("übersprungen", n, str(e)[:120])
    if not teile:
        return
    D = pd.concat(teile, ignore_index=True)
    sid, zeit = spalte(D, "id", "hid", "station_id", "key"), spalte(D, "datetime_last", "datetime", "time")
    zeit_tag = pd.to_datetime(D[spalte(D, "datetime", "datetime_last") or zeit], utc=True, errors="coerce").dt.strftime("%Y-%m-%d")
    D = D.astype(str)
    ziel = Ziel(a.lokal)
    out = {}
    for tag, g in D.groupby(zeit_tag):
        pfad = tagespfad("ilmeteo", tag)
        alt = ziel.lesen(pfad)
        A = pd.concat([alt, g], ignore_index=True) if alt is not None else g
        A = A.drop_duplicates([c for c in (sid, zeit) if c] or None, keep="first")
        if alt is None or len(A) > len(alt):
            out[pfad] = A.sort_values([c for c in (zeit, sid) if c])
    if out:
        ziel.schreiben(out, f"ilmeteo CML {liste[-1]}")
    print("gespeichert:", {k: len(v) for k, v in out.items()} or "nichts Neues")


if __name__ == "__main__":
    main()
