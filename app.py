#!/usr/bin/env python3
"""
Free Acid Hourly Prediction Web Application
Zero-dependency Python 3 HTTP server serving:
- Interactive dashboard & live prediction UI (static/index.html)
- REST API for metrics, hourly predictions, real-time inference, and retraining
- Safe preview & download for all project files and artifacts
"""

from __future__ import annotations

import csv
import datetime
import hmac
import json
import math
import mimetypes
import os
import subprocess
import sys
import threading
import time
import traceback
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

METRICS_PATH = os.path.join(BASE_DIR, "metrics_summary.json")
ARTIFACT_PATH = os.path.join(BASE_DIR, "model_artifact.json")
PREDICTIONS_PATH = os.path.join(BASE_DIR, "hourly_predictions.csv")
RAW_DATA_PATH = os.path.join(BASE_DIR, "raw_data.csv")
TRAIN_SCRIPT = os.path.join(BASE_DIR, "train_and_predict.py")

FILE_CATALOG: List[Dict[str, str]] = [
    {
        "name": "train_and_predict.py",
        "category": "Pipeline",
        "description": "Zero-dependency pure-Python ML training, CV evaluation, and prediction script.",
        "previewable": "text",
    },
    {
        "name": "metrics_summary.json",
        "category": "Metrics",
        "description": "Regression & classification metrics for Mode A (Soft-Sensor) and Mode B (1-Hour Forecasting).",
        "previewable": "text",
    },
    {
        "name": "model_artifact.json",
        "category": "Model",
        "description": "StandardScaler medians/means/stds, Ridge (α=50) coefficients, and RF feature importances.",
        "previewable": "text",
    },
    {
        "name": "hourly_predictions.csv",
        "category": "Predictions",
        "description": "Out-of-fold chronological hourly predictions across all CV test hours.",
        "previewable": "csv",
    },
    {
        "name": "raw_data.csv",
        "category": "Dataset",
        "description": "Merged 1-minute PI sensor dataset (2024-08-27 to 2024-09-30, 50,400 rows).",
        "previewable": "csv",
    },
    {
        "name": "cleaned_data.csv",
        "category": "Cleaned Data",
        "description": "Steady-state cleaned hourly dataset (nulls, shutdowns, missing labs & interpolated outages removed + lag features).",
        "previewable": "csv",
    },
    {
        "name": "README.md",
        "category": "Docs",
        "description": "Project documentation, preprocessing rules, usage instructions, and limitations.",
        "previewable": "text",
    },
    {
        "name": "PAP_02_TAS404020_data_for_reactor_1.xlsx",
        "category": "Source Excel",
        "description": "Original Coromandel International Ltd. Vizag PAP-02 Reactor-1 PI export workbook.",
        "previewable": "binary",
    },
]
ALLOWED_FILES = {item["name"]: item for item in FILE_CATALOG}

# Cache for sample hourly presets derived from raw_data.csv
_SAMPLE_CACHE: Optional[List[Dict[str, Any]]] = None
_PARAMS_CACHE: Optional[Dict[str, Any]] = None

DEAD_TAGS = {"FIC2905A.PV", "GA2901A-AI.PV", "GA2901A-SI.PV"}
CLIP_ZERO_TAGS = {"FIC2804.PV", "FIC2805.PV", "GD2801A-AI.PV"}

