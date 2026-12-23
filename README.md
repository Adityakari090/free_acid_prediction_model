# PAP-02 Hourly Free Acid Prediction Model (`GOOD` / `BAD`)

End-to-end, **zero-dependency pure-Python** machine learning pipeline and web dashboard for predicting **Free Acid (`FREE-ACID.PV`)** on an **hourly (`1H`) basis** for **Coromandel International Ltd. — Vizag PAP-02 Reactor-1 & Filtration Section**, and classifying every hour against the target operating window:

- **`1.7 ≤ Free Acid ≤ 2.5`** → **`GOOD`**
- **`Free Acid < 1.7` or `Free Acid > 2.5`** → **`BAD`**

---

## 1. Business Context & Process Notes (From Plant Sketch)

Key process facts captured from the handwritten PAP-02 plant notes:

- **Plants / Impact:** `SAP` and **`PAP`** *(high-impact unit)*
- **Complex Raw Materials:** `NH₃`, **`PA` (Phosphoric Acid)**, `SA` (Sulfuric Acid), `Urea`, `Potash`, `Water`
  - **Basic raw materials:** `NH₃`, `PA`, `SA`
  - **Key profit contributor:** **`PA` (Phosphoric Acid)**
  - **Economic value:** **`1 MT PA = ₹1,50,000`**
- **Stoichiometric Operating Equation (Reference Basis = `100 T/hr Rock`):**
  - **`45–47 T/hr SA` per `100 T/hr Rock`** → target `SA / Rock` ratio band **`[0.45, 0.47]`** (midpoint **`0.46`**)
  - Operating outside this ratio pushes Free Acid out of spec (excess SA raises Free Acid above `2.5`; insufficient SA drops Free Acid below `1.7`).
- **Critical Quality Parameter:** **`Free Acid`** measured after digestion (**target window `1.7 – 2.5`**; lower reference annotation `1.1 – 1.2`).
- **Prediction Goal:** **Hourly basis prediction** of Free Acid value and `GOOD` / `BAD` status.

### Process Flow Diagram

```mermaid
flowchart LR
    R["Rock Feed (100 T/hr ref)"] --> A
    SA["SA — Sulfuric Acid (45–47 T/hr eq.)"] --> A
    RA["Return Acid"] --> A

    subgraph Reactor["Multi-Compartment Exothermic Reactor (Temp Controlled)"]
        A["Compartment A (Agitator)"] --> B["Compartment B (Agitator)"]
        B --> C["Compartment C (Agitator)"]
        C --> D["Compartment D (Agitator)"]
    end

    D --> OD["Old Digester"]
    OD --> ND["New Digester"]
    ND --> FA["FREE ACID — Critical (GOOD: 1.7–2.5)"]
    ND --> SL["Slurry"]
    SL --> F["Vacuum Filtration"]
    F --> V["Vacuum"]
```

---

## 2. Dataset Overview & Merging History

Three Coromandel PI Historian Excel exports (35 columns: `Date` + 34 sensor/lab tags, 1-minute resolution) were aligned by tag name, deduplicated on rounded ISO timestamps, sorted chronologically, and merged into a single file: [raw_data.csv](raw_data.csv).

| Dataset | Date Range | 1-Min Rows | Overlaps / Header Mismatches |
| :--- | :--- | ---: | :---: |
| Dataset 1 (`PAP_02_TAS404020_data_for_reactor_1.xlsx`) | `2024-08-27 00:00` → `2024-08-31 23:59` | 7,200 | — |
| Dataset 2 (`PAP_02_TAS404020_data_for_reactor_2.xlsx`) | `2024-09-01 00:00` → `2024-09-15 23:59` | 21,600 | 0 / 0 |
| Dataset 3 (`PAP_02_TAS404020_data_for_reactor_original_-_Copy.xlsx`) | `2024-09-16 00:00` → `2024-09-30 23:59` | 21,600 | 0 / 0 |
| **Merged Total (`raw_data.csv`, 33.97 MB)** | **`2024-08-27 00:00` → `2024-09-30 23:59` (35 days)** | **50,400** | **840 raw hours** |

---

## 3. Methodology & Step-by-Step Pipeline

Every step is implemented inside [train_and_predict.py](train_and_predict.py) using pure Python 3 stdlib (zero external packages required).

