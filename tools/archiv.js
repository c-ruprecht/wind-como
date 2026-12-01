/* Vorhersage-Archiv: rechnet genau das, was die App anzeigt (gleiche Dateien: app/breva_model.js, app/spots.js,
   app/model/*), und hängt es mit Kennungen an data-Dateien im Archiv-Ordner an.

   node tools/archiv.js <archiv-ordner>

   Je Lauf:
     vorhersagen.csv   eine Zeile je Zieltag × Schwelle (7-Tage-Modell) bzw. je Schwelle (Heute-Modell)
     merkmale/<JJJJ-MM>.jsonl  Eingangsgrößen je Lauf (zum späteren Nachrechnen / Modellvergleich)
   Kennungen:
     lauf_id       Zeitstempel dieses Archiv-Laufs (UTC)
     modell_id     z. B. breva7-B-14-3f2a9c1d07 = Modellart, Ziel, Schwelle, Prüfsumme der Modelldatei + Eichung
                   (ändert sich bei jedem Neutraining)
     wettermodell  Eingangsmodell (ecmwf_ifs025) und ecmwf_init = Startzeit des verwendeten Laufs (Open-Meteo-Metadaten)
     app_commit    Git-Commit des App-Codes
*/
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm"), crypto = require("crypto");

const ROOT = path.resolve(__dirname, "..");
const APP = path.join(ROOT, "app");
const OUT = path.resolve(process.argv[2] || path.join(ROOT, "archiv"));
const BrevaModel = require(path.join(APP, "breva_model.js"));
const S = (() => {
  const ctx = {};
  vm.runInNewContext(fs.readFileSync(path.join(APP, "spots.js"), "utf8") +
    ";this.X={SPOTS,STATIONS,POINTS,THRESHOLDS,MODEL_POINTS,MODEL_VARS};", ctx);
  return ctx.X;
})();
const WX = "ecmwf_ifs025";
const MS2KN = 1 / 0.514444;
const ARPA = "https://www.dati.lombardia.it/resource/647i-nhxk.json";
const readJSON = f => JSON.parse(fs.readFileSync(path.join(APP, "model", f), "utf8"));
const sha = s => crypto.createHash("sha1").update(s).digest("hex").slice(0, 10);

async function fetchJSON(url, tries = 6) {
  for (let i = 0; ; i++) {
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(60000) });
      const b = await r.json().catch(() => null);
      if (!r.ok) throw new Error((b && (b.reason || b.message)) || `${r.status}`);
      return b;
    } catch (e) {
      if (i >= tries - 1) throw e;
      await new Promise(r => setTimeout(r, 20000 * (i + 1)));   // Open-Meteo „overloaded“: bis ~5 min warten
    }
  }
}

/* wie app.js fetchModelPoints */
async function modelPoints() {
  const ids = Object.keys(S.MODEL_POINTS);
  const p = new URLSearchParams({
    latitude: ids.map(k => S.MODEL_POINTS[k][0]).join(","), longitude: ids.map(k => S.MODEL_POINTS[k][1]).join(","),
    hourly: S.MODEL_VARS.join(","), models: WX, wind_speed_unit: "kn", timezone: "Europe/Rome",
    past_days: "31", forecast_days: "7"
  });
  let res = await fetchJSON("https://api.open-meteo.com/v1/forecast?" + p);
  if (!Array.isArray(res)) res = [res];
  const H = {};
  ids.forEach((k, i) => {
    const h = res[i]?.hourly; if (!h) return;
    H[k] = { time: h.time };
    for (const v of S.MODEL_VARS) H[k][v] = h[v] || h[`${v}_${WX}`] || [];
  });
  return H;
}

/* ECMWF-Ensemble (51 Läufe, Open-Meteo Ensemble-API): Open-Meteo hebt die einzelnen Läufe nur ~3 Tage auf.
   Deshalb archivieren wir hier selbst: je Lauf und Zieltag die Breva-Chance jedes Ensemble-Mitglieds.
   Vergangenheit (Vortage, 30-Tage-Mittel) kommt aus dem normalen Lauf, ab heute 0 Uhr die Werte des Mitglieds. */
