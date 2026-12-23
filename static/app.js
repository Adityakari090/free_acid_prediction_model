const STATE = {
  overview: null,
  predictions: [],
  samples: [],
  parameters: null,
  guide: null,
  medians: {},
  allFeatures: [],
};

const LAG_FIELDS = ["free_acid_lag1", "free_acid_lag2"];
const PRIMARY_FIELDS = [
  "PRODN-1.PV",
  "TOTAL-ROCK.PV",
  "FI2801.PV",
  "FIC2802.PV",
  "FIC2803.PV",
  "FI2815.PV",
  "LI2802.PV",
  "GA2801-SI.PV",
  "REACT-SOLIDS.PV",
  "SLURRY-SPG.PV",
  "FILT-SPG.PV",
  "prodn_std",
];
const ENGINEERED_AUTO = new Set([
  "acid_split_ratio",
  "acid_to_rock_ratio",
  "slurry_to_prodn_ratio",
  "low_throughput_flag",
  "free_acid_diff1",
  "sa_stoich_expected",
  "sa_stoich_error",
  "sa_to_rock_deviation",
  "agitator_abcd_mean",
  "agitator_abcd_range",
  "temp_reactor_mean",
  "temp_reactor_spread",
]);

const TAB_TITLES = {
  overview: ["Overview Dashboard", "Coromandel International Ltd. Vizag PAP-02 Reactor-1 · Hourly Free Acid Monitoring"],
  predict: ["Live Predictor", "Enter hourly sensor readings to predict Free Acid and GOOD/BAD status"],
  guide: ["Control", "Target parameters for GOOD Free Acid, bad-trend alerts, waste reduction & profit suggestions"],
  hourly: ["Hourly Predictions", "Out-of-fold chronological test predictions from hourly_predictions.csv"],
  metrics: ["Models & Metrics", "Side-by-side Mode A (Soft-Sensor) and Mode B (1-Hour Forecasting) evaluation"],
  parameters: ["Dataset Parameters", "All 34 PI sensor/lab tags, cleaning breakdown, and 22 engineered & lag features"],
  confusion: ["Confusion Matrix", "Detailed GOOD / BAD classification breakdown and comparison across all 24 models"],
  files: ["Files & Artifacts", "Inspect, preview, and download every file in the project"],
};

function fmt(n, digits = 4) {
  return typeof n === "number" && Number.isFinite(n) ? n.toFixed(digits) : "—";
}

function fmtBytes(bytes) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

function badge(status) {
  const cls = status === "GOOD" ? "badge-good" : "badge-bad";
  return `<span class="badge ${cls}">${status}</span>`;
}

function stateBadge(state) {
  if (state === "GOOD" || state === "ON_TARGET") return `<span class="badge badge-good">${state}</span>`;
  if (state.startsWith("WARNING") || state === "WATCH") return `<span class="badge badge-warn">${state}</span>`;
  return `<span class="badge badge-bad">${state}</span>`;
}

function switchTab(tab) {
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  const [title, sub] = TAB_TITLES[tab] || ["Dashboard", ""];
  document.getElementById("pageTitle").textContent = title;
  document.getElementById("pageSubtitle").textContent = sub;
}

// ---------------------------------------------------------------------------
// Theme Toggle (Light / Dark)
// ---------------------------------------------------------------------------
function isDarkTheme() {
  return document.documentElement.dataset.theme === "dark";
}

function applyTheme(theme) {
  const mode = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = mode;
  try {
    localStorage.setItem("pap02_theme", mode);
  } catch (_) {}
  document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.themeChoice === mode);
  });
  if (STATE.predictions && STATE.predictions.length) {
    renderForecastChart();
  }
}

function setupThemeToggle() {
  let saved = "light";
  try {
    saved = localStorage.getItem("pap02_theme") || "light";
  } catch (_) {}
  applyTheme(saved);
  document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themeChoice));
  });
}

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------
function setupTabs() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
}

// ---------------------------------------------------------------------------
// Load Initial Data
// ---------------------------------------------------------------------------
async function loadAll() {
  const [ovRes, prRes, smRes, pmRes, gdRes] = await Promise.all([
    fetch("/api/overview"),
    fetch("/api/predictions"),
    fetch("/api/sample-hours"),
    fetch("/api/dataset-parameters"),
    fetch("/api/action-guide"),
  ]);
  STATE.overview = await ovRes.json();
  const prData = await prRes.json();
  STATE.predictions = prData.predictions || [];
  const smData = await smRes.json();
  STATE.samples = smData.samples || [];
  STATE.parameters = await pmRes.json();
  const gdData = await gdRes.json().catch(() => null);
  STATE.guide = gdRes.ok && gdData && !gdData.error && gdData.summary ? gdData : null;

  const artifact = STATE.overview.artifact || {};
  const feats = artifact.forecast_features || [];
  const meds = (artifact.forecast_scaler && artifact.forecast_scaler.medians) || [];
  STATE.allFeatures = feats;
  STATE.medians = {};
  feats.forEach((f, i) => { STATE.medians[f] = meds[i]; });

  renderOverview();
  renderForecastChart();
  renderHourlyTable();
  renderMetrics();
  renderParameters();
  renderGuideTab();
  renderConfusionMatrixTab();
  renderFiles();
  buildPredictorForm();
}

