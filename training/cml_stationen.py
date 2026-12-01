"""Alle Stationen des Centro Meteo Lombardo (CML) rund um den Comer See finden – mit ihrer realtime.txt.

Weg (wie im Notebook get_gera_wind.ipynb):
  1. Provinzseiten (Lombardia, Catid=271) -> Provinzen Como, Lecco, Sondrio (änderbar mit --provinzen)
  2. je Provinz die Liste der Stationen (content.asp?contentid=…)
  3. je Station die eingebettete Live-Seite moduli/stazioni.php?<key>; darin verrät ein Bild den Datenordner
     rete.centrometeolombardo.com/<Provinz>/<key>/ -> <ordner>/public/realtime.txt (sonst weitere Kandidaten)
  4. Steckbrief moduli/schede.php?<key>: Gemeinde, Ortsteil, Höhe, Messhöhe, Gerät, Installation, in Betrieb seit
  5. Lage: Gemeinde über OpenStreetMap (Nominatim, 1 Abruf/s) -> Abstand zum See (Mittellinien aus see_achse.py)
  6. Datei lesen (cml_lesen.parse) und gegen die Live-Seite prüfen (Max Wind, Mittel 10 min, Druck, Regen, Temp.)

  python training/cml_stationen.py                    # Standard: Provinzen Como, Lecco, Sondrio; bis 6 km vom See
  python training/cml_stationen.py --max-km 15 --alle # weiter weg / auch Stationen ohne Windmessung behalten
  -> stationen/cml_stationen.csv (im Repo, liest der Logger), data/cml/stationen_roh.csv (alle gefundenen)
"""
import argparse, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cml_lesen as C  # noqa: E402
import see_achse as SA  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "http://www.centrometeolombardo.com/"
LOMBARDIA = BASE + "content.asp?Catid=271&ContentType=Stazioni"
UA = {"User-Agent": "wind-como station finder (github.com/c-ruprecht/wind-como)"}
S = requests.Session(); S.headers.update(UA)
GEO_CACHE = os.path.join(ROOT, "data", "cml", "geocode.json")


def get(url, **kw):
    for i in range(2):
        try:
            r = S.get(url, timeout=kw.pop("timeout", 15), **kw)
            if r.status_code == 200:
                r.encoding = r.encoding or "latin-1"
                return r
            return None                                   # 403/404/500: nicht nochmal versuchen
        except requests.RequestException:
            time.sleep(2 * (i + 1))
    return None


def links(url):
    r = get(url)
    if r is None:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out = []
    for a in soup.find_all("a", href=True):
        t = " ".join([a.get_text(" ", strip=True), a.get("title", "")] + [i.get("alt", "") for i in a.find_all("img")]).strip()
        out.append((t, urljoin(r.url, a["href"])))
    return out


def provinzen(wanted):
    out = {}
    for name, href in links(LOMBARDIA):
        for w in wanted:
            if "Catid=" in href and "Stazioni" in href and re.search(rf"\b{w}\b", name, re.I) and w not in out:
                out[w] = href
    if "Como" in wanted and "Como" not in out:                                   # bekannt aus dem Notebook
        out["Como"] = BASE + "content.asp?Catid=273&ContentType=Stazioni"
    fehlt = [w for w in wanted if w not in out]
    if fehlt:                     # die Lombardei-Seite verlinkt die Provinzen nicht -> Kategorie-Nummern um Como (273) durchprobieren
        cats = [BASE + f"content.asp?Catid={i}&ContentType=Stazioni" for i in range(250, 330) if i not in (271, 273)]
        with ThreadPoolExecutor(12) as ex:
            seiten = list(ex.map(get, cats))
        for h, r in zip(cats, seiten):
            if r is None or not re.search(r"contentid=\d+", r.text, re.I):
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            kopf = " ".join([soup.title.get_text() if soup.title else ""] +
                            [x.get_text(" ", strip=True) for x in soup.find_all(["h1", "h2", "h3", "td"], class_=True)[:40]])
            namen = " ".join(a.get_text(" ", strip=True) for a in soup.find_all("a", href=re.compile("contentid", re.I)))
            for w in fehlt:
                kurz = {"Lecco": "LC", "Sondrio": "SO", "Como": "CO"}.get(w, w[:2].upper())
                if w not in out and (re.search(rf"prov(?:incia|\.)? (?:di )?{w}\b", kopf + " " + r.text[:20000], re.I)
                                     or namen.count(f"({kurz})") >= 3):
                    out[w] = h
                    print(f"  {w}: {h}", flush=True)
        if [w for w in wanted if w not in out]:
            print("nicht gefunden:", [w for w in wanted if w not in out], "– bitte die Adresse der Provinzseite schicken")
    return out