const ENS_MODEL = "ecmwf_ifs025";
async function ensemblePoints() {
  const ids = Object.keys(S.MODEL_POINTS);
  const p = new URLSearchParams({
    latitude: ids.map(k => S.MODEL_POINTS[k][0]).join(","), longitude: ids.map(k => S.MODEL_POINTS[k][1]).join(","),
    hourly: S.MODEL_VARS.join(","), models: ENS_MODEL, wind_speed_unit: "kn", timezone: "Europe/Rome", forecast_days: "8"
  });
  let res = await fetchJSON("https://ensemble-api.open-meteo.com/v1/ensemble?" + p);
  if (!Array.isArray(res)) res = [res];
  const E = {};
  ids.forEach((k, i) => { if (res[i]?.hourly) E[k] = res[i].hourly; });
  return E;
}
/* Mitglied m (0 = Kontrolllauf) in die deterministische Reihe H einsetzen, ab Datum `from` (YYYY-MM-DD) */
function spliceMember(H, E, m, from) {
  const suf = m === 0 ? "" : `_member${String(m).padStart(2, "0")}`;
  const out = {};
  for (const [k, h] of Object.entries(H)) {
    const e = E[k]; out[k] = { time: h.time };
    const pos = e ? new Map(e.time.map((t, i) => [t, i])) : new Map();
    for (const v of S.MODEL_VARS) {
      const src = e && (e[v + suf] ?? (m === 0 ? e[`${v}_member00`] : undefined));
      out[k][v] = h[v].map((x, i) => {
        const t = h.time[i];
        if (!src || t.slice(0, 10) < from || !pos.has(t)) return x;
        const y = src[pos.get(t)]; return y == null ? x : y;
      });
    }
  }
  return out;
}
function memberCount(E) {
  const e = Object.values(E)[0]; if (!e) return 0;
  return Object.keys(e).filter(c => c.startsWith(S.MODEL_VARS[0] + "_member")).length + 1;
}
const quant = (a, q) => { const b = [...a].sort((x, y) => x - y); const i = (b.length - 1) * q, lo = Math.floor(i);
  return b[lo] + (b[Math.min(lo + 1, b.length - 1)] - b[lo]) * (i - lo); };
/* je Zieltag: Chance jedes Mitglieds (geeicht wie die App) -> Mittel, Streuung, Quantile */
function ensembleRows(H, E, ds, today, man, M, base, mid) {
  const n = memberCount(E); if (n < 2) return [];
  const P = ds.map(() => []), R = ds.map(() => []);
  for (let m = 0; m < n; m++) {
    const F = BrevaModel.features(spliceMember(H, E, m, today), S.MODEL_POINTS);
    ds.forEach((d, i) => {
      if (!F[d]) return;
      const raw = BrevaModel.predictProba(M["14"], BrevaModel.vec(F[d], man.features));
      const cal = man.calib["14"] || {};
      P[i].push(BrevaModel.calibrate(cal[String(i)] ?? cal["7"], raw)); R[i].push(raw);
    });
  }
  const mean = a => a.reduce((x, y) => x + y, 0) / a.length;
  return ds.map((d, i) => {
    const p = P[i]; if (!p.length) return null;
    const mu = mean(p), sd = Math.sqrt(mean(p.map(x => (x - mu) ** 2)));
    return { ...base, modell_id: mid, ens_modell: ENS_MODEL, zieldatum: d, vorlauf: i, mitglieder: p.length,
      p_mittel: mu, p_sd: sd, p_q10: quant(p, 0.1), p_q50: quant(p, 0.5), p_q90: quant(p, 0.9),
      p_roh_mittel: mean(R[i]), anteil_ueber_50: mean(p.map(x => x >= 0.5 ? 1 : 0)) };
  }).filter(Boolean);
}

async function ecmwfInit() {
  try {
    const m = await fetchJSON(`https://api.open-meteo.com/data/${WX}/static/meta.json`, 2);
    const t = m.last_run_initialisation_time;
    return t ? new Date(t * 1000).toISOString().slice(0, 16) + "Z" : "";
  } catch (e) { return ""; }
}

