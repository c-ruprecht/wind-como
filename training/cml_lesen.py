"""Centro Meteo Lombardo: realtime.txt lesen und den Werten zuordnen.

Die Stationen des CML-Netzes legen eine Datei realtime.txt ab: ein Wert je Zeile, Uhrzeiten als „hh.mm“, Ortszeit,
alle 2–3 Minuten neu geschrieben. Zuordnung geprüft am 1.12.2026 an Gera Lario (Seite moduli/stazioni.php?geralario).
Andere Stationen können anders aufgebaut sein – cml_stationen.py prüft das je Station gegen deren Stationsseite.

  python training/cml_lesen.py <url oder datei>     # zeigt jede Zeile mit Bedeutung und die umgerechneten Werte
"""
import re, sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROME = ZoneInfo("Europe/Rome")
KMH2KN = 0.539957

# (Zeile 1-basiert, Name, Bedeutung)
FELDER = [
    (1, "datum", "Datum tt/mm/jj"), (2, "uhrzeit", "Uhrzeit hh.mm (Ortszeit)"),
    (3, "temp_c", "Temperatur °C"), (4, "temp_max_c", "Max Temperatur heute"), (5, "temp_max_zeit", "Zeit Max Temperatur"),
    (6, "temp_min_c", "Min Temperatur heute"), (7, "temp_min_zeit", "Zeit Min Temperatur"),
    (8, "rh", "Luftfeuchte %"), (9, "rh_max", "Max Feuchte"), (10, "rh_max_zeit", "Zeit Max Feuchte"),
    (11, "rh_min", "Min Feuchte"), (12, "rh_min_zeit", "Zeit Min Feuchte"),
    (13, "taupunkt_c", "Taupunkt °C"), (14, "taupunkt_max_c", "Max Taupunkt"), (15, "taupunkt_max_zeit", "Zeit Max Taupunkt"),
    (16, "taupunkt_min_c", "Min Taupunkt"), (17, "taupunkt_min_zeit", "Zeit Min Taupunkt"),
    (18, "windchill_c", "Windchill °C"), (19, "windchill_min_c", "Min Windchill"), (20, "windchill_min_zeit", "Zeit Min Windchill"),
    (21, "unbekannt_21", "nicht auf der Seite (vermutlich Wärmeindex)"), (22, "unbekannt_22", "nicht auf der Seite (Max dazu?)"),
    (23, "unbekannt_23", "nicht auf der Seite (Zeit dazu?)"),
    (24, "wind_kmh", "Wind jetzt km/h"), (25, "wind_max_kmh", "Max Wind heute km/h"), (26, "wind_max_zeit", "Zeit Max Wind"),
    (27, "wind_10min_kmh", "Mittel 10 min km/h"), (28, "dir", "Windrichtung °"), (29, "dir_txt", "Windrichtung Text"),
    (30, "druck_hpa", "Luftdruck hPa"), (31, "druck_trend", "Drucktendenz"), (32, "druck_max_hpa", "Max Druck"),
    (33, "druck_max_zeit", "Zeit Max Druck"), (34, "druck_min_hpa", "Min Druck"), (35, "druck_min_zeit", "Zeit Min Druck"),
    (36, "regen_tag_mm", "Regen heute mm"), (37, "regen_rate_mm_h", "Regenrate jetzt mm/h"), (38, "regen_monat_mm", "Regen Monat"),
    (39, "regen_jahr_mm", "Regen Jahr"), (40, "regen_rate_max_1h", "Max Regenrate letzte Stunde"),
    (41, "regen_rate_max_tag", "Max Regenrate heute"), (42, "regen_rate_max_zeit", "Zeit Max Regenrate"),
    (43, "unbekannt_43", "nicht auf der Seite"),
]
TEXT = {"datum", "uhrzeit", "dir_txt", "druck_trend"}


def zeilen(text):
    return [z.strip() for z in text.replace("\r", "").split("\n")]