def stationsliste(prov_url):
    return [(n, h) for n, h in links(prov_url) if re.search(r"contentid=\d+", h, re.I) and "Stazioni" in h and n]


def station_key(page_url):
    """content.asp?contentid=… -> key aus moduli/stazioni.php?<key> (iframe/Link) oder None"""
    r = get(page_url)
    if r is None:
        return None
    m = re.search(r"moduli/(?:stazioni|schede)\.php\?([A-Za-z0-9_\-]+)", r.text, re.I)
    return m.group(1) if m else None


DATEIEN = ["public/realtime.txt", "realtime.txt", "public/Realtime.txt", "dati/realtime.txt", "public/clientraw.txt",
           "clientraw.txt", "public/realtimegauges.txt", "realtimegauges.txt"]


def ordner_und_refs(html):
    ordner = sorted(set(m.lower() for m in re.findall(
        r"(https?://rete\.centrometeolombardo\.com/[^\"'?\s]+?/)(?:immagini|public|grafici|img|dati)/", html, re.I)))
    refs = sorted(set(re.findall(r"""(?:src|href|url|load|get|open)\s*[=(]\s*["']([^"']+\.(?:txt|php|js|json|xml|htm)[^"']*)""", html, re.I)))
    return ordner, refs


def realtime_url(key, zeigen=False):
    """aus der Live-Seite den Datenordner lesen und die Datei suchen; -> (url, seitentext) oder (None, text)"""
    r = get(BASE + f"moduli/stazioni.php?{key}")
    if r is None:
        return None, ""
    text = BeautifulSoup(r.text, "html.parser").get_text("\n", strip=True)
    ordner, refs = ordner_und_refs(r.text)
    if not ordner:
        ordner = [f"http://rete.centrometeolombardo.com/{p}/{key.lower()}/" for p in ("Como", "Lecco", "Sondrio")]
    if zeigen:
        print("Ordner:", ordner, "\nVerweise in der Live-Seite:", *refs, sep="\n  ")
    for o in ordner:
        for d in DATEIEN:
            u = o + d
            try:
                x = S.get(u, timeout=15)
            except requests.RequestException as e:
                x = None
                if zeigen:
                    print(f"  {u}: Fehler {e.__class__.__name__}")
            if zeigen and x is not None:
                print(f"  {u}: {x.status_code}  {x.text[:60]!r}")
            if x is not None and x.status_code == 200 and re.match(r"\s*\d{2}/\d{2}/\d{2}", x.text):
                if not zeigen:
                    return u, text
            elif x is not None and x.status_code == 200 and x.text.startswith("12345") and not zeigen:
                return u, text + "\nFORMAT: clientraw"
    return None, text + "\nORDNER: " + " ".join(ordner)