/* wie app.js fetchObs / hourlyMeans / localKey */
function localKey(d) {
  const s = d.toLocaleString("sv-SE", { timeZone: "Europe/Rome" });
  return s.slice(0, 10) + "T" + s.slice(11, 13);
}
function hourlyMeans(sp, dmap) {
  const g = new Map();
  for (const x of sp) {
    const k = localKey(new Date(Math.ceil(x.t.getTime() / 3600e3) * 3600e3));
    if (!g.has(k)) g.set(k, []);
    g.get(k).push(x);
  }
  const out = {};
  for (const [k, xs] of g) {
    if (xs.length < 3) continue;
    let u = 0, v = 0, n = 0;
    for (const x of xs) { const d = dmap.get(x.t.getTime()); if (d == null || d > 360) continue;
      u += -x.v * Math.sin(d * Math.PI / 180); v += -x.v * Math.cos(d * Math.PI / 180); n++; }
    out[k] = { kn: xs.reduce((a, x) => a + x.v, 0) / xs.length * MS2KN, dir: n ? (Math.atan2(-u, -v) * 180 / Math.PI + 360) % 360 : null };
  }
  return out;
}
async function observations() {
  const ids = S.STATIONS.flatMap(s => [s.speed, s.dir]);
  const since = new Date(Date.now() + 3600e3 - 44 * 3600e3).toISOString().slice(0, 19);
  const q = new URLSearchParams({ $where: `idsensore in(${ids.map(i => `'${i}'`).join(",")}) AND data > '${since}'`,
    $order: "data DESC", $limit: "20000" });
  const rows = await fetchJSON(`${ARPA}?${q}`);
  const out = {};
  for (const st of S.STATIONS) {
    const ser = id => rows.filter(r => Number(r.idsensore) === id && Number(r.valore) > -900 && (r.stato ?? "VA") !== "NV")
      .map(r => ({ t: new Date(r.data.slice(0, 19) + "+01:00"), v: Number(r.valore) })).sort((a, b) => a.t - b.t);
    const sp = ser(st.speed), di = ser(st.dir);
    if (sp.length) out[st.id] = hourlyMeans(sp, new Map(di.map(x => [x.t.getTime(), x.v])));
  }
  return out;
}

/* wie app.js fetchExtra: gemessene Sonne/Temperatur für das Heute-Modell */
async function extraObs(sens) {
  if (!sens) return {};
  const since = new Date(Date.now() + 3600e3 - 20 * 3600e3).toISOString().slice(0, 19);
  const q = new URLSearchParams({ $where: `idsensore in(${Object.values(sens).map(i => `'${i}'`).join(",")}) AND data > '${since}'`,
    $order: "data DESC", $limit: "5000" });
  const rows = await fetchJSON(`${ARPA}?${q}`);
  const out = {};
  for (const [k, id] of Object.entries(sens)) {
    const g = new Map();
    for (const r of rows) {
      if (Number(r.idsensore) !== id || Number(r.valore) <= -900 || (r.stato ?? "VA") === "NV") continue;
      const t = new Date(r.data.slice(0, 19) + "+01:00");
      const kk = localKey(new Date(Math.ceil(t.getTime() / 3600e3) * 3600e3));
      if (!g.has(kk)) g.set(kk, []);
      g.get(kk).push(Number(r.valore));
    }
    out[k] = {};
    for (const [kk, xs] of g) if (xs.length >= 3) out[k][kk] = xs.reduce((a, b) => a + b, 0) / xs.length;
  }
  return out;
}

