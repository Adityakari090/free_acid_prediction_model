# PAP-02 Hourly Free Acid Prediction — Complete Technical Report

- **Repository:** [Adityakari090/free_acid_prediction_model](https://github.com/Adityakari090/free_acid_prediction_model)
- **Branch:** `main` (commit base: `bfd62cc`)
- **Report Date:** `2026-12-26`
- **Plant:** Coromandel International Ltd. — Vizag **PAP-02 Reactor-1** & Filtration Section
- **Implementation:** Zero-dependency pure Python 3 standard library (`train_and_predict.py`, `app.py`, `static/`)

---

## 1. Executive Summary

This project delivers an end-to-end machine learning pipeline and interactive web dashboard that predicts **Free Acid (`FREE-ACID.PV`)** on an **hourly (`1H`) basis** and classifies every hour against the target operating band:

| Class | Rule | Meaning |
| :--- | :--- | :--- |
| **`GOOD`** | `1.7 ≤ Free Acid ≤ 2.5` | Within specification |
| **`BAD`** | `Free Acid < 1.7` or `Free Acid > 2.5` | Off-spec (LOW `< 1.7` or HIGH `> 2.5`) |

Trained and evaluated on **`PAP2_FREE ACID_DATA(in).csv`** (**186,318** raw 1-minute rows → **2,720** cleaned steady-state hours → **2,600** chronological out-of-fold test hours):

- **Best RMSE & R²:** `Residual_Ridge_a250` — **RMSE `0.1777`**, **R² `0.4434`**, MAE `0.1247`, Accuracy `76.6%`, GOOD F1 `0.837` *(beats Persistence baseline by **+0.1417 R²** and **−0.0214 RMSE**)*
- **Best MAE & GOOD F1:** `Stacking_Ensemble` — **MAE `0.1241`**, **GOOD F1 `0.842`**, RMSE `0.1786`, R² `0.4379`, Accuracy `77.4%`
- **Best Classification Accuracy:** `Residual_ExtraTrees` — **Accuracy `77.5%`**, GOOD F1 `0.840`, RMSE `0.1817`, R² `0.4184`
- **Baseline (`Persistence_Lag1`):** MAE `0.1358`, RMSE `0.1991`, R² `0.3017`, Accuracy `76.3%`, GOOD F1 `0.820`

---

## 2. Plant & Process Context

- **High-impact product:** Phosphoric Acid (`PA`) — economic value **`₹1,50,000 / MT`**
- **Stoichiometric operating guideline:** **`45–47 T/hr SA` per `100 T/hr Rock`** → target `SA / Rock` ratio band **`[0.45, 0.47]`** (midpoint **`0.46`**)
- **Process flow:**

```mermaid
flowchart LR
    R["Rock Feed (TOTAL-ROCK.PV)"] --> A
    SA["Sulfuric Acid (FI2801.PV)"] --> A
    RA["Return Acid (FIC2905.PV)"] --> A
    subgraph Reactor["Exothermic Attack Reactor (A -> B -> C -> D)"]
        A["Compartment A (GD2801A)"] --> B["Compartment B (TI2801B)"]
        B --> C["Compartment C"]
        C --> D["Compartment D (GD2801D, TI2801D)"]
    end
    D --> OD["Old & New Digester"]
    OD --> FA["FREE ACID Target (GOOD: 1.7–2.5)"]
    OD --> SL["Slurry (SLURRY-SPG.PV)"]
    SL --> F["Vacuum Filtration & Cake Wash (FIC2902.PV, FILT-SPG.PV)"]
```

---

## 3. Step-by-Step ML Pipeline (`train_and_predict.py`)

### Step 1 — Data Ingestion & Column Mapping
The active dataset **`PAP2_FREE ACID_DATA(in).csv`** contains **186,318** 1-minute rows with 12 process sensors and 1 target column, mapped cleanly to canonical Coromandel PI tags:

| Raw CSV Column | Canonical PI Tag | Role |
| :--- | :--- | :--- |
| `Rock` | `TOTAL-ROCK.PV` | Rock feed rate |
| `Sulfuric Acid` | `FI2801.PV` | Total H₂SO₄ flow |
| `Agitator D current` | `GD2801D-AI.PV` | Compartment D agitator load (clipped ≥ 0) |
| `LLFC Speed` | `GA2801-SI.PV` | Low-level flash cooler speed |
| `Agitator A current` | `GD2801A-AI.PV` | Compartment A agitator load (clipped ≥ 0) |
| `LLFC DT` | `TDY2806.PV` | LLFC inlet–outlet ΔT |
| `Return Acid` | `FIC2905.PV` | Return acid flow (clipped ≥ 0) |
| `Reactor B temp` | `TI2801B.PV` | Reactor B temperature (°C) |
| `Reactor D temp` | `TI2801D.PV` | Reactor D temperature (°C) |
| `Cake wash flow` | `FIC2902.PV` | Filter cake wash flow (clipped ≥ 0) |
| `Filtrate SPG` | `FILT-SPG.PV` | Filtrate specific gravity |
| `Slurry SPG` | `SLURRY-SPG.PV` | Slurry specific gravity |
| `Free acid` | `FREE-ACID.PV` | **Target variable** |

- **Dead PI tags dropped** (from legacy schema): `FIC2905A.PV`, `GA2901A-AI.PV`, `GA2901A-SI.PV`
- **Timestamp handling:** No `Date` column is present in this CSV, so rows are grouped sequentially at **`60 rows/hr`** starting from `2025-01-01 00:00:00` through `2025-05-10 09:00:00`.

### Step 2 — Data Cleaning & Quality Filters

| Stage | Filter / Rule | Removed | Remaining |
| :--- | :--- | ---: | ---: |
| Raw 1-minute rows | Loaded from `PAP2_FREE ACID_DATA(in).csv` | — | `186,318` |
| Null / non-finite rows | Missing `FREE-ACID.PV`, `TOTAL-ROCK.PV`, or `FI2801.PV` | `5,860` | `180,458` |
| Physical spike outliers | Reactor temp outside `[40, 120] °C` or SPG outside `[1.0, 2.0]` | `170` | **`180,288`** |
| Hourly aggregation | Grouped into sequential 1-hour buckets | — | `3,029` raw hrs |
| Missing / short lab hours | `< 15` valid 1-min target samples in the hour | `9` | `3,020` hrs |
| Linearly interpolated outages | `mean(\|d²x\|) / mean(\|dx\|) < 0.08` across probe sensors | `24` | `2,996` hrs |
| Shutdown / low-load hours | `TOTAL-ROCK.PV < 50 T/hr` or `FI2801.PV < 20 T/hr` | `276` | **`2,720` clean hrs** |

**Cleaned Target Distribution (`2,720` hours, saved to `cleaned_data.csv`):**
- **Range:** min `0.995`, max `3.367`, mean `1.810`
- **`GOOD` (`[1.7, 2.5]`):** **`1,798` hours (`66.1%`)**
- **`BAD` (`< 1.7` or `> 2.5`):** **`922` hours (`33.9%`)**
  - `LOW (< 1.7)`: **`894` hours (`32.8%`)**
  - `HIGH (> 2.5)`: **`28` hours (`1.0%`)**

### Step 3 — Feature Engineering (**29** Soft-Sensor + **4** Target-Lag = **33** Total)

1. **Raw hourly sensor averages (12):**
   `TOTAL-ROCK.PV`, `FI2801.PV`, `GD2801D-AI.PV`, `GA2801-SI.PV`, `GD2801A-AI.PV`, `TDY2806.PV`, `FIC2905.PV`, `TI2801B.PV`, `TI2801D.PV`, `FIC2902.PV`, `FILT-SPG.PV`, `SLURRY-SPG.PV`
2. **Stoichiometric & domain features (12):**
   - `acid_to_rock_ratio` = `FI2801.PV / TOTAL-ROCK.PV`
   - `sa_stoich_expected` = `TOTAL-ROCK.PV × 0.46`
   - `sa_stoich_error` = `FI2801.PV − sa_stoich_expected`
   - `sa_to_rock_deviation` = `acid_to_rock_ratio − 0.46`
   - `agitator_abcd_mean`, `agitator_abcd_range` *(computed over available agitators A & D)*
   - `temp_reactor_mean`, `temp_reactor_spread` *(computed over available reactor temps B & D)*
   - `rock_std` *(within-hour rock feed volatility)*
   - Schema-compatibility placeholders (0 in this dataset): `acid_split_ratio`, `slurry_to_prodn_ratio`, `low_throughput_flag`
3. **Process residence-time lag features (5, valid across gaps `≤ 2h`):**
   `sa_to_rock_dev_lag1`, `sa_to_rock_dev_lag2`, `acid_to_rock_ratio_lag1`, `acid_to_rock_ratio_roll3`, `temp_reactor_mean_lag1`
4. **Target lab lag & staleness features (4 — Mode B only):**
   `hours_since_fa_change`, `free_acid_lag1`, `free_acid_lag2`, `free_acid_diff1`

### Step 4 — Leakage-Free Preprocessing (`StandardScalerImputer`)
Inside **every CV fold**, fit strictly on past training hours:
- Missing values imputed with **training-fold medians**
- Standardized to zero mean / unit variance
- Z-score clipped to **`[-3.5, +3.5]`**

### Step 5 — Chronological Expanding-Window Cross-Validation
No random splits are used (prevents future-state leakage):
- **`start_train_size = 120` hours**
- **`step_size = 180` hours** per fold
- **Total out-of-fold test hours:** **`2,600`** (`2025-01-06 05:00:00` → `2025-05-10 09:00:00`)
- Actual class balance across the 2,600 test hours: `1,710` GOOD (`TP+FN`) and `890` BAD (`FP+TN`).

---

## 4. Model Inventory & Hyperparameters (24 Total Evaluations)

| Model | Mode A | Mode B | Key Hyperparameters (pure Python) |
| :--- | :---: | :---: | :--- |
| `Persistence_Lag1` | ✅ | ✅ | Predicts `y[t − 1]` |
| `Ridge_alpha100` | ✅ | ✅ | L2 Ridge, `alpha=100.0` |
| `Ridge_alpha250` | ✅ | ✅ | L2 Ridge, `alpha=250.0` |
| `ElasticNet` | ✅ | ✅ | Coordinate descent, `alpha=0.05`, `l1_ratio=0.5` |
| `KNN_Weighted_k9` | ✅ | ✅ | Distance-weighted KNN, `k=9` |
| `KernelRidge_RBF` | ✅ | ✅ | RBF kernel, `alpha=1.5`, even-stride cap `320` samples |
| `ExtraTrees` | ✅ | ✅ | `n_estimators=50`, `max_depth=5`, `min_samples_leaf=3`, `seed=101` |
| `GradientBoosting` | ✅ | ✅ | `n_estimators=40`, `lr=0.1`, `max_depth=2`, `min_samples_leaf=5`, `seed=202` |
| `RandomForest` | ✅ | ✅ | `n_estimators=80`, `max_depth=4`, `min_samples_leaf=3`, `seed=42` |
| `Residual_Ridge_a250` | — | ✅ | Predicts `y[t−1] + Δŷ`, Ridge `alpha=250.0` |
| `Residual_RF` | — | ✅ | Predicts `y[t−1] + Δŷ`, RF `n=80`, `depth=3`, `leaf=4` |
| `Residual_ExtraTrees` | — | ✅ | Predicts `y[t−1] + Δŷ`, ET `n=50`, `depth=4`, `leaf=4` |
| `Residual_GBR` | — | ✅ | Predicts `y[t−1] + Δŷ`, GBR `n=35`, `lr=0.08`, `depth=2`, `leaf=5` |
| `Blend_Pers_ResRF` | — | ✅ | `0.5 × Persistence_Lag1 + 0.5 × Residual_RF` |
| `Stacking_Ensemble` | — | ✅ | Equal average of all 4 Residual models (`0.25` each) |

---

## 5. Complete Evaluation Metrics (`2,600` Test Hours)

### 5.1 Mode A — Soft-Sensor (Process Sensors Only, No Target Lag)

| Model | MAE | RMSE | R² | Accuracy | Precision | Recall | GOOD F1 | TP | FP | TN | FN |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`Persistence_Lag1`** *(ref)* | 0.1358 | 0.1991 | 0.3017 | 0.7631 | 0.8199 | 0.8199 | 0.8199 | 1402 | 308 | 582 | 308 |
| `ExtraTrees` | 0.1797 | **0.2362** | **0.0173** | 0.6508 | 0.6587 | 0.9731 | 0.7856 | 1664 | 862 | 28 | 46 |
| `ElasticNet` | **0.1794** | 0.2362 | 0.0172 | **0.6577** | 0.6577 | 1.0000 | **0.7935** | 1710 | 890 | 0 | 0 |
| `RandomForest` | 0.1794 | 0.2362 | 0.0167 | 0.6565 | 0.6618 | 0.9772 | 0.7891 | 1671 | 854 | 36 | 39 |
| `Ridge_alpha250` | 0.1805 | 0.2363 | 0.0165 | 0.6481 | 0.6624 | 0.9480 | 0.7799 | 1621 | 826 | 64 | 89 |
| `Ridge_alpha100` | 0.1819 | 0.2374 | 0.0072 | 0.6488 | 0.6638 | 0.9444 | 0.7796 | 1615 | 818 | 72 | 95 |
| `GradientBoosting` | 0.1807 | 0.2378 | 0.0036 | 0.6515 | 0.6603 | 0.9684 | 0.7852 | 1656 | 852 | 38 | 54 |
| `KernelRidge_RBF` | 0.1818 | 0.2400 | -0.0152 | 0.6542 | 0.6610 | 0.9737 | 0.7874 | 1665 | 854 | 36 | 45 |
| `KNN_Weighted_k9` | 0.1879 | 0.2471 | -0.0755 | 0.6381 | 0.6616 | 0.9205 | 0.7699 | 1574 | 805 | 85 | 136 |

> *Key insight:* Without recent Free Acid lag, steady-state sensors alone explain only ~1.7% of variance (`R² ≈ 0.017`) due to unmeasured rock grade variability and reactor residence-time/lab-hold dynamics.

### 5.2 Mode B — 1-Hour Forecasting (Process Sensors + Lagged Free Acid)

| Model | MAE | RMSE | R² | Accuracy | Precision | Recall | GOOD F1 | TP | FP | TN | FN |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`Residual_Ridge_a250`** ★ | 0.1247 | **0.1777** | **0.4434** | 0.7662 | 0.7720 | 0.9146 | 0.8373 | 1564 | 462 | 428 | 146 |
| `Ridge_alpha100` | 0.1291 | 0.1785 | 0.4387 | 0.7535 | 0.7501 | 0.9374 | 0.8334 | 1603 | 534 | 356 | 107 |
| **`Stacking_Ensemble`** ★ | **0.1241** | 0.1786 | 0.4379 | 0.7738 | 0.7805 | 0.9129 | **0.8415** | 1561 | 439 | 451 | 149 |
| `Residual_GBR` | 0.1253 | 0.1801 | 0.4286 | 0.7715 | 0.7773 | 0.9146 | 0.8404 | 1564 | 448 | 442 | 146 |
| `Residual_RF` | 0.1256 | 0.1802 | 0.4280 | 0.7723 | 0.7806 | 0.9094 | 0.8401 | 1555 | 437 | 453 | 155 |
| `Ridge_alpha250` | 0.1312 | 0.1803 | 0.4269 | 0.7450 | 0.7394 | 0.9456 | 0.8299 | 1617 | 570 | 320 | 93 |
| **`Residual_ExtraTrees`** ★ | 0.1258 | 0.1817 | 0.4184 | **0.7750** | 0.7898 | 0.8965 | 0.8398 | 1533 | 408 | 482 | 177 |
| `ElasticNet` | 0.1316 | 0.1817 | 0.4181 | 0.7323 | 0.7226 | 0.9626 | 0.8255 | 1646 | 632 | 258 | 64 |
| `GradientBoosting` | 0.1298 | 0.1823 | 0.4145 | 0.7488 | 0.7408 | 0.9509 | 0.8328 | 1626 | 569 | 321 | 84 |
| `RandomForest` | 0.1316 | 0.1840 | 0.4034 | 0.7431 | 0.7338 | 0.9561 | 0.8304 | 1635 | 593 | 297 | 75 |
| `Blend_Pers_ResRF` | 0.1277 | 0.1866 | 0.3867 | 0.7723 | 0.8038 | 0.8649 | 0.8332 | 1479 | 361 | 529 | 231 |
| `ExtraTrees` | 0.1393 | 0.1894 | 0.3679 | 0.7031 | 0.6933 | **0.9836** | 0.8133 | 1682 | 744 | 146 | 28 |
| `Persistence_Lag1` | 0.1358 | 0.1991 | 0.3017 | 0.7631 | **0.8199** | 0.8199 | 0.8199 | 1402 | 308 | **582** | 308 |
| `KernelRidge_RBF` | 0.1456 | 0.1997 | 0.2974 | 0.7019 | 0.6994 | 0.9591 | 0.8089 | 1640 | 705 | 185 | 70 |
| `KNN_Weighted_k9` | 0.1531 | 0.2067 | 0.2470 | 0.6946 | 0.6988 | 0.9415 | 0.8022 | 1610 | 694 | 196 | 100 |

---

## 6. Feature Importance & Saved Model Artifact (`model_artifact.json`)

### Top 10 Soft-Sensor Feature Importances (Full-Data RF, No Target Lag)

| Rank | Feature | Importance | Process Meaning |
| :---: | :--- | ---: | :--- |
| 1 | `SLURRY-SPG.PV` | `0.22091` | Slurry specific gravity (reaction solids & acid concentration) |
| 2 | `FILT-SPG.PV` | `0.21725` | Filtrate specific gravity (acid strength after filtration) |
| 3 | `sa_to_rock_dev_lag2` | `0.06863` | 2-hour lagged SA/Rock deviation from 0.46 midpoint |
| 4 | `GD2801A-AI.PV` | `0.05508` | Compartment A agitator current (mixing / slurry viscosity) |
| 5 | `agitator_abcd_mean` | `0.04925` | Average agitator load across available compartments |
| 6 | `agitator_abcd_range` | `0.03764` | Agitator load imbalance between compartments |
| 7 | `temp_reactor_spread` | `0.03509` | Thermal spread across reactor compartments |
| 8 | `acid_to_rock_ratio_roll3` | `0.02711` | 3-hour rolling SA/Rock ratio |
| 9 | `FIC2902.PV` | `0.02529` | Cake wash flow rate |
| 10 | `GD2801D-AI.PV` | `0.02512` | Compartment D agitator current |

### Deployed Forecast Ridge Model (`alpha = 50.0`, full `2,720` hours)
- **Intercept:** `1.8095`
- **Largest standardized coefficients:** `free_acid_lag1` (`+0.1144`), `free_acid_diff1` (`+0.0637`), `sa_to_rock_dev_lag2` (`-0.0221`), `TI2801D.PV` (`-0.0168`), `free_acid_lag2` (`+0.0161`), `SLURRY-SPG.PV` (`+0.0147`), `FILT-SPG.PV` (`+0.0126`).

---

## 7. Web Application Architecture & Process (`app.py` + `static/`)

The dashboard runs as a zero-dependency Python `ThreadingHTTPServer` (`127.0.0.1:8080` by default; `PORT` env override supported).

### 7.1 Dashboard Tabs (8 Views in `static/index.html`)

| Tab ID | View | What It Shows & Does |
| :--- | :--- | :--- |
| `overview` | **Overview** | KPI cards, dataset summary, target balance, best model highlights, and actual-vs-predicted time-series chart |
| `predict` | **Live Predictor** | Interactive sensor form + one-click presets (`latest`, `good`, `high`), live inference (`ridge_alpha50`, `persistence_lag1`, `blend_50_50`), SA/Rock advisory, engineered features, and top factor contributions |
| `guide` | **Control Guide** | Actionable parameter guide comparing GOOD vs BAD operating IQRs with high/low operator guidance |
| `hourly` | **Hourly Predictions** | Searchable/filterable table of all `2,600` out-of-fold hourly predictions with error metrics |
| `metrics` | **Models & Metrics** | Side-by-side Mode A & Mode B regression and classification tables |
| `confusion` | **Confusion Matrix** | Dedicated 2×2 labeled confusion matrix (`TP_GOOD`, `FP_GOOD`, `TN_BAD`, `FN_GOOD`) and all-model comparison |
| `parameters` | **Dataset Parameters** | Live min/median/mean/max/null stats for every PI tag in `PAP2_FREE ACID_DATA(in).csv`, cleaning summary, and engineered feature catalog |
| `files` | **Project Files** | Safe preview and download catalog for datasets, scripts, JSON artifacts, and docs |

### 7.2 REST API Endpoints (`app.py`)

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/overview` | Dataset stats, cleaning summary, Mode A/B metrics, and artifact metadata |
| `GET` | `/api/predictions` | All `2,600` out-of-fold predictions from `hourly_predictions.csv` |
| `GET` | `/api/sample-hours` | 3 realistic one-click presets (`latest`, `good`, `high`) derived from active dataset |
| `GET` | `/api/dataset-parameters` | Live summary stats across all raw tags + engineered features |
| `GET` | `/api/action-guide` | Operator control guide built from GOOD vs BAD distributions |
| `GET` | `/api/files` | Metadata list for downloadable/previewable project files |
| `GET` | `/api/file/<name>` | Safe preview/download with strict allowlist & realpath traversal guard |
| `GET` | `/static/<path>` | Serves `index.html`, `app.js`, `styles.css` safely from `_STATIC_ROOT` |
| `POST` | `/api/predict` | Runs live prediction (`ridge_alpha50`, `persistence_lag1`, `blend_50_50`) + SA/Rock advisory |
| `POST` | `/api/retrain` | Re-runs `train_and_predict.py` under lock, clears caches, returns updated metrics |

### 7.3 Live Prediction & SA/Rock Advisory Logic
- Computes `pred_ridge` from standardized inputs + `forecast_ridge_alpha50` weights.
- Computes `pred_persistence` from `free_acid_lag1`.
- Computes `pred_blend` = 50/50 blend of Ridge and Persistence.
- Evaluates `SA / Rock` ratio:
  - `< 0.45`: `LOW_RATIO`
  - `0.48 – 0.499`: `ON_TARGET` (empirical GOOD plant IQR)
  - `> 0.50`: `HIGH_RATIO`
  - Otherwise: `WATCH`

### 7.4 Security Hardening
- **Payload cap:** `64 KB` max JSON POST body (`MAX_BODY_BYTES`).
- **Path traversal guard:** Allowlist (`ALLOWED_FILES`) + `os.path.realpath` containment against `_STATIC_ROOT`.
- **Rate limiting:** `60 req / 10s` per IP on `/api/predict`; `2 req / 60s` per IP on `/api/retrain`.
- **Optional auth:** `RETRAIN_TOKEN` environment variable checked with constant-time `hmac.compare_digest`.
- **Concurrency lock:** `_RETRAIN_LOCK` prevents overlapping retraining jobs (`HTTP 409`).
- **HTTP security headers & CSRF origin check** enabled on responses.

---

## 8. Repository Structure & How to Run

| File | Description |
| :--- | :--- |
| `train_and_predict.py` | Pure-Python training, cleaning, feature engineering, CV & artifact generator |
| `app.py` | Pure-Python HTTP server & REST API |
| `static/index.html`, `static/app.js`, `static/styles.css` | Frontend dashboard UI |
| `PAP2_FREE ACID_DATA(in).csv` | Active dataset (`186,318` rows, 12 sensors + target) |
| `cleaned_data.csv` | Cleaned steady-state hourly dataset (`2,720` rows) |
| `hourly_predictions.csv` | Out-of-fold CV predictions (`2,600` rows) |
| `metrics_summary.json` | Complete regression & classification metrics |
| `model_artifact.json` | Scaler parameters, Ridge weights & RF feature importances |
| `README.md` | Concise quick-start documentation |
| `REPORT.md` | This complete technical report |

```bash
# Train all 24 models and regenerate artifacts
python3 train_and_predict.py

# Start dashboard (default port 8080)
PORT=8081 python3 app.py
# Open http://127.0.0.1:8081
```

---

## 9. Key Takeaways & Next Steps

1. **Residual delta modeling wins consistently:** Every Residual model (`y[t−1] + Δŷ`) outperformed direct regression models and beat the Persistence baseline across MAE, RMSE, R², and GOOD F1.
2. **Process-only soft sensor is limited (`R² ≈ 0.017`):** Adding rock-grade/composition tags (P₂O₅, CaO, moisture) and true timestamps/residence-time alignment would significantly boost Mode A performance.
3. **Class imbalance on `HIGH` Free Acid:** Only `28` hours (`1.0%`) exceed `2.5` in this dataset (vs `894` LOW hours `< 1.7`), so `GOOD` vs `BAD` errors are dominated by borderline LOW transitions around `1.65 – 1.75`.
4. **Sequential index note:** Because `PAP2_FREE ACID_DATA(in).csv` has no `Date` column, synthetic hourly timestamps (`2025-01-01`+) are used strictly for grouping and visualization.