def steckbrief(key, html=None):
    """moduli/schede.php?<key>: Gemeinde (class coord_3), Höhe (coord_2), Provinz, Gerät, Installation, in Betrieb seit"""
    if html is None:
        r = get(BASE + f"moduli/schede.php?{key}")
        if r is None:
            return {}
        html = r.text
    soup = BeautifulSoup(html, "html.parser")
    t = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    s = {}
    c3 = soup.find(class_="coord_3")
    if c3:
        s["comune"] = re.sub(r"^Comune di ", "", c3.get_text(" ", strip=True)).strip()
    c2 = soup.find(class_="coord_2")
    if c2:
        m = re.search(r"(-?\d+(?:[.,]\d+)?)\s*m", c2.get_text(" ", strip=True))
        if m:
            s["hoehe_m"] = float(m.group(1).replace(",", "."))
    m = re.search(r"prov\. di (\w+)", t)
    if m:
        s["provinz"] = m.group(1)
    m = re.search(r"operativa dal (\d{2}/\d{2}/\d{4})", t)
    if m:
        s["seit"] = m.group(1)
    m = re.search(r"(installazione [a-z ]+(?:- [a-z ]+)?)", t)
    if m:
        s["installation"] = m.group(1).strip(" -")
    m = re.search(r"((?:Vantage|Davis|Oregon|La ?Crosse|Ecowitt|Fine Offset|Netatmo|WS ?\d)[^-]*?)(?= -|$)", t, re.I)
    if m:
        s["geraet"] = m.group(1).strip()
    m = re.search(r"(stazione (?:urbana|extraurbana|suburbana|rurale|montana|lacustre)\w*)", t, re.I)
    if m:
        s["typ"] = m.group(1)
    s["anemometer"] = bool(re.search(r"anemometro", t, re.I))
    return s


def geocode(name, provinz):
    cache = json.load(open(GEO_CACHE)) if os.path.exists(GEO_CACHE) else {}
    q = f"{name}, {provinz or ''}, Lombardia, Italia"
    if q not in cache:
        time.sleep(1.1)
        try:
            r = requests.get("https://nominatim.openstreetmap.org/search", params={"q": q, "format": "json", "limit": 1},
                             headers=UA, timeout=20)
            j = r.json()
            cache[q] = [float(j[0]["lat"]), float(j[0]["lon"])] if j else None
        except Exception:
            cache[q] = None
        os.makedirs(os.path.dirname(GEO_CACHE), exist_ok=True)
        json.dump(cache, open(GEO_CACHE, "w"))
    return cache[q]


def km_zum_see(lat, lon):
    if lat is None:
        return np.nan
    px, py = np.array([lon * SA.KX]), np.array([lat * SA.KY])
    return float(min(SA._proj(px, py, line)[0][0] for line in SA.ARME.values()))