### Step 1 — Tag Hygiene & Coercion
- **Dropped 3 dead PI tags (100% bad data):** `FIC2905A.PV`, `GA2901A-AI.PV`, `GA2901A-SI.PV`.
- **Coerced bad strings to missing (`None`):** `""`, `"nan"`, `"null"`, `"none"`, `"bad"`, `"comm fail"`, `"i/o timeout"`, `"no data"`, and non-finite floats.
- **Zero-drift negative clipping:** Clipped negative sensor drift at `0.0` on non-negative flow/current tags: `FIC2804.PV`, `FIC2805.PV`, `GD2801A-AI.PV`.

### Step 2 — Data Cleaning (Nulls, Interpolated Outages, Shutdowns, Missing Labs)
Before training, the raw 1-minute data and hourly buckets are filtered to keep only genuine steady-state plant operation (saved to [cleaned_data.csv](cleaned_data.csv)):

| Cleaning Step | Rule | Removed | Remaining |
| :--- | :--- | ---: | ---: |
| **Null / bad 1-min rows** | Drop rows where any of `FREE-ACID.PV`, `PRODN-1.PV`, `TOTAL-ROCK.PV`, `FI2801.PV` is null/non-finite | **24 rows** | **50,376 rows** |
| **Missing / sparse lab hours** | Require `≥ 15` valid `FREE-ACID.PV` 1-min samples per hour | **0 hours** | 840 hours |
| **Linearly interpolated PI outage** | Drop hours where `mean(|d²x|) / mean(|dx|) < 0.08` across `≥ 3` of 5 probe tags (`PRODN-1.PV`, `TOTAL-ROCK.PV`, `FI2801.PV`, `TI2802.PV`, `LI2802.PV`) — catches exact straight-line ramps (`2024-09-16 13:00` → `2024-09-17 11:00`) | **23 hours** | 817 hours |
| **Plant shutdown / low-load hours** | Drop hours with `PRODN-1.PV < 15 T/hr` OR `TOTAL-ROCK.PV < 50 T/hr` OR `FI2801.PV < 20 T/hr` | **113 hours** | **704 clean hours** |

**Cleaned dataset balance (`704` hours):**
- **`FREE-ACID.PV`:** min `1.655`, max `3.250`, mean `2.540`
- **`GOOD` (`[1.7, 2.5]`):** **`286` hours (`40.6%`)**
- **`BAD`:** **`418` hours (`59.4%`)** → `HIGH > 2.5`: **`417` hours**, `LOW < 1.7`: **`1` hour**

### Step 3 — Hourly Aggregation & Feature Engineering
1-minute readings are averaged into hourly (`1H`) buckets and enriched with domain physics features derived from the PAP-02 process sketch:

1. **Stoichiometric Chemistry Features (from the 45–47 T/hr SA per 100 T/hr Rock rule):**
   - `acid_to_rock_ratio` = `FI2801.PV / TOTAL-ROCK.PV`
   - `sa_stoich_expected` = `TOTAL-ROCK.PV × 0.46`
   - `sa_stoich_error` = `FI2801.PV − sa_stoich_expected`
   - `sa_to_rock_deviation` = `acid_to_rock_ratio − 0.46`
   - `acid_split_ratio` = `FIC2802.PV / (FIC2802.PV + FIC2803.PV)` *(Reactor A vs B acid split)*
2. **Reactor Compartment & Filtration Dynamics:**
   - `agitator_abcd_mean`, `agitator_abcd_range` *(across agitators A, B, C, D)*
   - `temp_reactor_mean`, `temp_reactor_spread` *(exothermic profile across `TI2801B`, `TI2801D`, `TI2802`, `TI2804`, `TI2805`)*
   - `slurry_to_prodn_ratio` = `FI2815.PV / PRODN-1.PV`
   - `prodn_std` *(within-hour throughput volatility)*
   - `low_throughput_flag` *(indicator for `PRODN-1.PV < 15`)*
3. **Process Residence-Time Lag Features** *(computed strictly across consecutive valid hours with gap `≤ 2h` so no lag crosses a shutdown)*:
   - `sa_to_rock_dev_lag1`, `sa_to_rock_dev_lag2`
   - `acid_to_rock_ratio_lag1`, `acid_to_rock_ratio_roll3` *(3-hour rolling mean)*
   - `temp_reactor_mean_lag1`, `LI2802_lag1`
4. **Target Lag & Lab Staleness Features** *(Mode B forecasting only — excluded from Mode A soft-sensor)*:
   - `free_acid_lag1`, `free_acid_lag2`, `free_acid_diff1`
   - `hours_since_fa_change` *(how long since the step-and-hold lab value changed)*