const shiftDate = (d, n) => { const t = new Date(d + "T12:00:00Z"); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
const csvLine = a => a.map(x => x == null || (typeof x === "number" && !Number.isFinite(x)) ? "" :
  typeof x === "number" ? String(Math.round(x * 10000) / 10000) : /[",\n]/.test(String(x)) ? `"${String(x).replace(/"/g, '""')}"` : String(x)).join(",");

async function main() {
  const now = new Date();
  const lauf_id = now.toISOString().slice(0, 16) + "Z";
  const today = now.toLocaleString("sv-SE", { timeZone: "Europe/Rome" }).slice(0, 10);
  const commit = (process.env.GITHUB_SHA || "").slice(0, 10);
  const man = readJSON("manifest.json"), heuteMan = readJSON("heute.json");
  const M = {}; for (const [thr, f] of Object.entries(man.files)) M[thr] = readJSON(f);
  const ids = {};
  for (const thr of Object.keys(man.files))
    ids[thr] = `breva7-${man.ziel || "A"}-${thr}-` + sha(fs.readFileSync(path.join(APP, "model", man.files[thr]), "utf8") + JSON.stringify(man.calib[thr]));
  const [H, init] = await Promise.all([modelPoints(), ecmwfInit()]);
  const F = BrevaModel.features(H, S.MODEL_POINTS);
  const ds = Object.keys(F).filter(d => d >= today).sort().slice(0, 7);
  const rows = [];
  const base = { lauf_id, app_commit: commit, wettermodell: WX, ecmwf_init: init };
  const p7 = {};
  ds.forEach((d, i) => {
    for (const thr of S.THRESHOLDS) {
      const raw = BrevaModel.predictProba(M[thr], BrevaModel.vec(F[d], man.features));
      const cal = man.calib[String(thr)] || {};
      const p = BrevaModel.calibrate(cal[String(i)] ?? cal["7"], raw);
      p7[`${d}_${thr}`] = p;
      const cc = (man.call || {})[String(thr)] || {}, k = cc[String(i)] ?? cc["7"];
      rows.push({ ...base, art: "7tage", modell_id: ids[thr], zieldatum: d, vorlauf: i, schwelle: thr, stunde: "", p, p_roh: raw,
        call_ab: k ? k.schwelle : "", call: k ? Number(p >= k.schwelle) : "" });
      const cl = man.calib_lang;
      if (cl && String(thr) === "14") {
        const pl = Math.min(BrevaModel.calibrate(cl[String(i)] ?? cl["7"], raw), p);
        rows.push({ ...base, art: "7tage", modell_id: ids[thr], zieldatum: d, vorlauf: i, schwelle: "lang", stunde: "", p: pl, p_roh: raw,
          call_ab: "", call: "" });
      }
    }
  });
  // Heute-Modell (wie app.js heute()); ohne Messungen nur Vorhersage
  let obs = {}, obsErr = "";
  try { obs = await observations(); } catch (e) { obsErr = String(e.message || e); }
  const hourKey = h => `${today}T${String(h).padStart(2, "0")}`;
  const nowH = Number(localKey(new Date()).slice(11, 13));           // nur abgeschlossene Stunden (wie im Training)
  const hour = [...heuteMan.hours].reverse().find(h => h <= nowH && ["vercana", "samolaco", "colico"].some(st => obs[st]?.[hourKey(h)])) ?? null;
  const g = BrevaModel.brevaDay(obs, shiftDate(today, -1), heuteMan.faktor, heuteMan.faktor_col, heuteMan.lang_h);
  const ax = heuteMan.arpa_extra;
  let extra = {};
  if (ax && hour != null) { try { extra = await extraObs(ax.sensoren); } catch (e) { obsErr += ` Sonne/Temperatur: ${e.message || e}`; } }
  const hx = hour == null ? null : { ...F[today], ...BrevaModel.obsFeatures(obs, today, hour, heuteMan.faktor, heuteMan.faktor_col),
    ...(ax ? BrevaModel.arpaFeatures(extra, today, hour, ax.tal, ax.ebene) : {}),
    gestern_breva: g ? g.breva : NaN, gestern_max: g ? g.max : NaN };
  for (const ziel of Object.keys(heuteMan.ziele || { 14: 1 })) {
    const key = `${hour}_${ziel}`, m = hour == null ? null : readJSON(heuteMan.files[key]);
    const hid = `heute-${heuteMan.ziel || "A"}-${key}-` + (m ? sha(JSON.stringify(m) + JSON.stringify(heuteMan.calib[key])) : "nurvorhersage");
    const raw = m ? BrevaModel.predictProba(m, BrevaModel.vec(hx, heuteMan.features)) : null;
    const p = m ? BrevaModel.calibrate(heuteMan.calib[key], raw) : (ziel === "14" ? p7[`${today}_14`] : null);
    const k = m ? (heuteMan.call || {})[key] : (ziel === "14" ? (((man.call || {})["14"] || {})["0"]) : null);
    rows.push({ ...base, art: "heute", modell_id: hid, zieldatum: today, vorlauf: 0, schwelle: ziel, stunde: hour ?? "", p, p_roh: raw,
      call_ab: k ? k.schwelle : "", call: k && p != null ? Number(p >= k.schwelle) : "" });
  }
  // Ensemble (eigene Datei, damit vorhersagen.csv gleich bleibt); Fehler hier stoppen das Archiv nicht
  let ens = [], ensErr = "";
  try { ens = ensembleRows(H, await ensemblePoints(), ds, today, man, M, { lauf_id, app_commit: commit }, ids["14"]); }
  catch (e) { ensErr = String(e.message || e); console.warn("Ensemble:", ensErr); }
  // schreiben
  fs.mkdirSync(path.join(OUT, "merkmale"), { recursive: true });
  if (ens.length) {
    const ec = ["lauf_id", "modell_id", "ens_modell", "app_commit", "zieldatum", "vorlauf", "mitglieder", "p_mittel", "p_sd",
      "p_q10", "p_q50", "p_q90", "p_roh_mittel", "anteil_ueber_50"];
    const fe = path.join(OUT, "ensemble.csv");
    if (!fs.existsSync(fe)) fs.writeFileSync(fe, ec.join(",") + "\n");
    fs.appendFileSync(fe, ens.map(r => csvLine(ec.map(c => r[c]))).join("\n") + "\n");
    console.log(`  Ensemble ${ENS_MODEL}: ${ens[0].mitglieder} Mitglieder, ` + ens.map(r => `${r.zieldatum.slice(5)} ${(100 * r.p_mittel).toFixed(0)}±${(100 * r.p_sd).toFixed(0)}`).join("  "));
  }
  const readme = path.join(OUT, "README.md");
  if (!fs.existsSync(readme)) fs.writeFileSync(readme, `# Breva-Vorhersage-Archiv

Automatisch geschrieben von \`tools/archiv.js\` (GitHub Action „Vorhersagen archivieren“, Branch \`main\`).
Jeder Lauf rechnet genau, was die App in dem Moment anzeigt.

**vorhersagen.csv** – eine Zeile je Lauf × Zieltag × Schwelle
- \`lauf_id\`: Zeitpunkt des Archiv-Laufs (UTC)
- \`art\`: \`7tage\` (7-Tage-Modell) oder \`heute\` (Heute-Modell mit Messungen)
- \`modell_id\`: Modellart-Ziel-Schwelle-Prüfsumme (Modelldatei + Eichung); ändert sich bei jedem Neutraining
- \`wettermodell\`, \`ecmwf_init\`: Eingangsmodell und Startzeit des verwendeten Laufs (Open-Meteo)
- \`app_commit\`: Git-Commit des App-Codes
- \`zieldatum\`, \`vorlauf\` (Tage), \`schwelle\` (kn), \`stunde\` (Entscheidungsstunde des Heute-Modells, leer = nur Vorhersage)
- \`p\`: geeichte Chance (wie in der App), \`p_roh\`: Modellausgabe vor der Eichung
- \`call_ab\`: Schwelle für einen Breva-Call (≥ 70 % Präzision in der Prüfung; leer = nie erreicht), \`call\`: 1 = Call

**ensemble.csv** – je Lauf × Zieltag die Breva-Chance über die 51 Läufe des ECMWF-Ensembles (Open-Meteo hebt die
einzelnen Läufe nur ~3 Tage auf, deshalb archivieren wir sie selbst): \`p_mittel\`, \`p_sd\` (Streuung),
\`p_q10/q50/q90\`, \`anteil_ueber_50\` (Anteil der Läufe mit ≥ 50 %). Jedes Mitglied geeicht wie die App.

**merkmale/JJJJ-MM.jsonl** – je Lauf die Eingangsgrößen (zum Nachrechnen und für Modellvergleiche)
`);
  const cols = ["lauf_id", "art", "modell_id", "wettermodell", "ecmwf_init", "app_commit", "zieldatum", "vorlauf", "schwelle", "stunde", "p", "p_roh", "call_ab", "call"];
  const f = path.join(OUT, "vorhersagen.csv");
  if (!fs.existsSync(f)) fs.writeFileSync(f, cols.join(",") + "\n");
  fs.appendFileSync(f, rows.map(r => csvLine(cols.map(c => r[c]))).join("\n") + "\n");
  const rec = { lauf_id, ecmwf_init: init, wettermodell: WX, modell_ids: ids, heute_stunde: hour, obs_fehler: obsErr, ensemble_fehler: ensErr,
    merkmale: Object.fromEntries(ds.map(d => [d, F[d]])), heute_eingang: hx };
  fs.appendFileSync(path.join(OUT, "merkmale", `${today.slice(0, 7)}.jsonl`), JSON.stringify(rec) + "\n");
  console.log(`${lauf_id}: ${rows.length} Zeilen, ECMWF-Lauf ${init || "?"}, Heute-Stunde ${hour ?? "–"}${obsErr ? " (Messungen: " + obsErr + ")" : ""}`);
  for (const r of rows) console.log(`  ${r.art.padEnd(5)} ${r.zieldatum} ≥${r.schwelle} ${r.stunde === "" ? "  " : String(r.stunde).padStart(2)} ${r.p == null ? "–" : (100 * r.p).toFixed(0) + " %"}  ${r.modell_id}`);
}
main().catch(e => { console.error(e); process.exit(1); });
