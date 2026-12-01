/* Messungen fremder Stationen archivieren und live bereitstellen (läuft als GitHub Action, siehe messungen.yml).

   Quellen (Liste EXTERN in app/spots.js):
   - cml: Centro Meteo Lombardo, realtime.txt – frei, nur http, eine Momentaufnahme (alle paar Minuten überschrieben).
          Wir holen sie alle 15 min; das Archiv sammelt die Momentaufnahmen.
   - wu:  Weather Underground (PWS-API), 5-min-Werte des Tages; braucht das Secret WU_API_KEY.

   node tools/messungen.js <archiv-ordner>
     -> stationen/<ID>/JJJJ-MM.csv   eine Zeile je Messzeit (UTC, kn), ohne Doppelte
        stationen/live.json          letzte 12 h je Station aus dem Archiv (für die App, über raw.githubusercontent.com)
*/
const fs = require("fs"), path = require("path"), vm = require("vm");
const OUT = process.argv[2] || "archiv-wt";
const KEY = process.env.WU_API_KEY || "";
const S = {};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, "..", "app", "spots.js"), "utf8") + ";this.EXTERN = EXTERN;", S);
const KMH2KN = 0.539957;
const COLS = ["time_utc", "kn", "boe_kn", "dir", "kn_akt", "kn_max_tag", "zeit_max_tag", "temp_c", "rh", "taupunkt_c",
  "druck_hpa", "regen_mm_h", "regen_tag_mm"];

/* Ortszeit Europe/Rome -> UTC (ISO) */
function romeToUtc(y, mo, d, h, mi) {
  const guess = Date.UTC(y, mo - 1, d, h, mi);
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Rome", hourCycle: "h23",
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
    .formatToParts(new Date(guess)).map(x => [x.type, x.value]));
  const asRome = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute);
  return new Date(guess - (asRome - guess)).toISOString().slice(0, 19) + "Z";
}

/* Centro Meteo Lombardo realtime.txt: ein Wert je Zeile, Uhrzeiten als „hh.mm“, Wind in km/h, Ortszeit.
   Zuordnung geprüft am 1.12.2026 mit der Stationsseite (Gera Lario):
    1 Datum tt/mm/jj      2 Uhrzeit             3 Temperatur          4/5 Max Temp + Zeit   6/7 Min Temp + Zeit
    8 Feuchte %           9/10 Max + Zeit       11/12 Min + Zeit      13 Taupunkt           14/15 Max + Zeit
   16/17 Min Taupunkt    18 Windchill          19/20 Min Windchill   21–23 nicht auf der Seite (vermutlich Wärmeindex)
   24 Wind jetzt km/h    25/26 Max Wind heute + Zeit                  27 Mittel 10 min km/h
   28 Richtung °         29 Richtung Text       30 Druck hPa          31 Tendenz (Text)     32/33 Max Druck + Zeit
   34/35 Min Druck + Zeit 36 Regen heute mm     37 Regenrate mm/h     38 Regen Monat        39 Regen Jahr
   40 Max Rate letzte Stunde                    41/42 Max Rate heute + Zeit                 43 nicht auf der Seite */
function parseCml(txt) {
  const L = txt.split(/\r?\n/).map(s => s.trim());
  if (L.length < 41 || !/^\d{2}\/\d{2}\/\d{2}$/.test(L[0])) throw new Error("unerwartetes Format von realtime.txt");
  const num = i => { const v = parseFloat(L[i - 1]); return Number.isFinite(v) ? v : ""; };
  const [dd, mm, yy] = L[0].split("/").map(Number);
  const [h, mi] = L[1].split(".").map(Number);
  const kn = v => v === "" ? "" : +(v * KMH2KN).toFixed(1);
  const hhmm = s => (s || "").replace(".", ":").padStart(5, "0");
  return [{
    time_utc: romeToUtc(2000 + yy, mm, dd, h, mi), kn: kn(num(27)), boe_kn: "", dir: num(28), kn_akt: kn(num(24)),
    kn_max_tag: kn(num(25)), zeit_max_tag: hhmm(L[25]), temp_c: num(3), rh: num(8), taupunkt_c: num(13),
    druck_hpa: num(30), regen_mm_h: num(37), regen_tag_mm: num(36)
  }];
}

async function fetchText(url) {
  const r = await fetch(url, { signal: AbortSignal.timeout(30000), headers: { "User-Agent": "wind-como-archiv (github.com/c-ruprecht/wind-como)" } });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.text();
}

