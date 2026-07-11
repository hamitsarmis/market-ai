/* MSS Trade Viewer — TradingView lightweight-charts üstünde trade + MFE/MAE görselleştirme.
 * Veri: ../data/mss_full_trades.jsonl (311 trade) ve ../data/crypto_5m_full/<SYM>.json.
 * Tüm zamanlar UTC; kline dosyaları [ms,o,h,l,c]. Grafik 5m native, 15m/30m/1h yeniden
 * örnekleme yalnız görünümdür — trade işaretleri kova başlangıcına yaslanır. */
"use strict";

const SYMS = ["XAUUSDT", "XAGUSDT", "XPTUSDT", "XPDUSDT",
              "BZUSDT", "CLUSDT", "COPPERUSDT", "NATGASUSDT"];
const LWC = window.LightweightCharts;

const state = {
  trades: [],          // all trades, chronological
  klines: {},          // sym -> 5m bars [[ms,o,h,l,c],...]
  sym: "XAUUSDT",
  tf: 5,               // minutes (display only)
  tag: "all",
  scope: "sym",
  sortKey: "t_in",
  sortDir: 1,
  sel: null,           // selected trade object
  viewBars: [],        // currently displayed (resampled) bars
  timeIdx: new Map(),  // bar time (s) -> index into viewBars
};

let chart, candleSeries;
let overlaySeries = [];      // per-selection line series to remove on change

const $ = (s) => document.querySelector(s);
const fmt = (x, d = 2) => (x == null ? "—" : Number(x).toFixed(d));
const parseT = (s) => Date.parse(s.replace(" ", "T") + ":00Z") / 1000;  // UTC seconds
const snap = (t) => t - (t % (state.tf * 60));
const cls = (x) => (x > 0 ? "pos" : x < 0 ? "neg" : "");

/* ---------------- data ---------------- */

async function loadTrades() {
  const txt = await (await fetch("../data/mss_full_trades.jsonl")).text();
  state.trades = txt.split("\n").filter(Boolean).map(JSON.parse);
  state.trades.forEach((t, i) => {
    t._id = i;
    t._tin = parseT(t.t_in);
    t._tout = parseT(t.t_out);
    // MFE/MAE price levels (bps are favorable-signed → dir maps to price side)
    t._mfePx = t.entry * (1 + t.dir * t.mfe_bps / 1e4);
    t._maePx = t.entry * (1 + t.dir * t.mae_bps / 1e4);
  });
}

async function loadKlines(sym) {
  if (!state.klines[sym]) {
    const r = await fetch(`../data/crypto_5m_full/${sym}.json`);
    if (!r.ok) throw new Error(`${sym}.json → HTTP ${r.status}`);
    state.klines[sym] = await r.json();
  }
  return state.klines[sym];
}

function resample(bars, mins) {
  if (mins === 5) return bars;
  const w = mins * 60000, out = [];
  let cur = null;
  for (const b of bars) {
    const key = b[0] - (b[0] % w);
    if (!cur || cur[0] !== key) {
      if (cur) out.push(cur);
      cur = [key, b[1], b[2], b[3], b[4]];
    } else {
      cur[2] = Math.max(cur[2], b[2]);
      cur[3] = Math.min(cur[3], b[3]);
      cur[4] = b[4];
    }
  }
  if (cur) out.push(cur);
  return out;
}

/* ---------------- chart ---------------- */

function initChart() {
  chart = LWC.createChart($("#chart"), {
    autoSize: true,
    layout: { background: { color: "#131722" }, textColor: "#d1d4dc" },
    grid: { vertLines: { color: "#1e222d" }, horzLines: { color: "#1e222d" } },
    crosshair: { mode: LWC.CrosshairMode.Normal },
    timeScale: { timeVisible: true, secondsVisible: false, borderColor: "#2a2e39" },
    rightPriceScale: { borderColor: "#2a2e39" },
  });
  candleSeries = chart.addCandlestickSeries({
    upColor: "#26a69a", downColor: "#ef5350", borderVisible: false,
    wickUpColor: "#26a69a", wickDownColor: "#ef5350",
  });
  // TradingView-style OHLC legend: follow the crosshair, fall back to the last bar
  chart.subscribeCrosshairMove((p) => updateLegend(p && p.time != null ? p.time : null));
}