PARAMETER_CATALOG: List[Dict[str, str]] = [
    {"tag": "PRODN-1.PV", "description": "Through put (PA2901 PRODN TPH)", "group": "Feed & Throughput"},
    {"tag": "TOTAL-ROCK.PV", "description": "Total Rock Feed (DC2801 TOT RCK)", "group": "Feed & Throughput"},
    {"tag": "FIC2802.PV", "description": "H2SO4 to Attack Reactor A Flow", "group": "Acid & Return Acid"},
    {"tag": "FIC2803.PV", "description": "H2SO4 to Attack Reactor B Flow", "group": "Acid & Return Acid"},
    {"tag": "FI2801.PV", "description": "Total Sulfuric Acid (SA) Flow", "group": "Acid & Return Acid"},
    {"tag": "FIC2804.PV", "description": "Recycle Acid to Attack Reactor A Flow", "group": "Acid & Return Acid"},
    {"tag": "FIC2805.PV", "description": "Recycle Acid to Attack Reactor B Flow", "group": "Acid & Return Acid"},
    {"tag": "FIC2905.PV", "description": "Return Acid Pump A Discharge Flow Total", "group": "Acid & Return Acid"},
    {"tag": "FIC2905A.PV", "description": "Return Acid Pump B Discharge Flow Total", "group": "Acid & Return Acid"},
    {"tag": "GD2801A-AI.PV", "description": "Attack Agitator A Current", "group": "Agitators"},
    {"tag": "GD2801B-AI.PV", "description": "Attack Agitator B Current", "group": "Agitators"},
    {"tag": "GD2801C-AI.PV", "description": "Attack Agitator C Current", "group": "Agitators"},
    {"tag": "GD2801D-AI.PV", "description": "Attack Agitator D Current", "group": "Agitators"},
    {"tag": "GD2802A-AI.PV", "description": "New Digestion Tank Agitator Current", "group": "Agitators"},
    {"tag": "TI2805.PV", "description": "DHS to Attack Reactor A Temperature", "group": "Temperature"},
    {"tag": "TI2801B.PV", "description": "Attack Reactor B Temperature", "group": "Temperature"},
    {"tag": "TI2801D.PV", "description": "Attack Reactor D Temperature", "group": "Temperature"},
    {"tag": "TI2802.PV", "description": "Digester Tank Temperature", "group": "Temperature"},
    {"tag": "TDY2806.PV", "description": "TD LLFC Inlet & Outlet Temperature", "group": "Temperature"},
    {"tag": "TI2804.PV", "description": "DHS to Flash Cooler Temperature", "group": "Temperature"},
    {"tag": "LI2802.PV", "description": "New Digestion Tank Level", "group": "Level & Vacuum"},
    {"tag": "PIC2801.PV", "description": "Low Level Flash Cooler Vacuum", "group": "Level & Vacuum"},
    {"tag": "GA2801-AI.PV", "description": "LLFC Circulation Pump Current", "group": "Slurry & Filtration"},
    {"tag": "GA2801-SI.PV", "description": "LLFC Circulation Pump Speed", "group": "Slurry & Filtration"},
    {"tag": "FI2815.PV", "description": "CWS to Condenser Flow", "group": "Slurry & Filtration"},
    {"tag": "FIC2902.PV", "description": "Filter Feed Slurry Flow", "group": "Slurry & Filtration"},
    {"tag": "GA2901A-AI.PV", "description": "Slurry Feed Pump A Current (amps)", "group": "Slurry & Filtration"},
    {"tag": "GA2901B-AI.PV", "description": "Slurry Feed Pump B Current (amps)", "group": "Slurry & Filtration"},
    {"tag": "GA2901A-SI.PV", "description": "Slurry Feed Pump A Speed (RPM)", "group": "Slurry & Filtration"},
    {"tag": "GA2901B-SI.PV", "description": "Slurry Feed Pump B Speed (RPM)", "group": "Slurry & Filtration"},
    {"tag": "FILT-SPG.PV", "description": "Filter Specific Gravity (lab)", "group": "Lab / Quality"},
    {"tag": "SLURRY-SPG.PV", "description": "Slurry Specific Gravity (lab)", "group": "Lab / Quality"},
    {"tag": "REACT-SOLIDS.PV", "description": "Reactor Solids (lab)", "group": "Lab / Quality"},
    {"tag": "FREE-ACID.PV", "description": "Free Acid — Target (GOOD: 1.7–2.5)", "group": "Target"},
]