### Step 4 — Leakage-Free Scaling & Imputation
Inside **every CV fold**, `StandardScalerImputer` is fit **strictly on past training hours**:
- Missing values imputed with **training-fold medians**
- Features standardized to zero mean / unit variance
- Robust z-score clipping at **`±3.5`** to prevent transient plant spikes from distorting predictions

### Step 5 — Train / Test Split (Chronological Expanding-Window CV)
Random splits are **not** used because they leak future process states into training. Instead, models are evaluated with **chronological expanding-window cross-validation** across the **704 clean hourly rows**:

- **`start_train_size = 36` hours**
- **`step_size = 12` hours** per fold
- **56 folds** → **`668` out-of-fold test hours** (`2024-08-28 12:00:00` → `2024-09-30 23:00:00`)

```text
Fold  1:  Train [0 ..  35]  →  Test [ 36 ..  47]  (12 hrs)
Fold  2:  Train [0 ..  47]  →  Test [ 48 ..  59]  (12 hrs)
Fold  3:  Train [0 ..  59]  →  Test [ 60 ..  71]  (12 hrs)
...
Fold 56:  Train [0 .. 695]  →  Test [696 .. 703]  ( 8 hrs)
```

After evaluation finishes, the final live-inference artifact ([model_artifact.json](model_artifact.json)) is fit on all **704** clean hours.

---

## 4. Models Implemented (24 Total Runs: 9 Mode A + 15 Mode B)

The pipeline evaluates two distinct operational modes:

- **Mode A — Soft-Sensor (No Target Lag):** Predicts Free Acid **purely from process sensors, lab ratios, and process lags** (no previous Free Acid value used). Useful when the lab analyzer is offline or delayed.
- **Mode B — 1-Hour Forecasting (Sensors + Lagged Free Acid):** Combines process sensors and process lags with recent `FREE-ACID.PV` history to forecast the next hour.

### Core Model Families (Used in Both Mode A & Mode B)
| Model | Type | Description |
| :--- | :--- | :--- |
| `Persistence_Lag1` | Baseline | Copies previous hour's Free Acid (`ŷₜ = yₜ₋₁`). Reference benchmark. |
| `Ridge_alpha100` | Linear (L2) | Closed-form L2-regularized linear regression (`α = 100`). Handles collinear PI sensors cleanly. |
| `Ridge_alpha250` | Linear (L2) | Stronger L2 shrinkage (`α = 250`) to reduce variance on noisy hours. |
| `ElasticNet` | Linear (L1+L2) | Coordinate-descent ElasticNet (`α = 0.05`, `l1_ratio = 0.5`) combining sparsity and shrinkage. |
| `KNN_Weighted_k9` | Instance / Distance | Inverse-distance-weighted `k`-Nearest Neighbors (`k = 9`) in standardized sensor space. |
| `KernelRidge_RBF` | Nonlinear Kernel | RBF Kernel Ridge Regression (`α = 1.5`, `γ = 1/d`) capturing smooth nonlinear interactions. |
| `ExtraTrees` | Tree Ensemble | Extremely Randomized Trees (random split thresholds, 50 trees, `max_depth = 5`). |
| `GradientBoosting` | Boosted Trees | Sequential Gradient Boosted Regression Trees (40 trees, `lr = 0.1`, `max_depth = 2`). |
| `RandomForest` | Bagged Trees | Bootstrapped Random Forest Regressor (80 trees, `max_depth = 4`), also provides feature importances. |

### Residual & Ensemble Models (Mode B Only)
Residual models learn the **hourly change `Δyₜ = yₜ − yₜ₋₁`** from process sensors and add it back to the last known reading: `ŷₜ = yₜ₋₁ + f(xₜ)`.

| Model | Description |
| :--- | :--- |
| `Residual_Ridge_a250` | `yₜ₋₁ + Ridge(α = 250)` predicting `Δyₜ`. **Best overall model on cleaned data.** |
| `Residual_RF` | `yₜ₋₁ + RandomForest(80 trees, depth=3)` predicting `Δyₜ`. |
| `Residual_ExtraTrees` | `yₜ₋₁ + ExtraTrees(50 trees, depth=4)` predicting `Δyₜ`. |
| `Residual_GBR` | `yₜ₋₁ + GradientBoosting(35 trees, lr=0.08, depth=2)` predicting `Δyₜ`. |
| `Blend_Pers_ResRF` | 50/50 blend of `Persistence_Lag1` and `Residual_RF`. |
| `Stacking_Ensemble` | Equal-weight ensemble of `Residual_Ridge_a250`, `Residual_RF`, `Residual_ExtraTrees`, and `Residual_GBR`. |