function updateLegend(time) {
  const bars = state.viewBars;
  if (!bars.length) return;
  const i = time != null && state.timeIdx.has(time) ? state.timeIdx.get(time) : bars.length - 1;
  const b = bars[i];
  const prevC = i > 0 ? bars[i - 1][4] : b[1];
  const dirColor = b[4] >= b[1] ? "#26a69a" : "#ef5350";
  const chg = b[4] - prevC, chgP = prevC ? 100 * chg / prevC : 0;
  const chgColor = chg >= 0 ? "#26a69a" : "#ef5350";
  const f = (x) => x.toFixed(Math.abs(x) >= 100 ? 2 : 4);
  $("#ohlc").innerHTML =
    `<b>${state.sym}</b> · ${state.tf === 60 ? "1h" : state.tf + "m"}` +
    `<span style="color:${dirColor}">O ${f(b[1])}</span>` +
    `<span style="color:${dirColor}">H ${f(b[2])}</span>` +
    `<span style="color:${dirColor}">L ${f(b[3])}</span>` +
    `<span style="color:${dirColor}">C ${f(b[4])}</span>` +
    `<span style="color:${chgColor}">${chg >= 0 ? "+" : "−"}${f(Math.abs(chg))} ` +
    `(${chgP >= 0 ? "+" : ""}${chgP.toFixed(2)}%)</span>`;
}

function symTrades() {
  return state.trades.filter((t) => t.sym === state.sym);
}

function renderChart() {
  const bars = resample(state.klines[state.sym], state.tf);
  state.viewBars = bars;
  state.timeIdx = new Map(bars.map((b, i) => [b[0] / 1000, i]));
  candleSeries.setData(bars.map((b) => ({
    time: b[0] / 1000, open: b[1], high: b[2], low: b[3], close: b[4],
  })));
  renderMarkers();
  updateLegend(null);
}

function renderMarkers() {
  const sel = state.sel;
  const markers = [];
  for (const t of symTrades()) {
    if (state.tag !== "all" && t.tag !== state.tag) continue;
    const isSel = sel && sel._id === t._id;
    markers.push({
      time: snap(t._tin),
      position: t.dir > 0 ? "belowBar" : "aboveBar",
      shape: t.dir > 0 ? "arrowUp" : "arrowDown",
      color: t.dir > 0 ? "#26a69a" : "#ef5350",
      size: isSel ? 2 : 1,
      text: isSel ? `giriş ${fmt(t.entry, 4)}` : "",
    });
    markers.push({
      time: snap(t._tout),
      position: "aboveBar",
      shape: "circle",
      color: t.ret_bps_net > 0 ? "#26a69a" : "#ef5350",
      size: isSel ? 2 : 1,
      text: isSel ? `${t.tag} ${t.ret_bps_net > 0 ? "+" : ""}${fmt(t.ret_bps_net, 1)}bps` : "",
    });
  }
  markers.sort((a, b) => a.time - b.time);
  candleSeries.setMarkers(markers);
}

function clearOverlays() {
  overlaySeries.forEach((s) => chart.removeSeries(s));
  overlaySeries = [];
  $("#tradeinfo").style.display = "none";
}