// ---------------------------------------------------------------------------
// Overview
// ---------------------------------------------------------------------------
function renderOverview() {
  const metrics = STATE.overview.metrics || {};
  const ds = metrics.dataset || {};
  const modeB = metrics.mode_b_forecasting || {};
  const entries = Object.entries(modeB).filter(([, m]) => m && typeof m.RMSE === "number");
  const bestRmseEntry = entries.length ? entries.reduce((a, b) => (a[1].RMSE <= b[1].RMSE ? a : b)) : ["—", {}];
  const bestMaeEntry = entries.length ? entries.reduce((a, b) => (a[1].MAE <= b[1].MAE ? a : b)) : ["—", {}];
  const bestRmseName = bestRmseEntry[0];
  const bestRmse = bestRmseEntry[1];
  const bestMaeName = bestMaeEntry[0];
  const bestMae = bestMaeEntry[1];

  document.getElementById("dateRangeChip").textContent =
    ds.range ? `${ds.range[0].slice(0, 10)} → ${ds.range[1].slice(0, 10)}` : "—";
  document.getElementById("testHoursChip").textContent = `${STATE.predictions.length} CV Test Hours`;

  const sub = document.getElementById("pageSubtitle");
  if (sub && ds.hours) {
    const r = ds.rows_1min ? `${ds.rows_1min.toLocaleString()} 1-min rows · ` : "";
    sub.textContent = `Coromandel International Ltd. Vizag PAP-02 Reactor-1 · ${r}${ds.hours} Hourly Buckets`;
  }
  const chartTitle = document.getElementById("overviewChartTitle");
  if (chartTitle) {
    chartTitle.textContent = `Hourly Actual vs Predicted Free Acid (${STATE.predictions.length} Test Hours)`;
  }
  const tableTitle = document.getElementById("hourlyTableTitle");
  if (tableTitle) {
    tableTitle.textContent = `Out-of-Fold Hourly Predictions (${STATE.predictions.length} Hours)`;
  }
  const limNote = document.getElementById("limitationDataNote");
  if (limNote && ds.hours) {
    const days = Math.round((ds.hours / 24) * 10) / 10;
    const goodPct = ((ds.good_hours / ds.hours) * 100).toFixed(1);
    const lowH = ds.low_hours ?? 0;
    const highH = ds.high_hours ?? (ds.hours - ds.good_hours);
    limNote.innerHTML = `<strong>Merged Dataset Coverage:</strong> ${days} days (${ds.hours} hours, ${(ds.rows_1min || 0).toLocaleString()} 1-min rows) with <strong>${ds.good_hours} GOOD</strong> (${goodPct}%), <strong>${highH} HIGH (&gt;2.5)</strong>, and <strong>${lowH} LOW (&lt;1.7)</strong>. The &lt;1.7 under-dosed failure boundary still has very few examples.`;
  }

  document.getElementById("kpiRmse").textContent = fmt(bestRmse.RMSE, 4);
  const rmseSub = document.getElementById("kpiRmseSub");
  if (rmseSub) rmseSub.textContent = bestRmseName;
  const legendBest = document.getElementById("legendBestName");
  if (legendBest) legendBest.textContent = `Best (${bestRmseName})`;
  document.getElementById("kpiR2").textContent = fmt(bestRmse.R2, 4);
  document.getElementById("kpiMae").textContent = fmt(bestMae.MAE, 4);
  const maeSub = document.getElementById("kpiMaeSub");
  if (maeSub) maeSub.textContent = bestMaeName;
  document.getElementById("kpiAcc").textContent = bestRmse.Accuracy != null ? `${(bestRmse.Accuracy * 100).toFixed(1)}%` : "—";
  document.getElementById("kpiF1").textContent = `GOOD F1: ${fmt(bestRmse.GOOD_F1, 3)}`;
  document.getElementById("kpiGoodHours").textContent = `${ds.good_hours ?? "—"} / ${ds.hours ?? "—"}`;
  document.getElementById("kpiTotalHours").textContent = ds.hours ? `${((ds.good_hours / ds.hours) * 100).toFixed(1)}% GOOD hours` : "";

  const imps = (STATE.overview.artifact && STATE.overview.artifact.soft_sensor_top_importances) || [];
  const maxImp = Math.max(...imps.map((x) => x.importance), 0.001);
  document.getElementById("overviewImportance").innerHTML = imps
    .map(
      (item) => `
      <div class="bar-row">
        <span class="bar-name" title="${item.feature}">${item.feature}</span>
        <div class="bar-track"><div class="bar-fill" style="width:${(item.importance / maxImp) * 100}%"></div></div>
        <span class="bar-val">${item.importance.toFixed(4)}</span>
      </div>`
    )
    .join("");
}