ENGINEERED_CATALOG: List[Dict[str, str]] = [
    {"name": "acid_to_rock_ratio", "group": "Stoichiometry", "mode": "Mode A + B", "formula": "FI2801.PV / TOTAL-ROCK.PV"},
    {"name": "sa_stoich_expected", "group": "Stoichiometry", "mode": "Mode A + B", "formula": "TOTAL-ROCK.PV × 0.46"},
    {"name": "sa_stoich_error", "group": "Stoichiometry", "mode": "Mode A + B", "formula": "FI2801.PV − (TOTAL-ROCK.PV × 0.46)"},
    {"name": "sa_to_rock_deviation", "group": "Stoichiometry", "mode": "Mode A + B", "formula": "acid_to_rock_ratio − 0.46"},
    {"name": "acid_split_ratio", "group": "Stoichiometry", "mode": "Mode A + B", "formula": "FIC2802.PV / (FIC2802.PV + FIC2803.PV)"},
    {"name": "agitator_abcd_mean", "group": "Reactor", "mode": "Mode A + B", "formula": "Mean of GD2801A..D-AI.PV"},
    {"name": "agitator_abcd_range", "group": "Reactor", "mode": "Mode A + B", "formula": "Max − Min of GD2801A..D-AI.PV"},
    {"name": "temp_reactor_mean", "group": "Temperature", "mode": "Mode A + B", "formula": "Mean of TI2801B, TI2801D, TI2802, TI2804, TI2805"},
    {"name": "temp_reactor_spread", "group": "Temperature", "mode": "Mode A + B", "formula": "Max − Min of reactor temperatures"},
    {"name": "slurry_to_prodn_ratio", "group": "Filtration", "mode": "Mode A + B", "formula": "FI2815.PV / PRODN-1.PV"},
    {"name": "prodn_std", "group": "Stability", "mode": "Mode A + B", "formula": "Within-hour std dev of PRODN-1.PV"},
    {"name": "low_throughput_flag", "group": "Stability", "mode": "Mode A + B", "formula": "1 if PRODN-1.PV < 15 TPH else 0"},
    {"name": "sa_to_rock_dev_lag1", "group": "Process Lag", "mode": "Mode A + B", "formula": "sa_to_rock_deviation at t − 1h"},
    {"name": "sa_to_rock_dev_lag2", "group": "Process Lag", "mode": "Mode A + B", "formula": "sa_to_rock_deviation at t − 2h"},
    {"name": "acid_to_rock_ratio_lag1", "group": "Process Lag", "mode": "Mode A + B", "formula": "acid_to_rock_ratio at t − 1h"},
    {"name": "acid_to_rock_ratio_roll3", "group": "Process Lag", "mode": "Mode A + B", "formula": "3-hour rolling mean of acid_to_rock_ratio"},
    {"name": "temp_reactor_mean_lag1", "group": "Process Lag", "mode": "Mode A + B", "formula": "temp_reactor_mean at t − 1h"},
    {"name": "LI2802_lag1", "group": "Process Lag", "mode": "Mode A + B", "formula": "LI2802.PV at t − 1h"},
    {"name": "free_acid_lag1", "group": "Target Lag", "mode": "Mode B Only", "formula": "FREE-ACID.PV at t − 1h"},
    {"name": "free_acid_lag2", "group": "Target Lag", "mode": "Mode B Only", "formula": "FREE-ACID.PV at t − 2h"},
    {"name": "free_acid_diff1", "group": "Target Lag", "mode": "Mode B Only", "formula": "free_acid_lag1 − free_acid_lag2"},
    {"name": "hours_since_fa_change", "group": "Target Lag", "mode": "Mode B Only", "formula": "Consecutive hours since lab value changed"},
]