function drawTradeLevels(t) {
  clearOverlays();
  let t0 = snap(t._tin), t1 = snap(t._tout);
  if (t1 <= t0) t1 = t0 + state.tf * 60;        // same display bucket
  const mk = (value, color, style, title) => {
    const s = chart.addLineSeries({
      color, lineWidth: 1, lineStyle: style,
      priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    });
    s.setData([{ time: t0, value }, { time: t1, value }]);
    overlaySeries.push(s);
    return { color, title, value };
  };
  const rows = [
    mk(t.entry, "#d1d4dc", LWC.LineStyle.Solid, "Giriş"),
    mk(t.sl, "#ef5350", LWC.LineStyle.Dashed, "SL"),
    mk(t.tp, "#26a69a", LWC.LineStyle.Dashed, "TP"),
    mk(t._mfePx, "#2962ff", LWC.LineStyle.Dotted, `MFE ${fmt(t.mfe_R)}R / ${fmt(t.mfe_bps, 1)}bps`),
    mk(t._maePx, "#ff9800", LWC.LineStyle.Dotted, `MAE ${fmt(t.mae_R)}R / ${fmt(t.mae_bps, 1)}bps`),
  ];
  const pad = Math.max(40 * state.tf * 60, (t1 - t0) * 1.5);
  chart.timeScale().setVisibleRange({ from: t0 - pad, to: t1 + pad });

  const info = $("#tradeinfo");
  info.innerHTML =
    `<b>${t.sym}</b> · <span class="${t.dir > 0 ? "dirL" : "dirS"}">${t.dir > 0 ? "LONG" : "SHORT"}</span>` +
    ` · ${t.t_in} → ${t.t_out} UTC (${t.hold_min}dk) · <b class="${cls(t.ret_bps_net)}">${fmt(t.ret_bps_net, 1)}bps net</b>` +
    `<table>` +
    rows.map((r) => `<tr><td><span class="sw" style="background:${r.color}"></span>${r.title}</td>` +
                    `<td>${fmt(r.value, 4)}</td></tr>`).join("") +
    `<tr><td>no-exit MFE/MAE</td><td>${fmt(t.mfe_nostop_R)}R / ${fmt(t.mae_nostop_R)}R</td></tr>` +
    `<tr><td>yapısal R / gerç. R</td><td>${fmt(t.R_bps, 1)}bps / ${fmt(t.realized_R)}R</td></tr>` +
    `</table>`;
  info.style.display = "block";
}

/* ---------------- grid ---------------- */

const COLS = [
  ["_id", "#"], ["sym", "sembol"], ["t_in", "giriş"], ["t_out", "çıkış"],
  ["dir", "yön"], ["tag", "çıkış tipi"],
  ["ret_bps_net", "net bps"], ["ret_bps_gross", "brüt bps"], ["R_bps", "R bps"],
  ["realized_R", "gerç. R"], ["mfe_R", "MFE R"], ["mae_R", "MAE R"],
  ["mfe_nostop_R", "MFE ns"], ["mae_nostop_R", "MAE ns"],
  ["mfe_bps", "MFE bps"], ["mae_bps", "MAE bps"], ["hold_min", "tutuş dk"],
];

function gridTrades() {
  let ts = state.scope === "sym" ? symTrades() : state.trades.slice();
  if (state.tag !== "all") ts = ts.filter((t) => t.tag === state.tag);
  const k = state.sortKey, d = state.sortDir;
  ts.sort((a, b) => {
    const x = a[k], y = b[k];
    if (x == null && y == null) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * d;
  });
  return ts;
}

function renderGrid() {
  const thead = $("table.grid thead");
  thead.innerHTML = "<tr>" + COLS.map(([k, lbl]) =>
    `<th data-key="${k}">${lbl}${state.sortKey === k ? (state.sortDir > 0 ? " ▲" : " ▼") : ""}</th>`
  ).join("") + "</tr>";
  thead.querySelectorAll("th").forEach((th) => th.onclick = () => {
    const k = th.dataset.key;
    if (state.sortKey === k) state.sortDir *= -1;
    else { state.sortKey = k; state.sortDir = 1; }
    renderGrid();
  });

  const ts = gridTrades();
  const tbody = $("table.grid tbody");
  tbody.innerHTML = ts.map((t) => {
    const selCls = state.sel && state.sel._id === t._id ? "sel" : "";
    return `<tr class="${selCls}" data-id="${t._id}">` +
      `<td>${t._id + 1}</td><td>${t.sym}</td><td>${t.t_in}</td><td>${t.t_out}</td>` +
      `<td class="${t.dir > 0 ? "dirL" : "dirS"}">${t.dir > 0 ? "L" : "S"}</td><td>${t.tag}</td>` +
      `<td class="${cls(t.ret_bps_net)}">${fmt(t.ret_bps_net, 1)}</td>` +
      `<td class="${cls(t.ret_bps_gross)}">${fmt(t.ret_bps_gross, 1)}</td>` +
      `<td>${fmt(t.R_bps, 1)}</td><td>${fmt(t.realized_R)}</td>` +
      `<td class="pos">${fmt(t.mfe_R)}</td><td class="neg">${fmt(t.mae_R)}</td>` +
      `<td>${fmt(t.mfe_nostop_R)}</td><td>${fmt(t.mae_nostop_R)}</td>` +
      `<td>${fmt(t.mfe_bps, 1)}</td><td>${fmt(t.mae_bps, 1)}</td><td>${t.hold_min}</td></tr>`;
  }).join("");
  tbody.querySelectorAll("tr").forEach((tr) => tr.onclick = () => selectTrade(+tr.dataset.id));

  renderStats(ts);
}