---

## 5. Evaluation Results

### Impact of Data Cleaning + Process Lag Features
| Metric | Before (840 Raw Hours) | After (704 Clean Hours + Lags) | Change |
| :--- | :---: | :---: | :---: |
| **Best Mode A RMSE** | `0.1929` (`KernelRidge_RBF`) | **`0.1634`** (`Ridge_alpha100`) | **−15.3%** error |
| **Best Mode A R²** | `0.2868` | **`0.3875`** | **+0.1007 R²** |
| **Best Mode A Accuracy** | `68.2%` (`RandomForest`) | **`71.3%`** (`RandomForest`) | **+3.1 pts** |
| **Best Mode B RMSE** | `0.1194` (`Residual_GBR`) | **`0.1186`** (`Residual_Ridge_a250`) | **New lowest RMSE** |
| **Best Mode B MAE** | `0.0832` (`Stacking_Ensemble`) | **`0.0828`** (`Residual_Ridge_a250`) | **New lowest MAE** |
| **Gain over `Persistence_Lag1`** | `0.0115` RMSE (`−8.8%`) | **`0.0251` RMSE (`−17.5%`)** | **2× larger gain** |

### Mode A: Soft-Sensor (No Target Lag — 668 Clean Test Hours)
| Model | MAE | RMSE | R² | Acc | GOOD F1 | TP/FP/TN/FN |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: |
| `Persistence_Lag1` *(baseline)* | 0.1024 | 0.1437 | 0.5260 | 80.4% | 0.768 | 217/65/320/66 |
| **`Ridge_alpha100`** *(best sensor-only)* | **0.1268** | **0.1634** | **0.3875** | 71.0% | **0.639** | 172/83/302/111 |
| `Ridge_alpha250` | 0.1284 | 0.1663 | 0.3655 | 69.6% | 0.609 | 158/78/307/125 |
| `ElasticNet` | 0.1281 | 0.1669 | 0.3605 | 70.2% | 0.600 | 149/65/320/134 |
| `RandomForest` | 0.1292 | 0.1705 | 0.3325 | **71.3%** | 0.635 | 167/76/309/116 |
| `ExtraTrees` | 0.1312 | 0.1718 | 0.3229 | 69.9% | 0.633 | 173/91/294/110 |
| `KernelRidge_RBF` | 0.1311 | 0.1727 | 0.3154 | 70.7% | 0.634 | 170/83/302/113 |
| `GradientBoosting` | 0.1337 | 0.1738 | 0.3068 | 70.4% | 0.616 | 159/74/311/124 |
| `KNN_Weighted_k9` | 0.1447 | 0.1870 | 0.1977 | 69.0% | 0.603 | 157/81/304/126 |

### Mode B: 1-Hour Forecasting (Sensors + Lagged Free Acid — 668 Clean Test Hours)
| Model | MAE | RMSE | R² | Acc | GOOD F1 | TP/FP/TN/FN |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: |
| **`Residual_Ridge_a250`** *(best overall)* | **0.0828** | **0.1186** | **0.6774** | 82.9% | 0.797 | 224/55/330/59 |
| `Stacking_Ensemble` | 0.0863 | 0.1240 | 0.6469 | **83.2%** | **0.801** | 226/55/330/57 |
| `Residual_RF` | 0.0880 | 0.1270 | 0.6300 | 83.1% | **0.801** | 228/58/327/55 |
| `Residual_GBR` | 0.0887 | 0.1270 | 0.6296 | 82.9% | 0.796 | 222/53/332/61 |
| `Ridge_alpha100` *(best direct)* | 0.0948 | 0.1276 | 0.6265 | 79.9% | 0.747 | 198/49/336/85 |
| `Residual_ExtraTrees` | 0.0902 | 0.1286 | 0.6205 | 81.9% | 0.786 | 222/60/325/61 |
| `ElasticNet` | 0.0971 | 0.1307 | 0.6082 | 78.7% | 0.733 | 195/54/331/88 |
| `Blend_Pers_ResRF` | 0.0937 | 0.1337 | 0.5896 | 81.6% | 0.782 | 221/61/324/62 |
| `GradientBoosting` | 0.0993 | 0.1364 | 0.5730 | 79.0% | 0.739 | 198/55/330/85 |
| `Ridge_alpha250` | 0.1016 | 0.1367 | 0.5708 | 77.4% | 0.709 | 184/52/333/99 |
| `RandomForest` | 0.1029 | 0.1416 | 0.5395 | 78.1% | 0.731 | 198/61/324/85 |
| `Persistence_Lag1` *(baseline)* | 0.1024 | 0.1437 | 0.5260 | 80.4% | 0.768 | 217/65/320/66 |
| `ExtraTrees` | 0.1077 | 0.1446 | 0.5203 | 79.3% | 0.733 | 189/44/341/94 |
| `KernelRidge_RBF` | 0.1073 | 0.1504 | 0.4807 | 78.7% | 0.725 | 187/46/339/96 |
| `KNN_Weighted_k9` | 0.1307 | 0.1709 | 0.3294 | 72.5% | 0.646 | 168/69/316/115 |

