"""Wind auf allen drei Armen des Sees an Breva-Abenden (Sentinel-1, ganzer See).

Frage: Wenn oben (Gera/Colico) ein langer Breva läuft – wie stark weht es im Como- und im Lecco-Arm?
Nimmt die Abendüberflüge (~18:15 MEZ / 19:15 MESZ) aus data/sar100_ganz und teilt die Tage nach breva_daten.tage():
  lang   = Breva ≥5 h ≥14 kn und noch nicht vorbei, als der Satellit kam
  kurz   = Breva-Tag, aber kürzer (oder schon vorbei)
  ruhig  = kein Breva, Sommerhalbjahr (Apr–Sep)
Wind je Pixel aus CMOD5.N (sar_lake.py wind). Achtung: die Windrichtung für CMOD stammt aus Samolaco/Colico (oberer
See); in den unteren Armen dreht der Breva entlang ihrer Achse – die Werte dort sind darum gröber (±20–30 %).

Vorher (lokal, CDSE-Zugang nötig):
  python training/sar_lake.py download --region ganz --nur abend --start 2014-10-01
  python training/sar_lake.py wind --region ganz
Dann:
  python training/sat_arme.py
  -> results/sat_arme/profile.csv (Median je Arm und 2-km-Abschnitt je Klasse), arme.csv (je Szene und Arm),
     karten.png (Median-Karten je Klasse), profile.png (Wind entlang der Arme)
"""
import glob, os, sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import breva_daten as B  # noqa: E402
import sar_lake as SL  # noqa: E402
import see_achse as SA  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results", "sat_arme")
ROME = "Europe/Rome"


def szenen():
    sc = pd.read_csv(f"{SL.OUT}/scenes.csv")
    sc["te"] = pd.to_datetime(sc.file.str[:15], format="%Y%m%dT%H%M%S", utc=True)
    sc["lokal"] = sc.te.dt.tz_convert(ROME)
    sc = sc[sc.lokal.dt.hour >= 12].copy()                     # Abendüberflüge
    sc["wind"] = [f"{SL.OUT}/wind/{f[:-4]}.npz" for f in sc.file]
    sc = sc[[os.path.exists(w) for w in sc.wind]]
    sc["tag"] = sc.lokal.dt.tz_localize(None).dt.normalize()
    return sc


def klassen(sc):
    T = B.tage()
    if T is None:                                              # tage() schreibt results/breva_tage.csv
        T = pd.read_csv(os.path.join(ROOT, "results", "breva_tage.csv"), index_col=0, parse_dates=True)
    T.index = pd.to_datetime(T.index)
    if T.index.tz is not None:
        T.index = T.index.tz_localize(None)
    T.index = T.index.normalize()
    m = sc.merge(T[["breva", "breva_lang", "breva_ende", "breva_h"]], left_on="tag", right_index=True, how="left")
    stunde = m.lokal.dt.hour + m.lokal.dt.minute / 60
    sommer = m.lokal.dt.month.between(4, 9)
    laeuft = m.breva_ende.astype(float) + 1 >= stunde              # letzte Breva-Stunde reicht bis zum Überflug
    m["klasse"] = np.select([(m.breva == 1) & (m.breva_lang == 1) & laeuft, m.breva == 1, sommer & (m.breva == 0)],
                            ["lang", "kurz", "ruhig"], "")
    return m[m.klasse != ""]


def main():
    SL.set_region("ganz")
    os.makedirs(OUT, exist_ok=True)
    water = SL.clean_mask(np.load(f"{SL.OUT}/water_mask.npy"))
    H, W = water.shape
    arm, km, arme, laengen = SA.zonen(H, W, SL.BBOX, water)
    abschnitt = np.floor(km / 2) * 2
    sc = klassen(szenen())
    print(f"{len(sc)} Abendszenen: " + ", ".join(f"{k} {n}" for k, n in sc.klasse.value_counts().items()), flush=True)
    rows, stapel = [], {k: [] for k in ("lang", "kurz", "ruhig")}
    for s in sc.itertuples():
        v = np.load(s.wind)["v"].astype(float) * 1.94384          # m/s -> kn
        if np.isfinite(v[water]).mean() < 0.5:
            continue
        stapel[s.klasse].append(v)
        for i, n in enumerate(arme):
            sel = (arm == i) & np.isfinite(v)
            if sel.sum() < 30:
                continue
            for a in np.unique(abschnitt[sel]):
                x = v[sel & (abschnitt == a)]
                if len(x) >= 10:
                    rows.append(dict(datum=s.tag.date(), klasse=s.klasse, arm=n, km=a, kn=np.median(x), anteil_14=(x >= 14).mean()))
    R = pd.DataFrame(rows)
    R.to_csv(f"{OUT}/arme.csv", index=False)
    P = R.groupby(["klasse", "arm", "km"]).agg(kn=("kn", "median"), kn_q25=("kn", lambda x: x.quantile(.25)),
                                             kn_q75=("kn", lambda x: x.quantile(.75)), anteil_14=("anteil_14", "mean"),
                                             szenen=("kn", "size")).reset_index()
    P.to_csv(f"{OUT}/profile.csv", index=False)
    Z = R.groupby(["klasse", "arm"]).agg(kn=("kn", "median"), anteil_14=("anteil_14", "mean"), szenen=("datum", "nunique"))
    print("\nMedian Wind je Arm (kn) und Anteil der Fläche ≥14 kn:\n", Z.unstack(0).round(2).to_string())

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 3, figsize=(15, 7))
    for a_, k in zip(ax, ("lang", "kurz", "ruhig")):
        if stapel[k]:
            M = np.nanmedian(np.stack(stapel[k]), axis=0)
            M[~water] = np.nan
            im = a_.imshow(M, cmap="viridis", vmin=0, vmax=22, extent=[SL.BBOX[0], SL.BBOX[2], SL.BBOX[1], SL.BBOX[3]])
        a_.set_title(f"{k} ({len(stapel[k])} Abende)")
        a_.set_xticks([]); a_.set_yticks([])
    fig.colorbar(im, ax=ax, shrink=0.7, label="Wind auf dem Wasser (kn), Median")
    fig.suptitle("Sentinel-1 Abendüberflüge: Wind auf dem See nach Breva-Klasse (oben gemessen)")
    fig.savefig(f"{OUT}/karten.png", dpi=130, bbox_inches="tight")
    fig, ax = plt.subplots(1, len(arme), figsize=(5 * len(arme), 4), sharey=True)
    for a_, n in zip(np.atleast_1d(ax), arme):
        for k, c in (("lang", "#1a9850"), ("kurz", "#e0a100"), ("ruhig", "#8c8c8c")):
            q = P[(P.klasse == k) & (P.arm == n)]
            a_.plot(q.km, q.kn, color=c, label=k, lw=2)
            a_.fill_between(q.km, q.kn_q25, q.kn_q75, color=c, alpha=0.15)
        a_.axhline(14, ls=":", color="#1a9850"); a_.set_title(f"Arm {n}"); a_.set_xlabel("km ab Nordende des Arms")
    np.atleast_1d(ax)[0].set_ylabel("Wind (kn), Median und Quartile"); np.atleast_1d(ax)[0].legend()
    fig.savefig(f"{OUT}/profile.png", dpi=130, bbox_inches="tight")
    print(f"\n-> {OUT}/karten.png, profile.png, profile.csv, arme.csv")


if __name__ == "__main__":
    main()