def num(s):
    try:
        return float(s.replace(",", "."))
    except (ValueError, AttributeError):
        return None


def parse(text):
    """-> dict mit allen Feldern (Zahlen als float, Zeiten als 'hh:mm'), time_utc, zeit_lokal, kn-Spalten.
    Wirft ValueError, wenn die Datei nicht so aussieht wie erwartet."""
    L = zeilen(text)
    while L and L[-1] == "":
        L.pop()
    if len(L) < 39 or not re.fullmatch(r"\d{2}/\d{2}/\d{2}", L[0]) or not re.fullmatch(r"\d{1,2}[.:]\d{2}", L[1]):
        raise ValueError(f"unbekanntes Format ({len(L)} Zeilen, Anfang {L[:2]})")
    out = {}
    for i, name, _ in FELDER:
        v = L[i - 1] if i <= len(L) else None
        if v is None:
            out[name] = None
        elif name in TEXT:
            out[name] = v
        elif name.endswith("_zeit"):
            out[name] = v.replace(".", ":").zfill(5)
        else:
            out[name] = num(v)
    d, m, y = (int(x) for x in L[0].split("/"))
    hh, mi = (int(x) for x in re.split(r"[.:]", L[1]))
    lok = datetime(2000 + y, m, d, hh, mi, tzinfo=ROME)
    out["zeit_lokal"] = lok.strftime("%Y-%m-%d %H:%M")
    out["time_utc"] = lok.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for k in ("wind_kmh", "wind_max_kmh", "wind_10min_kmh"):
        out[k.replace("_kmh", "_kn")] = None if out[k] is None else round(out[k] * KMH2KN, 1)
    out["zeilen"] = len(L)
    return out


def seite_werte(html_text):
    """Werte von der Stationsseite moduli/stazioni.php?<key> (Text ohne HTML) zum Prüfen der Zuordnung."""
    t = re.sub(r"\s+", " ", html_text)
    w = {}
    m = re.search(r"Max: ([\d.,-]+) km/h (\d{1,2}:\d{2})", t)
    if m:
        w["wind_max_kmh"], w["wind_max_zeit"] = num(m.group(1)), m.group(2).zfill(5)
    m = re.search(r"Media 10 min: ([\d.,-]+) km/h", t)
    if m:
        w["wind_10min_kmh"] = num(m.group(1))
    m = re.search(r"Max: ([\d.,]+) hPa (\d{1,2}:\d{2})", t)
    if m:
        w["druck_max_hpa"], w["druck_max_zeit"] = num(m.group(1)), m.group(2).zfill(5)
    m = re.search(r"Precip\. anno: ([\d.,]+) mm", t)
    if m:
        w["regen_jahr_mm"] = num(m.group(1))
    m = re.search(r"Max: ([\d.,-]+)°C (\d{1,2}:\d{2})", t)
    if m:
        w["temp_max_c"] = num(m.group(1))                  # Zeit nicht: die Seite hinkt der Datei ein paar Minuten nach
    return w


def vergleich(parsed, seite):
    """Anteil der Seitenwerte, die zur Zuordnung passen (Seite kann ein paar Minuten älter sein -> Zeiten/Max tolerant)."""
    ok, n, abw = 0, 0, []
    for k, v in seite.items():
        p = parsed.get(k)
        if p is None or v is None:
            continue
        n += 1
        gut = (p == v) if isinstance(v, str) else abs(p - v) <= max(0.25, 0.02 * abs(v))
        if k in ("wind_10min_kmh",):                 # ändert sich laufend
            gut = abs(p - v) <= 6
        ok += gut
        if not gut:
            abw.append(f"{k}: Datei {p} / Seite {v}")
    return (ok / n if n else None), abw



# ---------- Stationen ohne öffentliche Datei: Werte aus der Live-Seite moduli/stazioni.php?<key> ----------
Z = r"(\d{1,2}:\d{2}|--:--)"
N = r"(-?\d+(?:[.,]\d+)?)"