// ---------------------------------------------------------------------------
// Interactive SVG Forecast Chart
// ---------------------------------------------------------------------------
function renderForecastChart() {
  const svg = document.getElementById("forecastChart");
  const tooltip = document.getElementById("chartTooltip");
  const data = STATE.predictions;
  if (!data.length) return;

  const W = 960, H = 320;
  const pad = { top: 20, right: 20, bottom: 38, left: 50 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const allVals = data.flatMap((d) => [d.actual_free_acid, d.pred_best, d.pred_persistence, d.pred_ridge250]);
  const yMin = Math.min(1.65, Math.floor((Math.min(...allVals) - 0.05) * 10) / 10);
  const yMax = Math.max(3.05, Math.ceil((Math.max(...allVals) + 0.05) * 10) / 10);

  const xPos = (i) => pad.left + (i / Math.max(data.length - 1, 1)) * plotW;
  const yPos = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

  const pathFor = (key) =>
    data.map((d, i) => `${i === 0 ? "M" : "L"}${xPos(i).toFixed(1)},${yPos(d[key]).toFixed(1)}`).join(" ");

  // Horizontal grid ticks
  const ticks = [];
  for (let t = Math.ceil(yMin * 5) / 5; t <= yMax + 0.001; t += 0.2) {
    ticks.push(Number(t.toFixed(2)));
  }

  const goodTop = yPos(Math.min(2.5, yMax));
  const goodBot = yPos(Math.max(1.7, yMin));

  const xTicks = [0, Math.floor(data.length / 4), Math.floor(data.length / 2), Math.floor((3 * data.length) / 4), data.length - 1];

  const dark = isDarkTheme();
  const cGoodFill = dark ? "rgba(74,222,128,0.12)" : "rgba(22,163,74,0.09)";
  const cGoodLine = dark ? "rgba(74,222,128,0.55)" : "rgba(22,163,74,0.55)";
  const cGrid = dark ? "#2e2e2b" : "#e4e4df";
  const cAxis = dark ? "#a8a8a1" : "#6b6863";
  const cActual = dark ? "#60a5fa" : "#2563eb";
  const cBest = dark ? "#4ade80" : "#16a34a";
  const cLag = dark ? "#a1a1aa" : "#64748b";
  const cRidge = dark ? "#facc15" : "#d97706";
  const cHoverLine = dark ? "#6b6863" : "#94a3b8";
  const cDotStroke = dark ? "#181817" : "#ffffff";

  svg.innerHTML = `
    <rect x="${pad.left}" y="${goodTop}" width="${plotW}" height="${Math.max(goodBot - goodTop, 0)}" fill="${cGoodFill}" />
    <line x1="${pad.left}" y1="${yPos(2.5)}" x2="${W - pad.right}" y2="${yPos(2.5)}" stroke="${cGoodLine}" stroke-width="1.2" stroke-dasharray="5 4" />
    <line x1="${pad.left}" y1="${yPos(1.7)}" x2="${W - pad.right}" y2="${yPos(1.7)}" stroke="${cGoodLine}" stroke-width="1.2" stroke-dasharray="5 4" />
    ${ticks
      .map(
        (t) => `
      <line x1="${pad.left}" y1="${yPos(t)}" x2="${W - pad.right}" y2="${yPos(t)}" stroke="${cGrid}" />
      <text x="${pad.left - 8}" y="${yPos(t) + 4}" text-anchor="end" fill="${cAxis}" font-size="11.5" font-family="ui-monospace,monospace">${t.toFixed(1)}</text>`
      )
      .join("")}
    ${xTicks
      .map(
        (i) => `
      <text x="${xPos(i)}" y="${H - 12}" text-anchor="middle" fill="${cAxis}" font-size="11" font-family="ui-monospace,monospace">${data[i].hour.slice(5, 16)}</text>`
      )
      .join("")}
    <path d="${pathFor("pred_ridge250")}" fill="none" stroke="${cRidge}" stroke-width="1.5" opacity="0.82" />
    <path d="${pathFor("pred_persistence")}" fill="none" stroke="${cLag}" stroke-width="1.5" stroke-dasharray="4 3" opacity="0.85" />
    <path d="${pathFor("pred_best")}" fill="none" stroke="${cBest}" stroke-width="2.2" />
    <path d="${pathFor("actual_free_acid")}" fill="none" stroke="${cActual}" stroke-width="2.5" />
    <line id="hoverLine" x1="0" y1="${pad.top}" x2="0" y2="${H - pad.bottom}" stroke="${cHoverLine}" stroke-dasharray="3 3" visibility="hidden" />
    <circle id="hoverDot" cx="0" cy="0" r="5" fill="${cActual}" stroke="${cDotStroke}" stroke-width="2" visibility="hidden" />
    <rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" id="chartHit" />
  `;

  const hit = document.getElementById("chartHit");
  const hoverLine = document.getElementById("hoverLine");
  const hoverDot = document.getElementById("hoverDot");

  hit.addEventListener("mousemove", (ev) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((ev.clientX - rect.left) / rect.width) * W;
    const idx = Math.max(0, Math.min(data.length - 1, Math.round(((relX - pad.left) / plotW) * (data.length - 1))));
    const d = data[idx];
    const cx = xPos(idx);
    const cy = yPos(d.actual_free_acid);

    hoverLine.setAttribute("x1", cx);
    hoverLine.setAttribute("x2", cx);
    hoverLine.setAttribute("visibility", "visible");
    hoverDot.setAttribute("cx", cx);
    hoverDot.setAttribute("cy", cy);
    hoverDot.setAttribute("visibility", "visible");

    tooltip.classList.remove("hidden");
    tooltip.innerHTML = `
      <div style="color:${dark ? "#efefec" : "#1c1917"};font-weight:600;margin-bottom:4px">${d.hour}</div>
      <div style="color:${cActual}">Actual: ${d.actual_free_acid.toFixed(4)} (${d.actual_status})</div>
      <div style="color:${cBest}">Best:   ${d.pred_best.toFixed(4)} (${d.pred_status_best})</div>
      <div style="color:${cLag}">Lag1:   ${d.pred_persistence.toFixed(4)}</div>
      <div style="color:${cRidge}">Ridge:  ${d.pred_ridge250.toFixed(4)}</div>
      <div style="color:${cAxis}">AbsErr: ${d.abs_err_best.toFixed(4)}</div>
    `;
    const leftPx = ev.clientX - rect.left + 14;
    const flip = leftPx + 210 > rect.width;
    tooltip.style.left = `${flip ? leftPx - 220 : leftPx}px`;
    tooltip.style.top = `${Math.max(8, ev.clientY - rect.top - 24)}px`;
  });

  hit.addEventListener("mouseleave", () => {
    hoverLine.setAttribute("visibility", "hidden");
    hoverDot.setAttribute("visibility", "hidden");
    tooltip.classList.add("hidden");
  });
}

// ---------------------------------------------------------------------------
// Hourly Predictions Table
// ---------------------------------------------------------------------------
function renderHourlyTable() {
  const q = (document.getElementById("predSearch").value || "").trim().toLowerCase();
  const filt = document.getElementById("predFilter").value;

  const filtered = STATE.predictions.filter((r) => {
    if (q && !r.hour.toLowerCase().includes(q)) return false;
    if (filt === "GOOD" && r.actual_status !== "GOOD") return false;
    if (filt === "BAD" && r.actual_status !== "BAD") return false;
    if (filt === "MISMATCH" && r.actual_status === r.pred_status_best) return false;
    return true;
  });

  document.getElementById("hourlyTableBody").innerHTML = filtered
    .map((r) => {
      const mismatch = r.actual_status !== r.pred_status_best;
      return `
        <tr class="${mismatch ? "row-mismatch" : ""}">
          <td style="font-family:var(--mono)">${r.hour}</td>
          <td class="num">${r.actual_free_acid.toFixed(4)}</td>
          <td>${badge(r.actual_status)}</td>
          <td class="num">${r.pred_persistence.toFixed(4)}</td>
          <td class="num">${r.pred_ridge250.toFixed(4)}</td>
          <td class="num">${r.pred_rf.toFixed(4)}</td>
          <td class="num"><strong>${r.pred_best.toFixed(4)}</strong></td>
          <td>${badge(r.pred_status_best)}</td>
          <td class="num">${r.abs_err_best.toFixed(4)}</td>
        </tr>`;
    })
    .join("");

  const misCount = filtered.filter((r) => r.actual_status !== r.pred_status_best).length;
  document.getElementById("hourlyTableFoot").textContent =
    `Showing ${filtered.length} of ${STATE.predictions.length} hourly test records · ${misCount} status mismatch(es) highlighted.`;
}