### Top 10 Soft-Sensor Feature Importances (Random Forest, No Target Lag)
| Rank | Feature | Importance | Note |
| :---: | :--- | ---: | :--- |
| 1 | `sa_stoich_error` | **0.2707** | Deviation from 0.46× Rock SA target |
| 2 | `acid_to_rock_ratio` | **0.1916** | Live SA / Rock feed ratio |
| 3 | `sa_to_rock_deviation` | **0.1799** | Ratio minus 0.46 midpoint |
| 4 | `GA2801-SI.PV` | 0.0423 | Agitator / drive speed |
| 5 | `temp_reactor_spread` | 0.0305 | Exothermic temperature spread |
| 6 | `TDY2806.PV` | 0.0282 | Reactor temperature tag |
| 7 | `acid_to_rock_ratio_roll3` | 0.0275 | 3-hr rolling SA/Rock ratio *(lag feature)* |
| 8 | `TI2802.PV` | 0.0219 | Reactor compartment temperature |
| 9 | `sa_to_rock_dev_lag2` | 0.0160 | 2-hr lagged SA/Rock deviation *(residence time)* |
| 10 | `temp_reactor_mean` | 0.0121 | Mean reactor temperature |

*The top 3 stoichiometry features account for **64.2%** of Random Forest importance once shutdowns and interpolated outages are removed.*

---

## 6. Project Files

- [train_and_predict.py](train_and_predict.py) — Full data-cleaning, feature-engineering, CV evaluation, and artifact-saving pipeline (pure Python 3 stdlib).
- [app.py](app.py) — Zero-dependency HTTP server providing the interactive dashboard, live inference API, retraining trigger, and file preview/downloads.
- `static/` (`index.html`, `styles.css`, `app.js`) — Clean, high-contrast web UI with Overview Dashboard, Live Predictor, Hourly Predictions table, Models & Metrics inspector, and Files browser.
- [raw_data.csv](raw_data.csv) — Merged 1-minute PI sensor dataset (`50,400` rows, `2024-08-27` → `2024-09-30`).
- [cleaned_data.csv](cleaned_data.csv) — Cleaned steady-state hourly dataset (`704` rows) with engineered and residence-time lag features.
- [hourly_predictions.csv](hourly_predictions.csv) — Out-of-fold predictions across all `668` chronological CV test hours.
- [model_artifact.json](model_artifact.json) — Trained scaler medians/means/stds, Ridge (`α=50`) coefficients, process context, and RF feature importances.
- [metrics_summary.json](metrics_summary.json) — Dataset stats, cleaning breakdown, and full Mode A & Mode B metrics.

---

## 7. How to Run

### Run Training & Evaluation Pipeline
```bash
python3 train_and_predict.py
```
Or point directly to a new `.xlsx` PI export workbook:
```bash
python3 train_and_predict.py /path/to/new_data.xlsx
```

### Launch the Web Dashboard
```bash
python3 app.py
```
Then open **http://127.0.0.1:8080** in your browser.

---

## 8. Limitations & Recommended Next Steps

- **Scarcity of `LOW < 1.7` samples:** Only **1 out of 704** cleaned hours falls below `1.7`, so the model cannot yet reliably learn the under-dosed failure boundary until historical logs with low Free Acid excursions are added.
- **Unmeasured feed chemistry:** Rock phosphate grade (`P₂O₅%`, `CaO%`, moisture) and sulfuric acid concentration (%) are not present in the PI tag list; adding them would explain much of the remaining variance in the stoichiometric SA requirement.
- **Classification optimization:** `GOOD` / `BAD` status currently comes from thresholding regression predictions at `[1.7, 2.5]`. A dedicated probability classifier with tuned decision thresholds can further improve accuracy and F1.
- **Step-and-hold lab target:** `FREE-ACID.PV` is sampled periodically rather than continuously, so residual models and `hours_since_fa_change` naturally outperform sensor-only soft sensors.