def parse_seite(text, jetzt=None):
    """Text der Live-Seite -> Tageswerte + 10-min-Mittel. Ohne Stationszeit: time_utc = Abrufzeit (Minute).
    Aktuelle Temperatur, Wind jetzt und Richtung stehen nicht als Text auf der Seite."""
    t = re.sub(r"\s+", " ", text)
    if "Media 10 min" not in t:
        raise ValueError("keine Live-Seite")
    o = {}
    zeit = lambda z: None if z == "--:--" else z.zfill(5)
    temps = re.findall(rf"(Max|Min): {N}°C {Z}", t)          # Max T, Max Td, Min T, Min Td (Reihenfolge der Seite)
    for (mm, v, z), name in zip(temps, ["temp_max_c", "taupunkt_max_c", "temp_min_c", "taupunkt_min_c"]):
        o[name], o[name.replace("_c", "_zeit")] = num(v), zeit(z)
    rh = re.findall(rf"(Max|Min): {N}% {Z}", t)
    for (mm, v, z), name in zip(rh, ["rh_max", "rh_min"]):
        o[name], o[name + "_zeit"] = num(v), zeit(z)
    m = re.search(rf"Max: {N} km/h {Z}", t)
    if m:
        o["wind_max_kmh"], o["wind_max_zeit"] = num(m.group(1)), zeit(m.group(2))
    m = re.search(rf"Media 10 min: {N} km/h", t)
    if m:
        o["wind_10min_kmh"] = num(m.group(1))
    m = re.search(rf"WindChill: {N}°C {N}°C {Z}", t)
    if m:
        o["windchill_c"], o["windchill_min_c"], o["windchill_min_zeit"] = num(m.group(1)), num(m.group(2)), zeit(m.group(3))
    for mm, name in (("Max", "druck_max"), ("Min", "druck_min")):
        m = re.search(rf"{mm}: {N} hPa {Z}", t)
        if m:
            o[name + "_hpa"], o[name + "_zeit"] = num(m.group(1)), zeit(m.group(2))
    for pat, name in ((rf"Precip\. mese: {N} mm", "regen_monat_mm"), (rf"Precip\. anno: {N} mm", "regen_jahr_mm"),
                      (rf"Max ultim'ora: {N} mm/h", "regen_rate_max_1h")):
        m = re.search(pat, t)
        if m:
            o[name] = num(m.group(1))
    m = re.search(rf"Max: {N} mm/h {Z}", t)
    if m:
        o["regen_rate_max_tag"], o["regen_rate_max_zeit"] = num(m.group(1)), zeit(m.group(2))
    jetzt = (jetzt or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    o["time_utc"] = jetzt.strftime("%Y-%m-%dT%H:%M:%SZ")
    o["zeit_lokal"] = jetzt.astimezone(ROME).strftime("%Y-%m-%d %H:%M")
    for k in ("wind_max_kmh", "wind_10min_kmh"):
        o[k.replace("_kmh", "_kn")] = None if o.get(k) is None else round(o[k] * KMH2KN, 1)
    return o

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "http://rete.centrometeolombardo.com/Como/geralario/public/realtime.txt"
    if src.startswith("http"):
        import requests
        txt = requests.get(src, timeout=20, headers={"User-Agent": "wind-como (github.com/c-ruprecht/wind-como)"}).text
    else:
        txt = open(src, encoding="latin-1").read()
    L = zeilen(txt)
    for i, name, bed in FELDER:
        print(f"{i:>2}  {L[i - 1] if i <= len(L) else '':>15}  {name:22} {bed}")
    p = parse(txt)
    print(f"\n{p['zeit_lokal']} Ortszeit = {p['time_utc']}: Mittel 10 min {p['wind_10min_kn']} kn, jetzt {p['wind_kn']} kn, "
          f"Max heute {p['wind_max_kn']} kn um {p['wind_max_zeit']}, Richtung {p['dir']}° {p['dir_txt']}")