// ---------------------------------------------------------------------------
// Models & Metrics
// ---------------------------------------------------------------------------
function buildMetricsTable(elId, obj) {
  const entries = Object.entries(obj || {});
  const head = `
    <thead>
      <tr>
        <th>Model</th>
        <th>MAE</th>
        <th>RMSE</th>
        <th>R²</th>
        <th>Accuracy</th>
        <th>Precision</th>
        <th>Recall</th>
        <th>GOOD F1</th>
        <th>TP / FP / TN / FN</th>
      </tr>
    </thead>`;
  const rows = entries
    .map(
      ([name, m]) => `
      <tr>
        <td style="font-family:var(--mono);font-weight:600">${name}</td>
        <td class="num">${fmt(m.MAE, 4)}</td>
        <td class="num">${fmt(m.RMSE, 4)}</td>
        <td class="num">${fmt(m.R2, 4)}</td>
        <td class="num">${(m.Accuracy * 100).toFixed(1)}%</td>
        <td class="num">${fmt(m.GOOD_Precision, 3)}</td>
        <td class="num">${fmt(m.GOOD_Recall, 3)}</td>
        <td class="num">${fmt(m.GOOD_F1, 3)}</td>
        <td class="num">${m.TP_GOOD}/${m.FP_GOOD}/${m.TN_BAD}/${m.FN_GOOD}</td>
      </tr>`
    )
    .join("");
  document.getElementById(elId).innerHTML = `${head}<tbody>${rows}</tbody>`;
}

function renderMetrics() {
  const metrics = STATE.overview.metrics || {};
  const modeA = metrics.mode_a_soft_sensor || {};
  const modeB = metrics.mode_b_forecasting || {};
  buildMetricsTable("modeATable", modeA);
  buildMetricsTable("modeBTable", modeB);

  const rmseItems = [
    ...Object.entries(modeB).map(([k, v]) => ({ label: `B: ${k}`, val: v.RMSE })),
    ...Object.entries(modeA).filter(([k]) => k !== "Persistence_Lag1").map(([k, v]) => ({ label: `A: ${k}`, val: v.RMSE })),
  ].sort((a, b) => a.val - b.val);
  const maxRmse = Math.max(...rmseItems.map((x) => x.val), 0.01);

  document.getElementById("rmseBars").innerHTML = rmseItems
    .map(
      (item) => `
      <div class="bar-row">
        <span class="bar-name" title="${item.label}">${item.label}</span>
        <div class="bar-track"><div class="bar-fill" style="width:${(item.val / maxRmse) * 100}%"></div></div>
        <span class="bar-val">${item.val.toFixed(4)}</span>
      </div>`
    )
    .join("");
}

// ---------------------------------------------------------------------------
// Dedicated Confusion Matrix Feature Tab
// ---------------------------------------------------------------------------
function renderConfusionMatrixTab() {
  const metrics = STATE.overview.metrics || {};
  const modeB = metrics.mode_b_forecasting || {};
  const modeA = metrics.mode_a_soft_sensor || {};

  const rows = [];
  Object.entries(modeB).forEach(([name, m]) => rows.push({ mode: "B", label: `Mode B · ${name}`, name, m }));
  Object.entries(modeA).forEach(([name, m]) => rows.push({ mode: "A", label: `Mode A · ${name}`, name, m }));
  if (!rows.length) return;

  const sel = document.getElementById("cmTabModelSelect");
  const modeFilter = document.getElementById("cmModeFilter");
  if (!sel || !modeFilter) return;

  sel.innerHTML = rows.map((r) => `<option value="${r.label}">${r.label}</option>`).join("");
  const bestB = Object.entries(modeB).reduce((a, b) => (a[1].RMSE <= b[1].RMSE ? a : b));
  const defaultLabel = bestB ? `Mode B · ${bestB[0]}` : rows[0].label;
  sel.value = rows.some((r) => r.label === defaultLabel) ? defaultLabel : rows[0].label;

  const drawSelected = () => {
    const picked = rows.find((r) => r.label === sel.value) || rows[0];
    const m = picked.m;
    const tp = m.TP_GOOD || 0, fp = m.FP_GOOD || 0, tn = m.TN_BAD || 0, fn = m.FN_GOOD || 0;
    const total = tp + fp + tn + fn || 1;
    const spec = (tn + fp) ? tn / (tn + fp) : 0;

    document.getElementById("cmAcc").textContent = `${((m.Accuracy || 0) * 100).toFixed(1)}%`;
    document.getElementById("cmModelSub").textContent = picked.name;
    document.getElementById("cmPrec").textContent = fmt(m.GOOD_Precision, 3);
    document.getElementById("cmRec").textContent = fmt(m.GOOD_Recall, 3);
    document.getElementById("cmF1").textContent = fmt(m.GOOD_F1, 3);
    document.getElementById("cmSpec").textContent = `${(spec * 100).toFixed(1)}%`;
    document.getElementById("cmErrors").textContent = `${fp + fn} errors / ${total} hours`;

    document.getElementById("cmTabMatrix").innerHTML = `
      <div class="cm-axis-corner">Actual ↓ / Pred →</div>
      <div class="cm-col-head">Predicted GOOD</div>
      <div class="cm-col-head">Predicted BAD</div>

      <div class="cm-row-head">Actual GOOD</div>
      <div class="cm-cell tp">
        <div class="cm-label">True Positive (TP)</div>
        <div class="cm-num">${tp}</div>
        <div class="cm-sub">${((tp / total) * 100).toFixed(1)}% of test hours</div>
      </div>
      <div class="cm-cell fn">
        <div class="cm-label">False Negative (FN)</div>
        <div class="cm-num">${fn}</div>
        <div class="cm-sub">${((fn / total) * 100).toFixed(1)}% · Missed GOOD</div>
      </div>

      <div class="cm-row-head">Actual BAD</div>
      <div class="cm-cell fp">
        <div class="cm-label">False Positive (FP)</div>
        <div class="cm-num">${fp}</div>
        <div class="cm-sub">${((fp / total) * 100).toFixed(1)}% · False Alarm</div>
      </div>
      <div class="cm-cell tn">
        <div class="cm-label">True Negative (TN)</div>
        <div class="cm-num">${tn}</div>
        <div class="cm-sub">${((tn / total) * 100).toFixed(1)}% of test hours</div>
      </div>
    `;
  };

  const drawTable = () => {
    const mf = modeFilter.value;
    const filtered = rows.filter((r) => mf === "ALL" || r.mode === mf);
    document.getElementById("cmAllTableBody").innerHTML = filtered
      .map((r) => {
        const m = r.m;
        const tp = m.TP_GOOD || 0, fp = m.FP_GOOD || 0, tn = m.TN_BAD || 0, fn = m.FN_GOOD || 0;
        const spec = (tn + fp) ? tn / (tn + fp) : 0;
        return `
          <tr>
            <td><span class="badge ${r.mode === "B" ? "badge-good" : "badge-neutral"}">Mode ${r.mode}</span></td>
            <td style="font-family:var(--mono);font-weight:600">${r.name}</td>
            <td class="num">${tp}</td>
            <td class="num">${fp}</td>
            <td class="num">${fn}</td>
            <td class="num">${tn}</td>
            <td class="num"><strong>${((m.Accuracy || 0) * 100).toFixed(1)}%</strong></td>
            <td class="num">${fmt(m.GOOD_Precision, 3)}</td>
            <td class="num">${fmt(m.GOOD_Recall, 3)}</td>
            <td class="num">${(spec * 100).toFixed(1)}%</td>
            <td class="num">${fmt(m.GOOD_F1, 3)}</td>
          </tr>`;
      })
      .join("");
  };

  sel.onchange = drawSelected;
  modeFilter.onchange = drawTable;
  drawSelected();
  drawTable();
}

