# PAP-02 Hourly Free Acid Prediction

Zero-dependency pure-Python machine learning pipeline and web dashboard for hourly **Free Acid (`FREE-ACID.PV`)** prediction and `GOOD` / `BAD` classification for **Coromandel International Ltd. — Vizag PAP-02 Reactor-1**.

- **`GOOD`:** `1.7 ≤ Free Acid ≤ 2.5`
- **`BAD`:** `Free Acid < 1.7` or `Free Acid > 2.5`
- **Target SA/Rock ratio:** `0.45 – 0.47` (midpoint `0.46`, `45–47 T/hr SA` per `100 T/hr Rock`)

---

## Dataset (`PAP2_FREE ACID_DATA(in).csv`)

| Stage | Count | Details |
| :--- | ---: | :--- |
| Raw rows | `186,318` | 12 process sensors + `Free acid` target (60 rows/hr) |
| Dropped null rows | `5,860` | Missing target/rock/SA readings |
| Dropped temp outliers | `170` | Non-physical reactor temps (`< 40°C` or `> 120°C`) |
| Kept rows | `180,288` | Aggregated into `3,029` raw hours |
| Dropped hours | `309` | `9` missing/short lab, `24` interpolated outage, `276` shutdown/low-load |
| **Cleaned steady-state hours** | **`2,720`** | **`1,798` GOOD (`66.1%`)**, **`894` LOW (`32.8%`)**, **`28` HIGH (`1.0%`)** |

*Note: Because this CSV has no timestamp column, rows are grouped sequentially (`60 rows/hr`) starting from `2025-01-01 00:00:00`.*

---

## Model Results

Evaluated with **chronological expanding-window CV** (`start_train=120`, `step=180`, **`2,600` out-of-fold test hours** — no future leakage).

### Mode A — Soft-Sensor (Process Sensors Only)

| Model | MAE | RMSE | R² | Accuracy | GOOD F1 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `Persistence_Lag1` | 0.1358 | 0.1991 | 0.3017 | 0.763 | 0.820 |
| `ExtraTrees` | 0.1797 | 0.2362 | 0.0173 | 0.651 | 0.786 |
| `ElasticNet` | 0.1794 | 0.2362 | 0.0172 | 0.658 | 0.794 |
| `RandomForest` | 0.1794 | 0.2362 | 0.0167 | 0.657 | 0.789 |
| `Ridge_alpha250` | 0.1805 | 0.2363 | 0.0165 | 0.648 | 0.780 |

### Mode B — 1-Hour Forecasting (Process Sensors + Lagged Free Acid)

| Model | MAE | RMSE | R² | Accuracy | GOOD F1 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **`Residual_Ridge_a250`** *(best RMSE / R²)* | 0.1247 | **0.1777** | **0.4434** | 0.766 | 0.837 |
| **`Stacking_Ensemble`** *(best MAE / F1)* | **0.1241** | 0.1786 | 0.4379 | 0.774 | **0.842** |
| **`Residual_ExtraTrees`** *(best Accuracy)* | 0.1258 | 0.1817 | 0.4184 | **0.775** | 0.840 |
| `Residual_GBR` | 0.1253 | 0.1801 | 0.4286 | 0.772 | 0.840 |
| `Residual_RF` | 0.1256 | 0.1802 | 0.4280 | 0.772 | 0.840 |
| `Ridge_alpha100` | 0.1291 | 0.1785 | 0.4387 | 0.753 | 0.833 |
| `Persistence_Lag1` | 0.1358 | 0.1991 | 0.3017 | 0.763 | 0.820 |

**Top Soft-Sensor Features (RF):** `SLURRY-SPG.PV` (`0.221`), `FILT-SPG.PV` (`0.217`), `sa_to_rock_dev_lag2` (`0.069`), `GD2801A-AI.PV` (`0.055`), `agitator_abcd_mean` (`0.049`).

---

## Quick Start

Requires **Python 3** only (no `pip install` needed).

```bash
# 1. Train all models and regenerate metrics/artifacts
python3 train_and_predict.py

# 2. Start the web dashboard (default port 8080)
PORT=8081 python3 app.py
```

Open **http://127.0.0.1:8081** in your browser.

---

## Repository Structure

| File | Purpose |
| :--- | :--- |
| `train_and_predict.py` | Data cleaning, feature engineering, CV evaluation, and model export |
| `app.py` | Pure-Python HTTP server & REST API |
| `static/` | Dashboard UI (`index.html`, `app.js`, `styles.css`) |
| `PAP2_FREE ACID_DATA(in).csv` | Active dataset on this branch (`pap2-free-acid-dataset`) |
| `cleaned_data.csv` | Cleaned hourly dataset (`2,720` rows) |
| `hourly_predictions.csv` | Out-of-fold predictions (`2,600` test hours) |
| `metrics_summary.json` | Full metrics for all Mode A & Mode B models |
| `model_artifact.json` | Saved scaler parameters, Ridge weights, and feature importances |
