# Hourly Free Acid Prediction Model (`GOOD` / `BAD`)

Predicts **Free Acid (`FREE-ACID.PV`)** on an **hourly (`1H`)** basis from Coromandel International Ltd. Vizag PAP-02 Reactor & Filtration PI sensor data (`2024-08-27` to `2024-08-31`, 7,200 1-minute rows → 120 hourly buckets), and classifies each hour using:

- **`1.7 <= Free Acid <= 2.5`** → **`GOOD`**
- **`Free Acid < 1.7` or `Free Acid > 2.5`** → **`BAD`**

## Files

- `train_and_predict.py` — Zero-dependency pure-Python pipeline (reads `.xlsx` or `.csv`, cleans bad PI strings, engineers process ratios, evaluates with strict chronological expanding-window CV, saves predictions and artifacts).
- `raw_data.csv` — Extracted 7,200-row 1-minute dataset from `Sheet2`.
- `hourly_predictions.csv` — Out-of-fold chronological hourly predictions (`actual_free_acid`, `actual_status`, model predictions, `pred_status_best`, `abs_err_best`).
- `model_artifact.json` — Trained scaler parameters, feature list, Ridge coefficients, and soft-sensor Random Forest feature importances.
- `metrics_summary.json` — Full regression & classification metrics across Mode A (Soft-Sensor) and Mode B (1-Hour Forecasting).

## Usage

Run on the already-extracted CSV:
```bash
python3 train_and_predict.py
```

Or run directly on a new `.xlsx` file in the same PI export format:
```bash
python3 train_and_predict.py /path/to/new_data.xlsx
```

## Key Data Preprocessing Rules

1. **Dropped 100% bad PI tags**: `FIC2905A.PV`, `GA2901A-AI.PV`, `GA2901A-SI.PV` (all `[-11059] No Good Data For Calculation`).
2. **Partial bad strings coerced & imputed**: `GD2801A-AI.PV` (191), `TI2805.PV` (3), `TI2804.PV` (2) imputed using training-fold medians only (no leakage).
3. **Zero-drift negative clipping**: Non-negative flow/current tags (`FIC2804.PV`, `FIC2805.PV`, `GD2801A-AI.PV`) clipped at `0`.
4. **Robust z-score clipping**: Standardized features clipped at `±3.5` to prevent plant-trip outliers from distorting linear predictions.
5. **Domain features**: `acid_split_ratio`, `acid_to_rock_ratio`, `slurry_to_prodn_ratio`, `low_throughput_flag`, `prodn_std`, plus lagged Free Acid (`free_acid_lag1`, `free_acid_lag2`, `free_acid_diff1`) in forecasting mode.

## Important Limitations

- **Short history**: Only **5 days (120 hours)** of data are present in this workbook.
- **Class imbalance & missing lower tail**: Only **10 / 120 hours (8.3%)** are `GOOD` (`[1.7, 2.5]`), and **0 hours** fall below `1.7`. The model cannot yet learn the `< 1.7` failure boundary until multi-week/multi-month historical data containing low-acid excursions is added.
- **Step-and-hold lab target**: `FREE-ACID.PV` is a low-frequency lab measurement updated roughly every 1–3 hours, so lagged/residual models strongly outperform pure sensor-only soft sensors.