def pruefe(rec):
    key = station_key(rec["seite"])
    rec["key"] = key
    if not key:
        return rec
    rec.update(steckbrief(key))
    rt, seite = realtime_url(key)
    rec["realtime"] = rt
    if not rt:
        m = re.search(r"ORDNER: (.*)", seite)
        rec["ordner"] = m.group(1) if m else ""
        try:                                   # keine öffentliche Datei: Werte direkt von der Live-Seite
            p = C.parse_seite(seite)
            rec.update(realtime=BASE + f"moduli/stazioni.php?{key}", format="seite", wind_10min_kn=p.get("wind_10min_kn"))
        except ValueError:
            pass
        return rec
    if "FORMAT: clientraw" in seite:
        rec["format"] = "clientraw"
        return rec
    try:
        p = C.parse(get(rt).text)
        q, abw = C.vergleich(p, C.seite_werte(seite))
        rec.update(realtime=rt, zeilen=p["zeilen"], letzte_zeit=p["zeit_lokal"], wind_10min_kn=p["wind_10min_kn"], dir=p["dir"],
                   passt=None if q is None else round(q, 2), abweichungen="; ".join(abw),
                   format="cml43" if q is None or q >= 0.7 else "pruefen")
    except Exception as e:
        rec.update(format="unbekannt", fehler=str(e)[:200])
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provinzen", default="Como,Lecco,Sondrio")
    ap.add_argument("--max-km", type=float, default=6.0, help="höchstens so weit von der See-Mittellinie (Ort)")
    ap.add_argument("--alle", action="store_true", help="auch Stationen ohne Windmessung / weiter weg behalten")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--zeige", help="nur diese Station (key) untersuchen: Live-Seite, Verweise, alle Kandidaten-Dateien")
    a = ap.parse_args()
    if a.zeige:
        rt, seite = realtime_url(a.zeige, zeigen=True)
        print("\nText der Live-Seite:\n", seite[:1500])
        return
    prov = provinzen([p.strip() for p in a.provinzen.split(",")])
    print("Provinzen:", prov, flush=True)
    rows = []
    for pname, purl in prov.items():
        st = stationsliste(purl)
        print(f"{pname}: {len(st)} Stationen", flush=True)
        rows += [dict(name=n, provinz_liste=pname, seite=u) for n, u in st]
    # 1. Lage aus dem Ortsnamen (Nominatim, 1/s, gespeichert in data/cml/geocode.json -> ab dem 2. Lauf sofort)
    for r in rows:
        ort = re.split(r" loc\.| fraz\.| - |\(|,", r["name"], flags=re.I)[0].strip()
        ll = geocode(ort, r["provinz_liste"])
        r["lat"], r["lon"] = ll or (None, None)
        r["km_see"] = round(km_zum_see(*ll), 1) if ll else np.nan
    nah = [r for r in rows if a.alle or not (r["km_see"] > a.max_km)]          # ohne Lage: trotzdem prüfen
    print(f"{len(nah)} von {len(rows)} Stationen bis {a.max_km} km vom See -> Dateien suchen", flush=True)
    # 2. Live-Datei suchen und prüfen, parallel
    with ThreadPoolExecutor(a.jobs) as ex:
        for rec in ex.map(pruefe, nah):
            print(f"  {rec['name']:34} {rec.get('key') or '–':22} {rec.get('format', 'keine Datei'):11} "
                  f"{rec['km_see']} km  {rec.get('letzte_zeit', '')} {rec.get('wind_10min_kn', '')}  {rec.get('realtime') or ''}", flush=True)
    R = pd.DataFrame(rows)
    os.makedirs(os.path.join(ROOT, "data", "cml"), exist_ok=True)
    R.to_csv(os.path.join(ROOT, "data", "cml", "stationen_roh.csv"), index=False)
    for c in ("realtime", "format", "anemometer"):
        if c not in R:
            R[c] = None
    try:                                   # Live-Seite nur für Stationen, die nicht in den ilmeteo-Abzügen sind
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import ilmeteo_cml as IL
        liste = IL.dateien()
        ilm = next(d for d in (IL.lesen(n) for n in reversed(liste)) if d is not None)
        ilm_namen = {re.sub(r"\W", "", n.lower()) for n in ilm.name}
        doppelt = R.format.eq("seite") & R.name.map(lambda n: re.sub(r"\W", "", re.split(r" loc\.", n)[0].lower()) in ilm_namen)
        R.loc[doppelt, "format"] = "ilmeteo"
        print("Live-Seite weggelassen (in ilmeteo):", ", ".join(R[doppelt].name))
    except Exception as e:
        print("ilmeteo-Abgleich nicht möglich:", str(e)[:120])
    sel = R[R.realtime.notna() & R.format.isin(["cml43", "pruefen", "seite"])]
    if not a.alle:
        sel = sel[(sel.km_see <= a.max_km) & sel.anemometer.fillna(True).astype(bool)]
    cols = ["key", "name", "comune", "provinz", "lat", "lon", "km_see", "hoehe_m", "installation", "geraet", "typ", "seit",
            "format", "passt", "realtime", "seite"]
    os.makedirs(os.path.join(ROOT, "stationen"), exist_ok=True)
    sel.reindex(columns=cols).sort_values("km_see").to_csv(os.path.join(ROOT, "stationen", "cml_stationen.csv"), index=False)
    print("nur Live-Seite (10-min-Mittel und Tageswerte, keine Richtung):", ", ".join(R[R.format == "seite"].key))
    ohne = R[R.key.notna() & R.realtime.isna()]
    if len(ohne):
        print("ohne Datei (Ordner aus der Live-Seite):", "; ".join(f"{k} [{o}]" for k, o in zip(ohne.key, ohne.get("ordner", ""))))
    print(f"\n{len(R)} Stationen gefunden, {R.realtime.notna().sum()} mit realtime.txt, {len(sel)} am See -> stationen/cml_stationen.csv")
    if (sel.format == "pruefen").any():
        print("Zuordnung prüfen (Werte passen nicht zur Stationsseite):", ", ".join(sel[sel.format == "pruefen"].name))


if __name__ == "__main__":
    main()