function renderStats(ts) {
  const el = $("#stats");
  if (ts.length < 2) { el.innerHTML = `<span>n=${ts.length}</span>`; return; }
  const net = ts.map((t) => t.ret_bps_net / 1e4);
  const wins = net.filter((x) => x > 0), losses = net.filter((x) => x < 0);
  const pf = losses.length ? wins.reduce((a, b) => a + b, 0) / -losses.reduce((a, b) => a + b, 0) : Infinity;
  const mean = net.reduce((a, b) => a + b, 0) / net.length;
  const tot = net.reduce((a, b) => a + b, 0);
  el.innerHTML =
    `<span>n=<b>${net.length}</b></span>` +
    `<span>ort <b class="${cls(mean)}">${(mean * 1e4).toFixed(1)}bps</b></span>` +
    `<span>toplam <b class="${cls(tot)}">${(tot * 100).toFixed(1)}%</b></span>` +
    `<span>PF <b>${pf.toFixed(2)}</b></span>` +
    `<span>win <b>${(100 * wins.length / net.length).toFixed(0)}%</b></span>`;
}

/* ---------------- interaction ---------------- */

async function selectTrade(id) {
  const t = state.trades[id];
  state.sel = t;
  if (t.sym !== state.sym) {
    state.sym = t.sym;
    $("#symsel").value = t.sym;
    if (!await switchSymbol(false)) return;   // load failed → don't draw stale overlays
  }
  renderMarkers();
  drawTradeLevels(t);
  document.querySelectorAll("table.grid tbody tr").forEach((tr) =>
    tr.classList.toggle("sel", +tr.dataset.id === id));
}

async function switchSymbol(clearSel = true) {
  const load = $("#loading");
  load.textContent = "yükleniyor…";
  load.style.display = "flex";
  if (clearSel) { state.sel = null; }
  clearOverlays();
  try {
    await loadKlines(state.sym);
  } catch (e) {
    load.textContent = `HATA: ${e.message} — sunucu çalışıyor mu? (research/viewer/serve.sh)`;
    return false;
  }
  renderChart();
  chart.timeScale().fitContent();
  renderGrid();
  load.style.display = "none";
  return true;
}

async function main() {
  initChart();
  const sel = $("#symsel");
  sel.innerHTML = SYMS.map((s) => `<option>${s}</option>`).join("");
  sel.value = state.sym;
  sel.onchange = () => { state.sym = sel.value; switchSymbol(); };
  $("#tagsel").onchange = (e) => { state.tag = e.target.value; renderMarkers(); renderGrid(); };
  $("#scopesel").onchange = (e) => { state.scope = e.target.value; renderGrid(); };
  document.querySelectorAll(".tfbtn").forEach((b) => b.onclick = () => {
    document.querySelectorAll(".tfbtn").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    state.tf = +b.dataset.tf;
    renderChart();
    if (state.sel) drawTradeLevels(state.sel);
  });

  await loadTrades();
  await switchSymbol();
}

main().catch((e) => { $("#loading").textContent = "HATA: " + e.message; });