// ---------------------------------------------------------------------------
// Dataset Parameters
// ---------------------------------------------------------------------------
function renderParametersTable() {
  const pm = STATE.parameters || {};
  const raw = pm.raw_parameters || [];
  const q = (document.getElementById("paramSearch").value || "").trim().toLowerCase();
  const grp = document.getElementById("paramGroupFilter").value;

  const filtered = raw.filter((p) => {
    if (grp !== "ALL" && p.group !== grp) return false;
    if (q && !p.tag.toLowerCase().includes(q) && !p.description.toLowerCase().includes(q)) return false;
    return true;
  });

  document.getElementById("rawParamsBody").innerHTML = filtered
    .map((p) => {
      const statusCls = p.status.includes("Dropped")
        ? "badge-bad"
        : p.status === "Target"
          ? "badge-good"
          : "badge-neutral";
      return `
        <tr>
          <td style="font-family:var(--mono);font-weight:600">${p.tag}</td>
          <td>${p.description}</td>
          <td>${p.group}</td>
          <td><span class="badge ${statusCls}">${p.status}</span></td>
          <td class="num">${p.count.toLocaleString()}</td>
          <td class="num">${p.nulls.toLocaleString()}</td>
          <td class="num">${p.min !== null ? fmt(p.min, 3) : "—"}</td>
          <td class="num">${p.median !== null ? fmt(p.median, 3) : "—"}</td>
          <td class="num">${p.mean !== null ? fmt(p.mean, 3) : "—"}</td>
          <td class="num">${p.max !== null ? fmt(p.max, 3) : "—"}</td>
        </tr>`;
    })
    .join("");

  document.getElementById("rawParamsFoot").textContent =
    `Showing ${filtered.length} of ${raw.length} PI tags from raw_data.csv (${(pm.total_1min_rows || 0).toLocaleString()} 1-minute rows).`;
}

function renderParameters() {
  const pm = STATE.parameters || {};
  const ds = pm.dataset || {};
  const cl = ds.cleaning || {};

  document.getElementById("pRawRows").textContent = (cl.raw_1min_rows ?? pm.total_1min_rows ?? 0).toLocaleString();
  document.getElementById("pNullDropped").textContent = `${cl.dropped_null_1min_rows ?? 0} null rows dropped`;
  document.getElementById("pRawHours").textContent = cl.raw_hours ?? "—";
  document.getElementById("pInterpDropped").textContent = cl.dropped_interpolated_hours ?? 0;
  document.getElementById("pShutdownDropped").textContent = cl.dropped_shutdown_hours ?? 0;
  document.getElementById("pCleanHours").textContent = cl.cleaned_hours ?? ds.hours ?? "—";
  document.getElementById("pClassDist").textContent = ds.good_hours != null
    ? `${ds.good_hours} GOOD · ${ds.high_hours ?? 0} HIGH · ${ds.low_hours ?? 0} LOW`
    : "—";

  const raw = pm.raw_parameters || [];
  const groups = Array.from(new Set(raw.map((p) => p.group)));
  const sel = document.getElementById("paramGroupFilter");
  sel.innerHTML = `<option value="ALL">All Groups (${raw.length})</option>` +
    groups.map((g) => `<option value="${g}">${g}</option>`).join("");

  renderParametersTable();

  const eng = pm.engineered_features || [];
  document.getElementById("engParamsBody").innerHTML = eng
    .map(
      (f) => `
      <tr>
        <td style="font-family:var(--mono);font-weight:600">${f.name}</td>
        <td>${f.group}</td>
        <td><span class="badge ${f.mode === "Mode A + B" ? "badge-good" : "badge-neutral"}">${f.mode}</span></td>
        <td style="font-family:var(--mono)">${f.formula}</td>
      </tr>`
    )
    .join("");
}

// ---------------------------------------------------------------------------
// Files & Modal Preview
// ---------------------------------------------------------------------------
function renderFiles() {
  const files = STATE.overview.files || [];
  document.getElementById("filesGrid").innerHTML = files
    .map(
      (f) => `
      <div class="file-card">
        <div class="file-top">
          <div class="file-name">${f.name}</div>
          <span class="badge badge-neutral">${f.category}</span>
        </div>
        <div class="file-desc">${f.description}</div>
        <div class="file-meta">${fmtBytes(f.size_bytes)} · Updated ${f.modified}</div>
        <div class="file-actions">
          ${f.previewable !== "binary" ? `<button class="btn btn-outline btn-sm" data-preview="${f.name}">Preview</button>` : ""}
          <a class="btn btn-primary btn-sm" href="/api/file/${encodeURIComponent(f.name)}?download=1">Download</a>
        </div>
      </div>`
    )
    .join("");

  document.querySelectorAll("[data-preview]").forEach((btn) => {
    btn.addEventListener("click", () => openPreview(btn.dataset.preview));
  });
}