async function wuDay(id) {
  const u = `https://api.weather.com/v2/pws/observations/all/1day?stationId=${id}&format=json&units=m&numericPrecision=decimal&apiKey=${KEY}`;
  const r = await fetch(u, { signal: AbortSignal.timeout(30000) });
  if (r.status === 204) return [];
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const b = await r.json();
  return (b.observations || []).map(o => ({
    time_utc: o.obsTimeUtc, kn: o.metric?.windspeedAvg != null ? +(o.metric.windspeedAvg * KMH2KN).toFixed(1) : "",
    boe_kn: o.metric?.windgustHigh != null ? +(o.metric.windgustHigh * KMH2KN).toFixed(1) : "", dir: o.winddirAvg ?? "",
    temp_c: o.metric?.tempAvg ?? "", rh: o.humidityAvg ?? "", druck_hpa: o.metric?.pressureMax ?? "", regen_mm_h: o.metric?.precipRate ?? ""
  }));
}

function readCsv(f) {
  if (!fs.existsSync(f)) return [];
  const [head, ...lines] = fs.readFileSync(f, "utf8").trim().split("\n");
  const h = head.split(",");
  return lines.filter(Boolean).map(l => Object.fromEntries(l.split(",").map((v, i) => [h[i], v])));
}

function append(id, rows) {
  let neu = 0;
  const byMonth = {};
  for (const r of rows) (byMonth[r.time_utc.slice(0, 7)] ??= []).push(r);
  for (const [m, rs] of Object.entries(byMonth)) {
    const dir = path.join(OUT, "stationen", id); fs.mkdirSync(dir, { recursive: true });
    const f = path.join(dir, `${m}.csv`);
    const have = new Set(readCsv(f).map(r => r.time_utc));
    if (!fs.existsSync(f)) fs.writeFileSync(f, COLS.join(",") + "\n");
    const add = rs.filter(r => !have.has(r.time_utc)).sort((a, b) => a.time_utc.localeCompare(b.time_utc));
    if (add.length) fs.appendFileSync(f, add.map(r => COLS.map(c => r[c] ?? "").join(",")).join("\n") + "\n");
    neu += add.length;
  }
  return neu;
}

/* letzte 12 h aus dem Archiv (dieser und letzter Monat) */
function recent(id) {
  const since = Date.now() - 12 * 3600e3, now = new Date();
  const months = [now, new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1))].map(d => d.toISOString().slice(0, 7));
  return months.flatMap(m => readCsv(path.join(OUT, "stationen", id, `${m}.csv`)))
    .filter(r => Date.parse(r.time_utc) >= since && r.kn !== "")
    .sort((a, b) => a.time_utc.localeCompare(b.time_utc))
    .map(r => ({ t: r.time_utc, kn: +r.kn, boe: r.boe_kn === "" ? null : +r.boe_kn, dir: r.dir === "" ? null : +r.dir,
      akt: r.kn_akt == null || r.kn_akt === "" ? null : +r.kn_akt }));
}

async function main() {
  const fl = path.join(OUT, "stationen", "live.json");
  const live = { aktualisiert: new Date().toISOString(), stationen: {} };
  try { Object.assign(live.stationen, JSON.parse(fs.readFileSync(fl, "utf8")).stationen || {}); } catch (e) {}
  for (const st of S.EXTERN) {
    try {
      let rows;
      if (st.quelle === "cml") rows = parseCml(await fetchText(st.url));
      else if (st.quelle === "wu") { if (!KEY) { console.log(`${st.id}: kein WU_API_KEY – übersprungen`); continue; } rows = await wuDay(st.id); }
      else continue;
      const neu = append(st.id, rows);
      const series = recent(st.id);
      if (series.length) live.stationen[st.id] = { name: st.name, letzte: series[series.length - 1], serie: series };
      console.log(`${st.id}: ${rows.length} Werte, ${neu} neu archiviert, letzte ${rows.at(-1)?.time_utc ?? "–"} (${rows.at(-1)?.kn ?? "–"} kn)`);
    } catch (e) { console.warn(`${st.id}: ${e.message || e}`); }
  }
  fs.mkdirSync(path.dirname(fl), { recursive: true });
  fs.writeFileSync(fl, JSON.stringify(live));
}

if (require.main === module) main().catch(e => { console.error(e); process.exit(1); });
module.exports = { parseCml, romeToUtc };