def get_dataset_parameters() -> Dict[str, Any]:
    """Compute live summary stats for every raw PI tag in raw_data.csv."""
    global _PARAMS_CACHE
    if _PARAMS_CACHE is not None:
        return _PARAMS_CACHE

    cols_vals: Dict[str, List[float]] = defaultdict(list)
    total_rows = 0
    if os.path.exists(RAW_DATA_PATH):
        with open(RAW_DATA_PATH, "r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                total_rows += 1
                for item in PARAMETER_CATALOG:
                    tag = item["tag"]
                    raw = (row.get(tag) or "").strip()
                    if not raw:
                        continue
                    try:
                        v = float(raw)
                    except ValueError:
                        continue
                    if math.isfinite(v):
                        cols_vals[tag].append(v)

    params_out: List[Dict[str, Any]] = []
    for item in PARAMETER_CATALOG:
        tag = item["tag"]
        vals = cols_vals.get(tag, [])
        n = len(vals)
        nulls = max(0, total_rows - n)
        if tag == "FREE-ACID.PV":
            status = "Target"
        elif tag in DEAD_TAGS:
            status = "Dropped (Dead)"
        elif tag in CLIP_ZERO_TAGS:
            status = "Active (Clipped ≥0)"
        else:
            status = "Active"

        if n > 0:
            vals_sorted = sorted(vals)
            mid = n // 2
            median = vals_sorted[mid] if n % 2 == 1 else 0.5 * (vals_sorted[mid - 1] + vals_sorted[mid])
            mean = sum(vals) / n
            vmin, vmax = vals_sorted[0], vals_sorted[-1]
        else:
            median = mean = vmin = vmax = None

        params_out.append(
            {
                **item,
                "status": status,
                "count": n,
                "nulls": nulls,
                "min": round(vmin, 4) if vmin is not None else None,
                "median": round(median, 4) if median is not None else None,
                "mean": round(mean, 4) if mean is not None else None,
                "max": round(vmax, 4) if vmax is not None else None,
            }
        )

    metrics = load_json(METRICS_PATH) if os.path.exists(METRICS_PATH) else {}
    _PARAMS_CACHE = {
        "total_1min_rows": total_rows,
        "dataset": metrics.get("dataset", {}),
        "raw_parameters": params_out,
        "engineered_features": ENGINEERED_CATALOG,
    }
    return _PARAMS_CACHE


def load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_predictions() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not os.path.exists(PREDICTIONS_PATH):
        return rows
    with open(PREDICTIONS_PATH, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for r in reader:
            rows.append(
                {
                    "hour": r["hour"],
                    "actual_free_acid": float(r["actual_free_acid"]),
                    "actual_status": r["actual_status"],
                    "pred_persistence": float(r["pred_persistence"]),
                    "pred_ridge250": float(r["pred_ridge250"]),
                    "pred_rf": float(r["pred_rf"]),
                    "pred_best": float(r["pred_best"]),
                    "pred_status_best": r["pred_status_best"],
                    "abs_err_best": float(r["abs_err_best"]),
                }
            )
    return rows


def get_sample_hours() -> List[Dict[str, Any]]:
    """Aggregate raw_data.csv into hourly dicts to provide realistic one-click presets."""
    global _SAMPLE_CACHE
    if _SAMPLE_CACHE is not None:
        return _SAMPLE_CACHE

    if not os.path.exists(RAW_DATA_PATH) or not os.path.exists(ARTIFACT_PATH):
        return []

    artifact = load_json(ARTIFACT_PATH)
    dead_cols = set(artifact.get("dropped_dead_columns", []))
    clip_zero = set(artifact.get("clipped_zero_columns", []))
    target_col = "FREE-ACID.PV"

    buckets: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    with open(RAW_DATA_PATH, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        all_cols = [c for c in (reader.fieldnames or []) if c != "Date" and c not in dead_cols]
        sensor_cols = [c for c in all_cols if c != target_col]
        for row in reader:
            dt_str = (row.get("Date") or "").strip()
            if not dt_str:
                continue
            hr = dt_str[:13] + ":00:00"
            for c in all_cols:
                s = (row.get(c) or "").strip()
                if not s:
                    continue
                try:
                    v = float(s)
                except ValueError:
                    continue
                if math.isnan(v) or math.isinf(v):
                    continue
                if c in clip_zero and v < 0.0:
                    v = 0.0
                buckets[hr][c].append(v)

    hours = sorted(buckets.keys())
    hourly_list: List[Dict[str, Any]] = []
    fa_hist: List[float] = []
    for hr in hours:
        b = buckets[hr]
        fa_vals = b.get(target_col, [])
        if not fa_vals:
            continue
        fa_mean = sum(fa_vals) / len(fa_vals)
        vals_map: Dict[str, Optional[float]] = {}
        for c in sensor_cols:
            vs = b.get(c, [])
            vals_map[c] = round(sum(vs) / len(vs), 4) if vs else None
        prodn_vals = b.get("PRODN-1.PV", [])
        if len(prodn_vals) > 1:
            mu = sum(prodn_vals) / len(prodn_vals)
            prodn_std = math.sqrt(sum((x - mu) ** 2 for x in prodn_vals) / len(prodn_vals))
        else:
            prodn_std = 0.0
        vals_map["prodn_std"] = round(prodn_std, 4)
        vals_map["free_acid_lag1"] = round(fa_hist[-1], 4) if len(fa_hist) >= 1 else round(fa_mean, 4)
        vals_map["free_acid_lag2"] = round(fa_hist[-2], 4) if len(fa_hist) >= 2 else round(fa_mean, 4)

        hourly_list.append(
            {
                "hour": hr,
                "actual_free_acid": round(fa_mean, 4),
                "actual_status": "GOOD" if 1.7 <= fa_mean <= 2.5 else "BAD",
                "values": vals_map,
            }
        )
        fa_hist.append(fa_mean)

    if not hourly_list:
        _SAMPLE_CACHE = []
        return _SAMPLE_CACHE

    # Pick 3 informative presets: latest hour, lowest (GOOD) hour, and highest-acid hour
    latest = hourly_list[-1]
    good_hour = min(hourly_list, key=lambda x: x["actual_free_acid"])
    high_hour = max(hourly_list, key=lambda x: x["actual_free_acid"])

    _SAMPLE_CACHE = [
        {"id": "latest", "label": f"Latest Hour ({latest['hour']})", **latest},
        {"id": "good", "label": f"GOOD Example ({good_hour['hour']})", **good_hour},
        {"id": "high", "label": f"High-Acid Example ({high_hour['hour']})", **high_hour},
    ]
    return _SAMPLE_CACHE


def list_files_meta() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in FILE_CATALOG:
        path = os.path.join(BASE_DIR, item["name"])
        if os.path.exists(path):
            st = os.stat(path)
            size = st.st_size
            mtime = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        else:
            size = 0
            mtime = "Missing"
        out.append(
            {
                **item,
                "exists": os.path.exists(path),
                "size_bytes": size,
                "modified": mtime,
            }
        )
    return out


def classify_free_acid(value: float, low: float = 1.7, high: float = 2.5) -> str:
    return "GOOD" if low <= value <= high else "BAD"


def run_inference(payload: Dict[str, Any]) -> Dict[str, Any]:
    artifact = load_json(ARTIFACT_PATH)
    rule = artifact.get("classification_rule", {"GOOD_LOW": 1.7, "GOOD_HIGH": 2.5})
    low, high = float(rule["GOOD_LOW"]), float(rule["GOOD_HIGH"])
    clip_zero = set(artifact.get("clipped_zero_columns", []))

    features: List[str] = artifact["forecast_features"]
    scaler = artifact["forecast_scaler"]
    medians: List[float] = scaler["medians"]
    means: List[float] = scaler["means"]
    stds: List[float] = scaler["stds"]
    ridge = artifact["forecast_ridge_alpha50"]
    intercept = float(ridge["intercept"])
    coefs: List[float] = ridge["coef"]

    med_map = dict(zip(features, medians))
    raw_inputs_obj = payload.get("inputs", {})
    if not isinstance(raw_inputs_obj, dict):
        raise ValueError("'inputs' must be a JSON object")
    raw_inputs: Dict[str, Any] = raw_inputs_obj

    def get_num(key: str, default: Optional[float] = None) -> Optional[float]:
        val = raw_inputs.get(key)
        if val is None or val == "":
            return default
        try:
            f = float(val)
            if not math.isfinite(f) or abs(f) > MAX_ABS_INPUT_VALUE:
                return default
            if key in clip_zero and f < 0.0:
                f = 0.0
            return f
        except (TypeError, ValueError):
            return default

    # Build feature vector with medians for omitted fields
    feat_values: Dict[str, float] = {}
    for fn in features:
        v = get_num(fn, None)
        if v is not None:
            feat_values[fn] = v

    # Engineer domain ratios from provided/median base sensors
    f2802 = feat_values.get("FIC2802.PV", med_map.get("FIC2802.PV"))
    f2803 = feat_values.get("FIC2803.PV", med_map.get("FIC2803.PV"))
    f2801 = feat_values.get("FI2801.PV", med_map.get("FI2801.PV"))
    rock = feat_values.get("TOTAL-ROCK.PV", med_map.get("TOTAL-ROCK.PV"))
    slurry = feat_values.get("FI2815.PV", med_map.get("FI2815.PV"))
    prodn = feat_values.get("PRODN-1.PV", med_map.get("PRODN-1.PV"))

    if "acid_split_ratio" not in raw_inputs or raw_inputs.get("acid_split_ratio") in (None, ""):
        if f2802 is not None and f2803 is not None and (f2802 + f2803) > 1e-3:
            feat_values["acid_split_ratio"] = f2802 / (f2802 + f2803)
    if "acid_to_rock_ratio" not in raw_inputs or raw_inputs.get("acid_to_rock_ratio") in (None, ""):
        if f2801 is not None and rock is not None and rock > 1.0:
            feat_values["acid_to_rock_ratio"] = f2801 / rock
    if "slurry_to_prodn_ratio" not in raw_inputs or raw_inputs.get("slurry_to_prodn_ratio") in (None, ""):
        if slurry is not None and prodn is not None and prodn > 0.5:
            feat_values["slurry_to_prodn_ratio"] = slurry / prodn
    if "low_throughput_flag" not in raw_inputs or raw_inputs.get("low_throughput_flag") in (None, ""):
        feat_values["low_throughput_flag"] = 1.0 if (prodn is not None and prodn < 15.0) else 0.0

    # Domain features from PAP-02 process sketch:
    # 1) Stoichiometric SA equation: 45-47 T/hr SA per 100 T/hr Rock (midpoint 0.46)
    if "sa_stoich_expected" not in raw_inputs or raw_inputs.get("sa_stoich_expected") in (None, ""):
        if rock is not None:
            feat_values["sa_stoich_expected"] = rock * 0.46
    if "sa_stoich_error" not in raw_inputs or raw_inputs.get("sa_stoich_error") in (None, ""):
        if f2801 is not None and rock is not None:
            feat_values["sa_stoich_error"] = f2801 - (rock * 0.46)
    ratio_val = feat_values.get("acid_to_rock_ratio", med_map.get("acid_to_rock_ratio"))
    if "sa_to_rock_deviation" not in raw_inputs or raw_inputs.get("sa_to_rock_deviation") in (None, ""):
        if ratio_val is not None:
            feat_values["sa_to_rock_deviation"] = ratio_val - 0.46

    # 2) Multi-compartment reactor (A -> B -> C -> D) agitator load & imbalance
    abcd_vals = [
        feat_values.get(k, med_map.get(k))
        for k in ("GD2801A-AI.PV", "GD2801B-AI.PV", "GD2801C-AI.PV", "GD2801D-AI.PV")
    ]
    abcd_vals = [v for v in abcd_vals if v is not None]
    if "agitator_abcd_mean" not in raw_inputs or raw_inputs.get("agitator_abcd_mean") in (None, ""):
        if abcd_vals:
            feat_values["agitator_abcd_mean"] = sum(abcd_vals) / len(abcd_vals)
    if "agitator_abcd_range" not in raw_inputs or raw_inputs.get("agitator_abcd_range") in (None, ""):
        if len(abcd_vals) >= 2:
            feat_values["agitator_abcd_range"] = max(abcd_vals) - min(abcd_vals)

    # 3) Exothermic reactor temperature profile across compartments
    temp_vals = [
        feat_values.get(k, med_map.get(k))
        for k in ("TI2801B.PV", "TI2801D.PV", "TI2802.PV", "TI2804.PV", "TI2805.PV")
    ]
    temp_vals = [v for v in temp_vals if v is not None]
    if "temp_reactor_mean" not in raw_inputs or raw_inputs.get("temp_reactor_mean") in (None, ""):
        if temp_vals:
            feat_values["temp_reactor_mean"] = sum(temp_vals) / len(temp_vals)
    if "temp_reactor_spread" not in raw_inputs or raw_inputs.get("temp_reactor_spread") in (None, ""):
        if len(temp_vals) >= 2:
            feat_values["temp_reactor_spread"] = max(temp_vals) - min(temp_vals)

    lag1 = feat_values.get("free_acid_lag1", med_map.get("free_acid_lag1", 2.75))
    lag2 = feat_values.get("free_acid_lag2", med_map.get("free_acid_lag2", 2.75))
    if "free_acid_diff1" not in raw_inputs or raw_inputs.get("free_acid_diff1") in (None, ""):
        feat_values["free_acid_diff1"] = lag1 - lag2

    # Fill any remaining missing values with training medians
    used_values: List[float] = []
    contributions: List[Dict[str, Any]] = []
    pred_ridge = intercept

    for j, fn in enumerate(features):
        val = feat_values.get(fn, medians[j])
        used_values.append(val)
        z = (val - means[j]) / stds[j] if stds[j] > 1e-12 else 0.0
        z_clipped = max(-3.5, min(3.5, z))
        contrib = coefs[j] * z_clipped
        pred_ridge += contrib
        contributions.append(
            {
                "feature": fn,
                "value": round(val, 4),
                "z_score": round(z_clipped, 3),
                "contribution": round(contrib, 5),
                "is_default": fn not in raw_inputs or raw_inputs.get(fn) in (None, ""),
            }
        )

    # Also compute Persistence and a Blend estimate (consistent with CV results)
    pred_persistence = lag1
    pred_blend = 0.5 * pred_persistence + 0.5 * pred_ridge

    # Top feature impacts by absolute contribution
    top_contribs = sorted(contributions, key=lambda x: abs(x["contribution"]), reverse=True)[:10]

    # Margin to GOOD band [1.7, 2.5]
    def band_info(val: float) -> Dict[str, Any]:
        status = classify_free_acid(val, low, high)
        if val < low:
            reason = f"Below lower spec ({low}) by {round(low - val, 3)}"
        elif val > high:
            reason = f"Above upper spec ({high}) by {round(val - high, 3)}"
        else:
            reason = f"Within target band [{low}, {high}]"
        return {"value": round(val, 4), "status": status, "reason": reason}

    # Stoichiometric SA advisory based on 45-47 T/hr SA per 100 T/hr Rock
    sa_ratio = feat_values.get("acid_to_rock_ratio", med_map.get("acid_to_rock_ratio", 0.46))
    if sa_ratio < 0.45:
        sa_advisory = {"status": "UNDER_DOSED", "ratio": round(sa_ratio, 4), "note": "Below 0.45 SA/Rock band (45 T/hr per 100 T/hr Rock)"}
    elif sa_ratio > 0.47:
        sa_advisory = {"status": "EXCESS_SA", "ratio": round(sa_ratio, 4), "note": "Above 0.47 SA/Rock band (47 T/hr per 100 T/hr Rock) — raises Free Acid"}
    else:
        sa_advisory = {"status": "ON_TARGET", "ratio": round(sa_ratio, 4), "note": "Within 0.45–0.47 stoichiometric SA/Rock band"}

    def get_eng(key: str, digits: int = 4) -> float:
        idx = features.index(key) if key in features else -1
        default_v = medians[idx] if idx >= 0 else 0.0
        return round(feat_values.get(key, default_v), digits)

    return {
        "timestamp": payload.get("hour") or datetime.datetime.now().strftime("%Y-%m-%d %H:00:00"),
        "rule": {"GOOD_LOW": low, "GOOD_HIGH": high},
        "intercept": round(intercept, 4),
        "predictions": {
            "ridge_alpha50": band_info(pred_ridge),
            "persistence_lag1": band_info(pred_persistence),
            "blend_50_50": band_info(pred_blend),
        },
        "primary": band_info(pred_blend),
        "sa_advisory": sa_advisory,
        "engineered": {
            "acid_split_ratio": get_eng("acid_split_ratio"),
            "acid_to_rock_ratio": get_eng("acid_to_rock_ratio"),
            "sa_stoich_expected": get_eng("sa_stoich_expected", 2),
            "sa_stoich_error": get_eng("sa_stoich_error", 3),
            "agitator_abcd_mean": get_eng("agitator_abcd_mean", 2),
            "agitator_abcd_range": get_eng("agitator_abcd_range", 2),
            "temp_reactor_mean": get_eng("temp_reactor_mean", 2),
            "temp_reactor_spread": get_eng("temp_reactor_spread", 2),
            "slurry_to_prodn_ratio": get_eng("slurry_to_prodn_ratio", 2),
            "low_throughput_flag": int(feat_values.get("low_throughput_flag", 0.0)),
            "free_acid_diff1": get_eng("free_acid_diff1"),
        },
        "top_contributions": top_contribs,
    }


# Security settings (zero-dependency hardening)
MAX_BODY_BYTES = 64 * 1024  # 64 KB cap for JSON POST payloads
MAX_ABS_INPUT_VALUE = 1e6
RATE_LIMIT_PREDICT = (60, 10.0)   # 60 requests per 10s per IP
RATE_LIMIT_RETRAIN = (2, 60.0)    # 2 requests per 60s per IP
_RATE_BUCKETS: Dict[str, deque] = defaultdict(deque)
_RATE_LOCK = threading.Lock()
_RETRAIN_LOCK = threading.Lock()
_STATIC_ROOT = os.path.realpath(STATIC_DIR)
_RETRAIN_TOKEN = os.environ.get("RETRAIN_TOKEN", "").strip()


def _check_rate_limit(key: str, max_hits: int, window_sec: float) -> bool:
    """Return True if request is allowed, False if rate limit exceeded."""
    now = time.monotonic()
    with _RATE_LOCK:
        dq = _RATE_BUCKETS[key]
        while dq and (now - dq[0]) > window_sec:
            dq.popleft()
        if len(dq) >= max_hits:
            return False
        dq.append(now)
        return True


class AppHandler(BaseHTTPRequestHandler):
    server_version = "PAP02"
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"[HTTP] {self.address_string()} - {fmt % args}\n")

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'",
        )

    def _origin_allowed(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        port = str(self.server.server_port)
        allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        return origin in allowed

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str, download_name: Optional[str] = None) -> None:
        if not os.path.isfile(path):
            self._send_json({"error": "File not found"}, 404)
            return
        ctype, _ = mimetypes.guess_type(path)
        ctype = ctype or "application/octet-stream"
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-cache")
        self._send_security_headers()
        if download_name:
            safe_name = os.path.basename(download_name).replace('"', "")
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        qs = parse_qs(parsed.query)

        if path == "/api/overview":
            metrics = load_json(METRICS_PATH) if os.path.exists(METRICS_PATH) else {}
            artifact = load_json(ARTIFACT_PATH) if os.path.exists(ARTIFACT_PATH) else {}
            self._send_json(
                {
                    "metrics": metrics,
                    "artifact": artifact,
                    "files": list_files_meta(),
                }
            )
            return

        if path == "/api/predictions":
            preds = load_predictions()
            status_filter = (qs.get("status", [""])[0] or "").upper()
            if status_filter in ("GOOD", "BAD"):
                preds = [p for p in preds if p["actual_status"] == status_filter]
            self._send_json({"count": len(preds), "predictions": preds})
            return

        if path == "/api/sample-hours":
            try:
                samples = get_sample_hours()
                self._send_json({"samples": samples})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/dataset-parameters":
            try:
                self._send_json(get_dataset_parameters())
            except Exception as e:
                traceback.print_exc()
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/files":
            self._send_json({"files": list_files_meta()})
            return

        if path.startswith("/api/file/"):
            fname = path[len("/api/file/"):]
            if fname not in ALLOWED_FILES:
                self._send_json({"error": "File not allowed"}, 403)
                return
            fpath = os.path.join(BASE_DIR, fname)
            if not os.path.isfile(fpath):
                self._send_json({"error": "File missing"}, 404)
                return
            if qs.get("download", ["0"])[0] == "1":
                self._send_file(fpath, download_name=fname)
                return

            meta = ALLOWED_FILES[fname]
            if meta["previewable"] == "binary":
                self._send_json(
                    {
                        "name": fname,
                        "type": "binary",
                        "size_bytes": os.path.getsize(fpath),
                        "message": "Binary Excel workbook (.xlsx). Click Download to open locally.",
                    }
                )
                return

            max_lines = 250 if meta["previewable"] == "csv" else 800
            lines: List[str] = []
            truncated = False
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                for idx, line in enumerate(f):
                    if idx >= max_lines:
                        truncated = True
                        break
                    lines.append(line)
            self._send_json(
                {
                    "name": fname,
                    "type": meta["previewable"],
                    "size_bytes": os.path.getsize(fpath),
                    "truncated": truncated,
                    "max_lines": max_lines,
                    "content": "".join(lines),
                }
            )
            return

        # Serve static frontend
        if path in ("/", "/index.html"):
            self._send_file(os.path.join(STATIC_DIR, "index.html"))
            return
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            if "\x00" in rel or ".." in rel or rel.startswith("/"):
                self._send_json({"error": "Forbidden"}, 403)
                return
            candidate = os.path.realpath(os.path.join(_STATIC_ROOT, rel))
            if not candidate.startswith(_STATIC_ROOT + os.sep):
                self._send_json({"error": "Forbidden"}, 403)
                return
            self._send_file(candidate)
            return

        self._send_json({"error": "Not found"}, 404)

    def do_POST(self) -> None:
        global _SAMPLE_CACHE, _PARAMS_CACHE
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if not self._origin_allowed():
            self._send_json({"error": "Forbidden origin"}, 403)
            return

        try:
            content_len = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json({"error": "Invalid Content-Length"}, 400)
            return
        if content_len < 0 or content_len > MAX_BODY_BYTES:
            self._send_json({"error": "Payload too large"}, 413)
            return

        raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:
            self._send_json({"error": "Invalid JSON body"}, 400)
            return
        if not isinstance(body, dict):
            self._send_json({"error": "JSON body must be an object"}, 400)
            return

        client_ip = self.client_address[0] if self.client_address else "local"

        if path == "/api/predict":
            if not _check_rate_limit(f"predict:{client_ip}", *RATE_LIMIT_PREDICT):
                self._send_json({"error": "Rate limit exceeded. Try again shortly."}, 429)
                return
            try:
                result = run_inference(body)
                self._send_json(result)
            except ValueError as e:
                self._send_json({"error": str(e)}, 400)
            except Exception:
                traceback.print_exc()
                self._send_json({"error": "Prediction failed"}, 500)
            return

        if path == "/api/retrain":
            if _RETRAIN_TOKEN:
                provided = (self.headers.get("X-Retrain-Token") or "").strip()
                if not hmac.compare_digest(provided, _RETRAIN_TOKEN):
                    self._send_json({"error": "Unauthorized"}, 401)
                    return
            if not _check_rate_limit(f"retrain:{client_ip}", *RATE_LIMIT_RETRAIN):
                self._send_json({"error": "Retrain rate limit exceeded."}, 429)
                return
            if not _RETRAIN_LOCK.acquire(blocking=False):
                self._send_json({"error": "A retraining job is already running."}, 409)
                return
            try:
                proc = subprocess.run(
                    [sys.executable, TRAIN_SCRIPT],
                    cwd=BASE_DIR,
                    capture_output=True,
                    text=True,
                    timeout=1800,
                )
                _SAMPLE_CACHE = None
                _PARAMS_CACHE = None
                self._send_json(
                    {
                        "returncode": proc.returncode,
                        "status": "completed" if proc.returncode == 0 else "failed",
                        "metrics": load_json(METRICS_PATH) if proc.returncode == 0 and os.path.exists(METRICS_PATH) else None,
                    },
                    status=200 if proc.returncode == 0 else 500,
                )
            except Exception:
                traceback.print_exc()
                self._send_json({"error": "Retraining failed"}, 500)
            finally:
                _RETRAIN_LOCK.release()
            return

        self._send_json({"error": "Not found"}, 404)


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer(("127.0.0.1", port), AppHandler)
    print(f"Free Acid Prediction Web App running at http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