async function openPreview(fname) {
  const modal = document.getElementById("previewModal");
  document.getElementById("modalTitle").textContent = fname;
  document.getElementById("modalMeta").textContent = "Loading...";
  document.getElementById("modalContent").textContent = "";
  document.getElementById("modalDownload").href = `/api/file/${encodeURIComponent(fname)}?download=1`;
  modal.classList.remove("hidden");

  const res = await fetch(`/api/file/${encodeURIComponent(fname)}`);
  const data = await res.json();
  if (data.error) {
    document.getElementById("modalMeta").textContent = data.error;
    return;
  }
  document.getElementById("modalMeta").textContent = `${fmtBytes(data.size_bytes)}${data.truncated ? ` · Previewing first ${data.max_lines} lines` : ""}`;
  document.getElementById("modalContent").textContent = data.content || data.message || "";
}

function closeModal() {
  document.getElementById("previewModal").classList.add("hidden");
}

// ---------------------------------------------------------------------------
// Live Predictor Form
// ---------------------------------------------------------------------------
function fieldHtml(name) {
  const med = STATE.medians[name];
  const val = typeof med === "number" ? Number(med.toFixed(4)) : "";
  return `
    <div class="field">
      <label for="in_${name}">${name}</label>
      <input type="number" step="any" id="in_${name}" name="${name}" value="${val}" placeholder="${val}" />
    </div>`;
}

function buildPredictorForm() {
  document.getElementById("lagInputs").innerHTML = LAG_FIELDS.map(fieldHtml).join("");
  document.getElementById("primaryInputs").innerHTML = PRIMARY_FIELDS.filter((f) => STATE.allFeatures.includes(f)).map(fieldHtml).join("");
  const used = new Set([...LAG_FIELDS, ...PRIMARY_FIELDS, ...ENGINEERED_AUTO]);
  const rest = STATE.allFeatures.filter((f) => !used.has(f));
  document.getElementById("secondaryInputs").innerHTML = rest.map(fieldHtml).join("");

  const presetRow = document.getElementById("presetRow");
  presetRow.innerHTML = STATE.samples
    .map((s) => `<button type="button" class="btn btn-outline btn-sm" data-preset="${s.id}">${s.label} (${s.actual_status})</button>`)
    .join("");
  presetRow.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sample = STATE.samples.find((x) => x.id === btn.dataset.preset);
      if (!sample) return;
      Object.entries(sample.values).forEach(([k, v]) => {
        const el = document.getElementById(`in_${k}`);
        if (el && v !== null && v !== undefined) el.value = Number(v.toFixed(4));
      });
      submitPrediction();
    });
  });
}

