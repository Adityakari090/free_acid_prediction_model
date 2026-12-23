const STATE = {
  overview: null,
  predictions: [],
  samples: [],
  parameters: null,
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

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------
function setupTabs() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${tab}`).classList.add("active");
      const [title, sub] = TAB_TITLES[tab] || ["Dashboard", ""];
      document.getElementById("pageTitle").textContent = title;
      document.getElementById("pageSubtitle").textContent = sub;
    });
  });
}

// ---------------------------------------------------------------------------
// Load Initial Data
// ---------------------------------------------------------------------------
async function loadAll() {
  const [ovRes, prRes, smRes, pmRes] = await Promise.all([
    fetch("/api/overview"),
    fetch("/api/predictions"),
    fetch("/api/sample-hours"),
    fetch("/api/dataset-parameters"),
  ]);
  STATE.overview = await ovRes.json();
  const prData = await prRes.json();
  STATE.predictions = prData.predictions || [];
  const smData = await smRes.json();
  STATE.samples = smData.samples || [];
  STATE.parameters = await pmRes.json();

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

  svg.innerHTML = `
    <rect x="${pad.left}" y="${goodTop}" width="${plotW}" height="${Math.max(goodBot - goodTop, 0)}" fill="rgba(34,197,94,0.14)" />
    <line x1="${pad.left}" y1="${yPos(2.5)}" x2="${W - pad.right}" y2="${yPos(2.5)}" stroke="rgba(74,222,128,0.68)" stroke-width="1.2" stroke-dasharray="5 4" />
    <line x1="${pad.left}" y1="${yPos(1.7)}" x2="${W - pad.right}" y2="${yPos(1.7)}" stroke="rgba(74,222,128,0.68)" stroke-width="1.2" stroke-dasharray="5 4" />
    ${ticks
      .map(
        (t) => `
      <line x1="${pad.left}" y1="${yPos(t)}" x2="${W - pad.right}" y2="${yPos(t)}" stroke="rgba(255,255,255,0.14)" />
      <text x="${pad.left - 8}" y="${yPos(t) + 4}" text-anchor="end" fill="#e5e5e5" font-size="11.5" font-family="ui-monospace,monospace">${t.toFixed(1)}</text>`
      )
      .join("")}
    ${xTicks
      .map(
        (i) => `
      <text x="${xPos(i)}" y="${H - 12}" text-anchor="middle" fill="#e5e5e5" font-size="11" font-family="ui-monospace,monospace">${data[i].hour.slice(5, 16)}</text>`
      )
      .join("")}
    <path d="${pathFor("pred_ridge250")}" fill="none" stroke="#facc15" stroke-width="1.6" opacity="0.82" />
    <path d="${pathFor("pred_persistence")}" fill="none" stroke="#d4d4d4" stroke-width="1.6" stroke-dasharray="4 3" opacity="0.88" />
    <path d="${pathFor("pred_best")}" fill="none" stroke="#4ade80" stroke-width="2.3" />
    <path d="${pathFor("actual_free_acid")}" fill="none" stroke="#60a5fa" stroke-width="2.6" />
    <line id="hoverLine" x1="0" y1="${pad.top}" x2="0" y2="${H - pad.bottom}" stroke="rgba(255,255,255,0.45)" stroke-dasharray="3 3" visibility="hidden" />
    <circle id="hoverDot" cx="0" cy="0" r="5" fill="#60a5fa" stroke="#0f0f0f" stroke-width="2" visibility="hidden" />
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
      <div style="color:#f2f2f2;font-weight:600;margin-bottom:4px">${d.hour}</div>
      <div style="color:#60a5fa">Actual: ${d.actual_free_acid.toFixed(4)} (${d.actual_status})</div>
      <div style="color:#4ade80">Best:   ${d.pred_best.toFixed(4)} (${d.pred_status_best})</div>
      <div style="color:#b0b0b0">Lag1:   ${d.pred_persistence.toFixed(4)}</div>
      <div style="color:#facc15">Ridge:  ${d.pred_ridge250.toFixed(4)}</div>
      <div style="color:#9a9a9a">AbsErr: ${d.abs_err_best.toFixed(4)}</div>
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

  const select = document.getElementById("cmModelSelect");
  const modelMap = {};
  Object.entries(modeB).forEach(([k, v]) => { modelMap[`Mode B · ${k}`] = v; });
  Object.entries(modeA).forEach(([k, v]) => { modelMap[`Mode A · ${k}`] = v; });
  const keys = Object.keys(modelMap);
  select.innerHTML = keys.map((k) => `<option value="${k}">${k}</option>`).join("");
  select.value = keys.find((k) => k.includes("Blend_Pers_ResRF")) || keys[0];

  const drawCm = () => {
    const m = modelMap[select.value];
    if (!m) return;
    document.getElementById("cmGrid").innerHTML = `
      <div class="cm-cell tp"><div class="cm-label">TP (Pred GOOD, Actual GOOD)</div><div class="cm-num">${m.TP_GOOD}</div></div>
      <div class="cm-cell fp"><div class="cm-label">FP (Pred GOOD, Actual BAD)</div><div class="cm-num">${m.FP_GOOD}</div></div>
      <div class="cm-cell fn"><div class="cm-label">FN (Pred BAD, Actual GOOD)</div><div class="cm-num">${m.FN_GOOD}</div></div>
      <div class="cm-cell tn"><div class="cm-label">TN (Pred BAD, Actual BAD)</div><div class="cm-num">${m.TN_BAD}</div></div>
    `;
  };
  select.onchange = drawCm;
  drawCm();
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
      const cls = adv.status === "ON_TARGET" ? "on" : adv.status === "EXCESS_SA" ? "high" : "low";
      advEl.className = `sa-advisory ${cls}`;
      advEl.innerHTML = `<div><strong>SA/Rock Ratio: ${adv.ratio}</strong><div style="font-size:11.5px;color:var(--muted)">${adv.note}</div></div><span class="badge ${adv.status === "ON_TARGET" ? "badge-good" : "badge-bad"}">${adv.status}</span>`;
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
  setupTabs();
  document.getElementById("predSearch").addEventListener("input", renderHourlyTable);
  document.getElementById("predFilter").addEventListener("change", renderHourlyTable);
  document.getElementById("paramSearch").addEventListener("input", renderParametersTable);
  document.getElementById("paramGroupFilter").addEventListener("change", renderParametersTable);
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