async function submitPrediction(ev, sourceLabel = "") {
  if (ev) ev.preventDefault();
  const btn = document.getElementById("predictBtn");
  const statusEl = document.getElementById("predictActionStatus");
  const resultCard = document.querySelector(".result-card");

  const inputs = {};
  document.querySelectorAll("#predictForm input[name]").forEach((el) => {
    if (el.value !== "") inputs[el.name] = Number(el.value);
  });

  if (btn) btn.disabled = true;
  if (statusEl && ev) {
    statusEl.className = "action-status";
    statusEl.textContent = "Predicting...";
  }

  try {
    const res = await fetch("/api/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ inputs }),
    });
    const data = await res.json();
    if (!res.ok || data.error) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }

    const primary = data.primary;
    document.getElementById("predValue").textContent = primary.value.toFixed(4);
    document.getElementById("predReason").textContent = primary.reason;
    const badgeEl = document.getElementById("predStatusBadge");
    badgeEl.textContent = primary.status;
    badgeEl.className = `badge ${primary.status === "GOOD" ? "badge-good" : "badge-bad"}`;

    // Position gauge marker over [1.2, 3.2]
    const pct = Math.max(0, Math.min(100, ((primary.value - 1.2) / 2.0) * 100));
    const marker = document.getElementById("gaugeMarker");
    marker.style.left = `${pct}%`;
    marker.classList.remove("hidden");

    const preds = data.predictions;
    document.getElementById("miniModels").innerHTML = [
      ["Blend 50/50", preds.blend_50_50],
      ["Persistence", preds.persistence_lag1],
      ["Ridge α=50", preds.ridge_alpha50],
    ]
      .map(
        ([label, m]) => `
        <div class="mini-model">
          <div class="mini-model-name">${label}</div>
          <div class="mini-model-val">${m.value.toFixed(3)}</div>
          ${badge(m.status)}
        </div>`
      )
      .join("");

    document.getElementById("engineeredBox").innerHTML = Object.entries(data.engineered)
      .map(
        ([k, v]) => `
        <div class="kv-item">
          <div class="kv-k">${k}</div>
          <div class="kv-v">${v}</div>
        </div>`
      )
      .join("");

    const adv = data.sa_advisory;
    const advEl = document.getElementById("saAdvisoryBox");
    if (adv && advEl) {
      const cls = adv.status === "ON_TARGET" ? "on" : adv.status === "WATCH" ? "low" : "high";
      const badgeCls = adv.status === "ON_TARGET" ? "badge-good" : adv.status === "WATCH" ? "badge-warn" : "badge-bad";
      advEl.className = `sa-advisory ${cls}`;
      advEl.innerHTML = `<div><strong>SA/Rock Ratio: ${adv.ratio}</strong><div style="font-size:11.5px;color:var(--muted)">${adv.note}</div></div><span class="badge ${badgeCls}">${adv.status}</span>`;
    }

    // Live Alert & Action Recommendations
    const g = data.guidance;
    if (g) {
      const lBanner = document.getElementById("liveAlertBanner");
      if (lBanner) {
        lBanner.className = `alert-banner alert-${g.severity}`;
        document.getElementById("liveAlertPill").textContent = g.health_state.replace("_", " ");
        document.getElementById("liveAlertTitle").textContent = g.headline;
        document.getElementById("liveAlertSub").textContent = `1h Δ from Lag1: ${g.delta_from_lag1 >= 0 ? "+" : ""}${g.delta_from_lag1.toFixed(3)} · ${g.out_of_band_count} key parameter(s) outside GOOD IQR.`;
        document.getElementById("liveTrendChip").textContent = `Trend: ${g.trend}`;
      }
      const oob = document.getElementById("liveOutOfBandBadge");
      if (oob) {
        oob.textContent = `${g.out_of_band_count} off-band`;
        oob.className = `badge ${g.out_of_band_count === 0 ? "badge-good" : g.severity === "critical" ? "badge-bad" : "badge-warn"}`;
      }
      const aList = document.getElementById("liveActionList");
      if (aList) {
        aList.innerHTML = (g.actions || []).map((t) => `<li>${t}</li>`).join("");
      }
      const wList = document.getElementById("liveWasteList");
      if (wList) {
        wList.innerHTML = (g.waste_reduction_tips || []).map((t) => `<li>${t}</li>`).join("");
      }
      const pcBody = document.getElementById("liveParamChecksBody");
      if (pcBody) {
        pcBody.innerHTML = (g.parameter_checks || [])
          .map(
            (c) => `
            <tr>
              <td><strong>${c.label}</strong> <span style="color:var(--muted);font-family:var(--mono);font-size:11.5px">(${c.tag})</span></td>
              <td>${c.priority}</td>
              <td class="num">${c.current}</td>
              <td class="num">${c.good_q25} – ${c.good_q75}</td>
              <td class="num">${c.good_median}</td>
              <td>${stateBadge(c.status)}</td>
              <td>${c.adjustment}</td>
            </tr>`
          )
          .join("");
      }
    }

    const contribs = data.top_contributions || [];
    const maxAbs = Math.max(...contribs.map((c) => Math.abs(c.contribution)), 0.001);
    document.getElementById("contribBox").innerHTML = contribs
      .map(
        (c) => `
        <div class="bar-row">
          <span class="bar-name" title="${c.feature}">${c.feature}</span>
          <div class="bar-track"><div class="bar-fill ${c.contribution >= 0 ? "pos" : "neg"}" style="width:${(Math.abs(c.contribution) / maxAbs) * 100}%"></div></div>
          <span class="bar-val">${c.contribution >= 0 ? "+" : ""}${c.contribution.toFixed(4)}</span>
        </div>`
      )
      .join("");

    if (resultCard && (ev || sourceLabel)) {
      resultCard.classList.remove("updated");
      void resultCard.offsetWidth;
      resultCard.classList.add("updated");
      if (window.innerWidth <= 1180) {
        resultCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }

    if (statusEl && (ev || sourceLabel)) {
      const now = new Date().toLocaleTimeString();
      const prefix = sourceLabel ? `${sourceLabel} · ` : "";
      statusEl.className = "action-status ok";
      statusEl.textContent = `${prefix}Predicted ${primary.value.toFixed(4)} (${primary.status}) at ${now}`;
    }
  } catch (err) {
    if (statusEl) {
      statusEl.className = "action-status err";
      statusEl.textContent = `Error: ${err.message}`;
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Control & Profit Guide Tab + Overview Alert Banner
// ---------------------------------------------------------------------------
function renderGuideTable() {
  const params = (STATE.guide && STATE.guide.parameters) || [];
  const q = (document.getElementById("guideSearch").value || "").trim().toLowerCase();
  const cat = document.getElementById("guideCatFilter").value;

  const filtered = params.filter((p) => {
    if (cat !== "ALL" && p.category !== cat) return false;
    if (q && !p.label.toLowerCase().includes(q) && !p.tag.toLowerCase().includes(q) && !p.action_when_high.toLowerCase().includes(q)) return false;
    return true;
  });

  document.getElementById("guideParamsBody").innerHTML = filtered
    .map((p) => {
      const shiftStr = p.shift_high_vs_good !== null
        ? `${p.shift_high_vs_good >= 0 ? "+" : ""}${p.shift_high_vs_good}`
        : "—";
      const prioCls = p.priority === "High" ? "badge-bad" : p.priority === "Medium" ? "badge-warn" : "badge-neutral";
      return `
        <tr>
          <td><strong>${p.label}</strong></td>
          <td style="font-family:var(--mono)">${p.tag}</td>
          <td>${p.category}</td>
          <td><span class="badge ${prioCls}">${p.priority}</span></td>
          <td class="num">${p.good_q25 !== null ? `${p.good_q25} – ${p.good_q75}` : "—"}</td>
          <td class="num"><strong>${p.good_median !== null ? p.good_median : "—"}</strong></td>
          <td class="num">${p.bad_high_median !== null ? p.bad_high_median : "—"}</td>
          <td class="num">${shiftStr}</td>
          <td style="white-space:normal;min-width:260px;max-width:380px">${p.action_when_high}</td>
        </tr>`;
    })
    .join("");
}

function renderGuideTab() {
  const g = STATE.guide;
  if (!g || !g.summary) {
    const gBanner = document.getElementById("guideAlertBanner");
    if (gBanner) {
      gBanner.className = "alert-banner alert-warn";
      document.getElementById("guideAlertPill").textContent = "RESTART";
      document.getElementById("guideAlertTitle").textContent = "Server restart needed to load /api/action-guide";
      document.getElementById("guideAlertSub").textContent = "Stop the running python3 app.py process, start it again (python3 app.py), and hard-refresh this page.";
    }
    const ovBanner = document.getElementById("overviewAlertBanner");
    if (ovBanner) {
      ovBanner.className = "alert-banner alert-warn";
      document.getElementById("ovAlertPill").textContent = "RESTART";
      document.getElementById("ovAlertTitle").textContent = "Restart python3 app.py to enable live alerts & Action Guide";
      document.getElementById("ovAlertSub").textContent = "The browser loaded updated UI files, but the running server does not yet serve /api/action-guide.";
    }
    return;
  }
  const s = g.summary || {};
  const ls = g.latest_status || {};

  // Update Overview banner
  const ovBanner = document.getElementById("overviewAlertBanner");
  if (ovBanner && ls.health_state) {
    ovBanner.className = `alert-banner alert-${ls.severity}`;
    document.getElementById("ovAlertPill").textContent = ls.health_state.replace("_", " ");
    document.getElementById("ovAlertTitle").textContent = ls.headline;
    document.getElementById("ovAlertSub").textContent = `Latest hour: ${ls.hour} · 1h Δ: ${ls.slope_1h >= 0 ? "+" : ""}${ls.slope_1h} · 3h Δ: ${ls.slope_3h >= 0 ? "+" : ""}${ls.slope_3h}`;
  }

  // Update Guide tab banner
  const gBanner = document.getElementById("guideAlertBanner");
  if (gBanner && ls.health_state) {
    gBanner.className = `alert-banner alert-${ls.severity}`;
    document.getElementById("guideAlertPill").textContent = ls.health_state.replace("_", " ");
    document.getElementById("guideAlertTitle").textContent = ls.headline;
    document.getElementById("guideAlertSub").textContent = `Latest hour: ${ls.hour} · Predicted next: ${fmt(ls.pred_best, 3)} · 3h Δ: ${ls.slope_3h >= 0 ? "+" : ""}${ls.slope_3h}`;
    document.getElementById("guideSlopeChip").textContent = `1h Δ: ${ls.slope_1h >= 0 ? "+" : ""}${ls.slope_1h}`;
  }

  // KPIs
  document.getElementById("gGoodPct").textContent = `${s.good_pct ?? 0}%`;
  document.getElementById("gGoodSub").textContent = `${s.good_hours ?? 0} / ${s.total_hours ?? 0} hours in [1.7–2.5]`;
  document.getElementById("gBadPct").textContent = `${s.bad_pct ?? 0}%`;
  document.getElementById("gBadSub").textContent = `${s.bad_high_hours ?? 0} high · ${s.bad_low_hours ?? 0} low`;
  document.getElementById("gGoodTph").textContent = `${s.good_median_prodn_tph ?? "—"}`;
  document.getElementById("gBadTph").textContent = `${s.bad_high_median_prodn_tph ?? "—"}`;
  document.getElementById("gTphGap").textContent = `${s.observed_prodn_gap_tph >= 0 ? "+" : ""}${s.observed_prodn_gap_tph ?? 0}`;

  // Playbooks
  const pb = g.playbooks || {};
  document.getElementById("pbHighList").innerHTML = (pb.when_going_bad_high || []).map((t) => `<li>${t}</li>`).join("");
  document.getElementById("pbLowList").innerHTML = (pb.when_going_bad_low || []).map((t) => `<li>${t}</li>`).join("");
  document.getElementById("pbWasteList").innerHTML = (pb.reduce_wastage || []).map((t) => `<li>${t}</li>`).join("");
  document.getElementById("pbProfitList").innerHTML = (pb.maximize_profit || []).map((t) => `<li>${t}</li>`).join("");

  // Category dropdown
  const params = g.parameters || [];
  const cats = Array.from(new Set(params.map((p) => p.category)));
  document.getElementById("guideCatFilter").innerHTML =
    `<option value="ALL">All Categories (${params.length})</option>` +
    cats.map((c) => `<option value="${c}">${c}</option>`).join("");
  renderGuideTable();

  const note = document.getElementById("guideDataNote");
  if (note) note.innerHTML = `<strong>How these bands were computed:</strong> ${g.data_note || ""}`;

  // Recent alert hours
  const alerts = g.recent_alerts || [];
  document.getElementById("guideAlertsBody").innerHTML = alerts.length
    ? alerts
      .map(
        (a) => `
          <tr>
            <td style="font-family:var(--mono)">${a.hour}</td>
            <td class="num">${fmt(a.actual_free_acid, 4)}</td>
            <td class="num">${fmt(a.pred_best, 4)}</td>
            <td>${stateBadge(a.state)}</td>
            <td style="white-space:normal">${a.action}</td>
          </tr>`
      )
      .join("")
    : `<tr><td colspan="5" style="text-align:center;color:var(--muted)">No recent warning or BAD hours found in the last 48 test hours.</td></tr>`;
}

// ---------------------------------------------------------------------------
// Retrain
// ---------------------------------------------------------------------------
async function retrain() {
  const btn = document.getElementById("retrainBtn");
  const status = document.getElementById("retrainStatus");
  btn.disabled = true;
  status.textContent = "Running train_and_predict.py...";
  try {
    const res = await fetch("/api/retrain", { method: "POST" });
    const data = await res.json();
    if (res.ok && data.returncode === 0) {
      status.textContent = "Updated metrics & artifacts.";
      await loadAll();
    } else {
      status.textContent = `Error: ${data.stderr || data.error || "failed"}`;
    }
  } catch (e) {
    status.textContent = `Failed: ${e.message}`;
  } finally {
    btn.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", () => {
  setupThemeToggle();
  setupTabs();
  document.getElementById("predSearch").addEventListener("input", renderHourlyTable);
  document.getElementById("predFilter").addEventListener("change", renderHourlyTable);
  document.getElementById("paramSearch").addEventListener("input", renderParametersTable);
  document.getElementById("paramGroupFilter").addEventListener("change", renderParametersTable);
  document.getElementById("guideSearch").addEventListener("input", renderGuideTable);
  document.getElementById("guideCatFilter").addEventListener("change", renderGuideTable);
  document.getElementById("ovOpenGuideBtn").addEventListener("click", () => switchTab("guide"));
  document.getElementById("guideGoPredictBtn").addEventListener("click", () => switchTab("predict"));
  document.getElementById("predictForm").addEventListener("submit", submitPrediction);
  document.getElementById("resetMediansBtn").addEventListener("click", () => {
    let filled = 0;
    STATE.allFeatures.forEach((f) => {
      const el = document.getElementById(`in_${f}`);
      if (el && typeof STATE.medians[f] === "number") {
        el.value = Number(STATE.medians[f].toFixed(4));
        filled += 1;
      }
    });
    submitPrediction(null, `Filled ${filled} medians`);
  });
  document.getElementById("retrainBtn").addEventListener("click", retrain);
  document.getElementById("modalClose").addEventListener("click", closeModal);
  document.getElementById("modalBackdrop").addEventListener("click", closeModal);
  loadAll().then(() => submitPrediction());
});
