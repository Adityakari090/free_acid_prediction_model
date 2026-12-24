#!/usr/bin/env python3
"""
Hourly Free Acid Prediction & GOOD/BAD Classification Pipeline
Dataset: Coromandel International Ltd. Vizag PAP-02 (Sheet2)

Zero external dependencies (pure Python 3 stdlib) so it runs out-of-the-box
in any Python 3 environment. Accepts either the original .xlsx file or the
extracted raw_data.csv.

Classification rule:
    1.7 <= Free Acid <= 2.5  -> "GOOD"
    Free Acid < 1.7 or > 2.5 -> "BAD"
"""

from __future__ import annotations

import csv
import datetime
import json
import math
import os
import random
import re
import statistics
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CSV = os.path.join(BASE_DIR, "PAP2_FREE ACID_DATA(in).csv")
OUT_CLEANED_CSV = os.path.join(BASE_DIR, "cleaned_data.csv")
OUT_PRED_CSV = os.path.join(BASE_DIR, "hourly_predictions.csv")
OUT_MODEL_JSON = os.path.join(BASE_DIR, "model_artifact.json")
OUT_METRICS_JSON = os.path.join(BASE_DIR, "metrics_summary.json")

TARGET_COL = "FREE-ACID.PV"
DEAD_COLS = {"FIC2905A.PV", "GA2901A-AI.PV", "GA2901A-SI.PV"}
CLIP_ZERO_COLS = {"FIC2804.PV", "FIC2805.PV", "GD2801A-AI.PV", "GD2801D-AI.PV", "FIC2902.PV", "FIC2905.PV"}
LOW_FREQ_LAB_COLS = {"FILT-SPG.PV", "SLURRY-SPG.PV", "REACT-SOLIDS.PV"}
REQUIRED_1MIN_COLS = ("FREE-ACID.PV", "PRODN-1.PV", "TOTAL-ROCK.PV", "FI2801.PV")
INTERP_PROBE_COLS = ("PRODN-1.PV", "TOTAL-ROCK.PV", "FI2801.PV", "TI2802.PV", "LI2802.PV")

# Column alias map for PAP2_FREE ACID_DATA(in).csv -> canonical PI tags
PAP2_COL_MAP: Dict[str, str] = {
    "Rock": "TOTAL-ROCK.PV",
    "Sulfuric Acid": "FI2801.PV",
    "Agitator D current": "GD2801D-AI.PV",
    "LLFC Speed": "GA2801-SI.PV",
    "Agitator A current": "GD2801A-AI.PV",
    "LLFC DT": "TDY2806.PV",
    "Return Acid": "FIC2905.PV",
    "Reactor B temp": "TI2801B.PV",
    "Reactor D temp": "TI2801D.PV",
    "Cake wash flow": "FIC2902.PV",
    "Filtrate SPG": "FILT-SPG.PV",
    "Slurry SPG": "SLURRY-SPG.PV",
    "Free acid": "FREE-ACID.PV",
}
TEMP_SANITY_COLS = ("TI2801B.PV", "TI2801D.PV", "TI2802.PV", "TI2804.PV", "TI2805.PV")
SPG_SANITY_COLS = ("FILT-SPG.PV", "SLURRY-SPG.PV")
SYNTH_START_DT = datetime.datetime(2025, 1, 1, 0, 0, 0)

# Cleaning thresholds (steady-state operating envelope)
MIN_VALID_1MIN_PER_HOUR = 15
MIN_PRODN_TPH = 15.0
MIN_ROCK_TPH = 50.0
MIN_SA_TPH = 20.0
INTERP_LIN_RATIO_MAX = 0.08
INTERP_MIN_SENSORS = 3

GOOD_LOW = 1.7
GOOD_HIGH = 2.5

# Populated by load_hourly_dataset() for reporting & metrics_summary.json
LAST_CLEANING_STATS: Dict[str, object] = {}


def _to_float_safe(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    s = s.strip()
    if not s or s.lower() in ("nan", "null", "none", "bad", "comm fail", "i/o timeout", "no data"):
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _lin_ratio(vals: List[float]) -> float:
    """Measure mean(|d2|)/mean(|d1|); exact linear interpolation yields ~0.0."""
    if len(vals) < 10:
        return 1.0
    d1 = [abs(vals[i + 1] - vals[i]) for i in range(len(vals) - 1)]
    d2 = [abs(vals[i + 2] - 2.0 * vals[i + 1] + vals[i]) for i in range(len(vals) - 2)]
    m1 = sum(d1) / len(d1)
    if m1 <= 1e-6:
        return 0.0
    return (sum(d2) / len(d2)) / m1


def classify_free_acid(value: float) -> str:
    return "GOOD" if GOOD_LOW <= value <= GOOD_HIGH else "BAD"


# ---------------------------------------------------------------------------
# Data Loading & Hourly Aggregation
# ---------------------------------------------------------------------------
def extract_xlsx_to_csv(xlsx_path: str, out_csv: str) -> str:
    """Extract Sheet2 data rows (row 6+) from the PAP-02 .xlsx using stdlib."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

    def col_to_idx(ref: str) -> int:
        letters = re.match(r"[A-Z]+", ref).group(0)
        idx = 0
        for ch in letters:
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
        return idx - 1

    def excel_serial_to_iso(s: str) -> str:
        try:
            val = float(s)
            dt = datetime.datetime(1899, 12, 30) + datetime.timedelta(days=val)
            return (dt + datetime.timedelta(microseconds=500000)).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return s

    with zipfile.ZipFile(xlsx_path) as z:
        ss: List[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as f:
                for _, elem in ET.iterparse(f, events=("end",)):
                    if elem.tag == ns + "si":
                        ss.append("".join(t.text or "" for t in elem.iter(ns + "t")))
                        elem.clear()

        def cell_val(c) -> str:
            t = c.attrib.get("t")
            v = c.find(ns + "v")
            if v is None or v.text is None:
                is_el = c.find(ns + "is")
                if is_el is not None:
                    return "".join(x.text or "" for x in is_el.iter(ns + "t"))
                return ""
            return ss[int(v.text)] if t == "s" else v.text

        headers_row1: Dict[int, str] = {}
        n_cols = 35
        with z.open("xl/worksheets/sheet1.xml") as f, open(out_csv, "w", newline="") as out:
            writer = csv.writer(out)
            for _, elem in ET.iterparse(f, events=("end",)):
                if elem.tag == ns + "row":
                    rnum = int(elem.attrib.get("r", 0))
                    if rnum == 1:
                        for c in elem.findall(ns + "c"):
                            headers_row1[col_to_idx(c.attrib["r"])] = cell_val(c)
                    elif rnum == 5:
                        cols = ["Date"]
                        for i in range(1, n_cols):
                            h1 = headers_row1.get(i, "").strip()
                            m = re.search(r"\(([^)]+)\)\s*$", h1)
                            cols.append(m.group(1) if m else (h1 or f"COL_{i}"))
                        writer.writerow(cols)
                    elif rnum >= 6:
                        row = [""] * n_cols
                        has_date = False
                        for c in elem.findall(ns + "c"):
                            ci = col_to_idx(c.attrib["r"])
                            if ci < n_cols:
                                val = cell_val(c)
                                if ci == 0 and val.strip():
                                    val = excel_serial_to_iso(val)
                                    has_date = True
                                row[ci] = val
                        if has_date:
                            writer.writerow(row)
                    elem.clear()
    return out_csv


def load_hourly_dataset(csv_path: str) -> Tuple[List[str], List[Dict[str, Optional[float]]], List[float], List[str]]:
    """
    Load 1-minute CSV, clean null/interpolated/shutdown/missing-lab periods,
    aggregate to hourly rows, and add process residence-time lag features.
    Returns: (hours, feature_dicts, y_mean_list, feature_names)
    """
    global LAST_CLEANING_STATS
    buckets: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    total_1min = 0
    dropped_null_1min = 0

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        raw_fields = list(reader.fieldnames or [])
        has_date_col = "Date" in raw_fields
        col_map = {c: PAP2_COL_MAP.get(c, c) for c in raw_fields if c != "Date"}
        all_cols = [col_map[c] for c in raw_fields if c != "Date" and col_map[c] not in DEAD_COLS]
        sensor_cols = [c for c in all_cols if c != TARGET_COL]
        req_cols = tuple(c for c in REQUIRED_1MIN_COLS if c in all_cols)
        has_prodn = "PRODN-1.PV" in all_cols
        probe_cols = tuple(c for c in INTERP_PROBE_COLS if c in all_cols)
        dropped_outlier_1min = 0

        for row in reader:
            row_idx = total_1min
            if has_date_col:
                dt_str = (row.get("Date") or "").strip()
                if not dt_str:
                    continue
                hr = dt_str[:13] + ":00:00"
            else:
                hr = (SYNTH_START_DT + datetime.timedelta(hours=row_idx // 60)).strftime("%Y-%m-%d %H:%M:%S")
            total_1min += 1

            parsed: Dict[str, Optional[float]] = {}
            for raw_c, canon_c in col_map.items():
                if canon_c in DEAD_COLS:
                    continue
                parsed[canon_c] = _to_float_safe(row.get(raw_c))

            if any(parsed.get(c) is None for c in req_cols):
                dropped_null_1min += 1
                continue

            # Drop corrupted physical sensor spikes (temps outside 40..120 C, SPG outside 1..2)
            bad_outlier = False
            for tc in TEMP_SANITY_COLS:
                tv = parsed.get(tc)
                if tv is not None and not (40.0 <= tv <= 120.0):
                    bad_outlier = True
                    break
            if not bad_outlier:
                for sc in SPG_SANITY_COLS:
                    sv = parsed.get(sc)
                    if sv is not None and not (1.0 <= sv <= 2.0):
                        bad_outlier = True
                        break
            if bad_outlier:
                dropped_outlier_1min += 1
                continue

            for c in all_cols:
                v = parsed.get(c)
                if v is None:
                    continue
                if c in CLIP_ZERO_COLS and v < 0.0:
                    v = 0.0
                buckets[hr][c].append(v)

    hours = sorted(buckets.keys())
    valid_hours: List[str] = []
    valid_dts: List[datetime.datetime] = []
    rows: List[Dict[str, Optional[float]]] = []
    targets: List[float] = []

    dropped_missing_lab = 0
    dropped_interp = 0
    dropped_shutdown = 0
    hrs_since_change = 0.0

    for hr in hours:
        b = buckets[hr]
        fa_vals = b.get(TARGET_COL, [])
        if len(fa_vals) < MIN_VALID_1MIN_PER_HOUR:
            dropped_missing_lab += 1
            continue

        # Remove linearly interpolated PI outage hours (mean|d2|/mean|d1| ~ 0)
        lrs = [_lin_ratio(b[c]) for c in probe_cols if len(b.get(c, [])) >= 10]
        if lrs and sum(1 for x in lrs if x < INTERP_LIN_RATIO_MAX) >= min(INTERP_MIN_SENSORS, len(lrs)):
            dropped_interp += 1
            continue

        prodn_vals = b.get("PRODN-1.PV", [])
        rock_vals = b.get("TOTAL-ROCK.PV", [])
        sa_vals = b.get("FI2801.PV", [])
        prodn_m = (sum(prodn_vals) / len(prodn_vals)) if prodn_vals else 0.0
        rock_m = (sum(rock_vals) / len(rock_vals)) if rock_vals else 0.0
        sa_m = (sum(sa_vals) / len(sa_vals)) if sa_vals else 0.0
        if (has_prodn and prodn_m < MIN_PRODN_TPH) or rock_m < MIN_ROCK_TPH or sa_m < MIN_SA_TPH:
            dropped_shutdown += 1
            continue

        y = sum(fa_vals) / len(fa_vals)
        cur_dt = datetime.datetime.strptime(hr, "%Y-%m-%d %H:%M:%S")
        feat: Dict[str, Optional[float]] = {}
        for c in sensor_cols:
            vals = b.get(c, [])
            feat[c] = (sum(vals) / len(vals)) if vals else None

        # Engineered domain features
        f2802 = feat.get("FIC2802.PV")
        f2803 = feat.get("FIC2803.PV")
        f2801 = feat.get("FI2801.PV")
        rock = feat.get("TOTAL-ROCK.PV")
        slurry = feat.get("FI2815.PV")
        prodn = feat.get("PRODN-1.PV")

        if f2802 is not None and f2803 is not None and (f2802 + f2803) > 1e-3:
            feat["acid_split_ratio"] = f2802 / (f2802 + f2803)
        else:
            feat["acid_split_ratio"] = None

        if f2801 is not None and rock is not None and rock > 1.0:
            feat["acid_to_rock_ratio"] = f2801 / rock
        else:
            feat["acid_to_rock_ratio"] = None

        if slurry is not None and prodn is not None and prodn > 0.5:
            feat["slurry_to_prodn_ratio"] = slurry / prodn
        else:
            feat["slurry_to_prodn_ratio"] = None

        # Domain features from PAP-02 process sketch:
        # 1) Stoichiometric SA equation: 45-47 T/hr SA per 100 T/hr Rock (midpoint 0.46)
        if rock is not None:
            sa_expected = rock * 0.46
            feat["sa_stoich_expected"] = sa_expected
            feat["sa_stoich_error"] = (f2801 - sa_expected) if f2801 is not None else None
        else:
            feat["sa_stoich_expected"] = None
            feat["sa_stoich_error"] = None
        if feat["acid_to_rock_ratio"] is not None:
            feat["sa_to_rock_deviation"] = feat["acid_to_rock_ratio"] - 0.46
        else:
            feat["sa_to_rock_deviation"] = None

        # 2) Multi-compartment reactor (A -> B -> C -> D) agitator load & imbalance
        abcd_vals = [
            v for v in (
                feat.get("GD2801A-AI.PV"),
                feat.get("GD2801B-AI.PV"),
                feat.get("GD2801C-AI.PV"),
                feat.get("GD2801D-AI.PV"),
            )
            if v is not None
        ]
        feat["agitator_abcd_mean"] = (sum(abcd_vals) / len(abcd_vals)) if abcd_vals else None
        feat["agitator_abcd_range"] = (max(abcd_vals) - min(abcd_vals)) if len(abcd_vals) >= 2 else 0.0

        # 3) Exothermic reactor temperature profile across compartments
        temp_vals = [
            v for v in (
                feat.get("TI2801B.PV"),
                feat.get("TI2801D.PV"),
                feat.get("TI2802.PV"),
                feat.get("TI2804.PV"),
                feat.get("TI2805.PV"),
            )
            if v is not None
        ]
        feat["temp_reactor_mean"] = (sum(temp_vals) / len(temp_vals)) if temp_vals else None
        feat["temp_reactor_spread"] = (max(temp_vals) - min(temp_vals)) if len(temp_vals) >= 2 else 0.0

        # Plant slowdown/trip indicator (all cleaned hours are steady-state >= 15 TPH)
        feat["low_throughput_flag"] = 1.0 if (prodn is not None and prodn < 15.0) else 0.0

        # Volatility feature for throughput/rock (captures feed trips within hour)
        if has_prodn:
            feat["prodn_std"] = statistics.pstdev(prodn_vals) if len(prodn_vals) > 1 else 0.0
        else:
            feat["rock_std"] = statistics.pstdev(rock_vals) if len(rock_vals) > 1 else 0.0

        # 4) Process residence-time lag features (only across consecutive <=2h gaps)
        gap1_ok = bool(valid_dts) and ((cur_dt - valid_dts[-1]).total_seconds() <= 7200)
        gap2_ok = len(valid_dts) >= 2 and ((cur_dt - valid_dts[-2]).total_seconds() <= 10800)

        feat["sa_to_rock_dev_lag1"] = rows[-1].get("sa_to_rock_deviation") if gap1_ok else None
        feat["sa_to_rock_dev_lag2"] = rows[-2].get("sa_to_rock_deviation") if gap2_ok else None
        feat["acid_to_rock_ratio_lag1"] = rows[-1].get("acid_to_rock_ratio") if gap1_ok else None
        roll_vals = [v for v in (
            feat.get("acid_to_rock_ratio"),
            feat["acid_to_rock_ratio_lag1"],
            rows[-2].get("acid_to_rock_ratio") if gap2_ok else None,
        ) if v is not None]
        feat["acid_to_rock_ratio_roll3"] = (sum(roll_vals) / len(roll_vals)) if roll_vals else None
        feat["temp_reactor_mean_lag1"] = rows[-1].get("temp_reactor_mean") if gap1_ok else None
        if "LI2802.PV" in all_cols:
            feat["LI2802_lag1"] = rows[-1].get("LI2802.PV") if gap1_ok else None

        # 5) Target lab lag & staleness features (for Mode B forecasting)
        if gap1_ok and targets:
            if abs(targets[-1] - (targets[-2] if len(targets) >= 2 else targets[-1])) <= 0.005:
                hrs_since_change += 1.0
            else:
                hrs_since_change = 1.0
        else:
            hrs_since_change = 0.0
        feat["hours_since_fa_change"] = hrs_since_change
        feat["free_acid_lag1"] = targets[-1] if (gap1_ok and len(targets) >= 1) else None
        feat["free_acid_lag2"] = targets[-2] if (gap2_ok and len(targets) >= 2) else None
        feat["free_acid_diff1"] = (
            (targets[-1] - targets[-2]) if (gap1_ok and gap2_ok and len(targets) >= 2) else 0.0
        )

        valid_hours.append(hr)
        valid_dts.append(cur_dt)
        rows.append(feat)
        targets.append(y)

    LAST_CLEANING_STATS = {
        "source_file": os.path.basename(csv_path),
        "timestamp_mode": "explicit_date" if has_date_col else "sequential_60rows_per_hour (indexed from 2025-01-01)",
        "raw_1min_rows": total_1min,
        "dropped_null_1min_rows": dropped_null_1min,
        "dropped_outlier_1min_rows": dropped_outlier_1min,
        "kept_1min_rows": total_1min - dropped_null_1min - dropped_outlier_1min,
        "raw_hours": len(hours),
        "dropped_missing_lab_hours": dropped_missing_lab,
        "dropped_interpolated_hours": dropped_interp,
        "dropped_shutdown_hours": dropped_shutdown,
        "cleaned_hours": len(valid_hours),
        "filters": {
            "min_valid_1min_per_hour": MIN_VALID_1MIN_PER_HOUR,
            "min_prodn_tph": MIN_PRODN_TPH if has_prodn else 0.0,
            "min_rock_tph": MIN_ROCK_TPH,
            "min_sa_tph": MIN_SA_TPH,
            "interp_lin_ratio_max": INTERP_LIN_RATIO_MAX,
        },
    }

    feature_names = list(rows[0].keys())
    return valid_hours, rows, targets, feature_names


# ---------------------------------------------------------------------------
# Preprocessing (fit strictly on training fold to avoid leakage)
# ---------------------------------------------------------------------------
class StandardScalerImputer:
    def __init__(self) -> None:
        self.medians: List[float] = []
        self.means: List[float] = []
        self.stds: List[float] = []

    def fit(self, X_raw: List[List[Optional[float]]]) -> "StandardScalerImputer":
        n_feat = len(X_raw[0])
        self.medians = []
        self.means = []
        self.stds = []
        for j in range(n_feat):
            col = [r[j] for r in X_raw if r[j] is not None]
            med = statistics.median(col) if col else 0.0
            self.medians.append(med)
            filled = [r[j] if r[j] is not None else med for r in X_raw]
            mu = sum(filled) / len(filled)
            var = sum((x - mu) ** 2 for x in filled) / max(len(filled), 1)
            sd = math.sqrt(var) if var > 1e-12 else 1.0
            self.means.append(mu)
            self.stds.append(sd)
        return self

    def transform(self, X_raw: List[List[Optional[float]]], clip_z: float = 3.5) -> List[List[float]]:
        out = []
        for r in X_raw:
            row = []
            for j in range(len(self.medians)):
                z = ((r[j] if r[j] is not None else self.medians[j]) - self.means[j]) / self.stds[j]
                if clip_z > 0:
                    z = max(-clip_z, min(clip_z, z))
                row.append(z)
            out.append(row)
        return out


# ---------------------------------------------------------------------------
# Pure-Python Models
# ---------------------------------------------------------------------------
def solve_linear_system(A: List[List[float]], b: List[float]) -> List[float]:
    """Gaussian elimination with partial pivoting."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[pivot][col]) < 1e-12:
            continue
        M[col], M[pivot] = M[pivot], M[col]
        div = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= div
        for r in range(n):
            if r != col and abs(M[r][col]) > 1e-15:
                factor = M[r][col]
                for j in range(col, n + 1):
                    M[r][j] -= factor * M[col][j]
    return [M[i][n] for i in range(n)]


class RidgeRegressor:
    def __init__(self, alpha: float = 10.0) -> None:
        self.alpha = alpha
        self.intercept: float = 0.0
        self.coef: List[float] = []

    def fit(self, X: List[List[float]], y: List[float]) -> "RidgeRegressor":
        n = len(X)
        d = len(X[0])
        self.intercept = sum(y) / n
        yc = [yi - self.intercept for yi in y]

        # X^T X + alpha * I
        A = [[0.0] * d for _ in range(d)]
        b = [0.0] * d
        for i in range(n):
            xi = X[i]
            yi = yc[i]
            for j in range(d):
                b[j] += xi[j] * yi
                xij = xi[j]
                if xij != 0.0:
                    row_j = A[j]
                    for k in range(j, d):
                        row_j[k] += xij * xi[k]
        for j in range(d):
            A[j][j] += self.alpha
            for k in range(j):
                A[j][k] = A[k][j]
        self.coef = solve_linear_system(A, b)
        return self

    def predict(self, X: List[List[float]]) -> List[float]:
        return [
            self.intercept + sum(c * v for c, v in zip(self.coef, row))
            for row in X
        ]


class RegTreeNode:
    __slots__ = ("feat", "thresh", "left", "right", "value")

    def __init__(self, value: float, feat: int = -1, thresh: float = 0.0,
                 left: Optional["RegTreeNode"] = None, right: Optional["RegTreeNode"] = None):
        self.value = value
        self.feat = feat
        self.thresh = thresh
        self.left = left
        self.right = right


def _mse_sum(ys: List[float]) -> float:
    n = len(ys)
    if n == 0:
        return 0.0
    mu = sum(ys) / n
    return sum((y - mu) ** 2 for y in ys)


class RandomForestRegressor:
    """Lightweight pure-Python Random Forest Regressor for small tabular datasets."""

    def __init__(self, n_estimators: int = 80, max_depth: int = 4, min_samples_leaf: int = 3,
                 max_features_ratio: float = 0.45, seed: int = 42) -> None:
        self.n_estimators = n_estimators
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.max_features_ratio = max_features_ratio
        self.seed = seed
        self.trees: List[RegTreeNode] = []
        self.importances: List[float] = []

    def _build(self, X: List[List[float]], y: List[float], idxs: List[int],
               depth: int, rng: random.Random, n_feat: int, k_feat: int) -> RegTreeNode:
        ys = [y[i] for i in idxs]
        node_val = sum(ys) / len(ys)
        if depth >= self.max_depth or len(idxs) < 2 * self.min_samples_leaf:
            return RegTreeNode(node_val)

        parent_sse = _mse_sum(ys)
        if parent_sse < 1e-10:
            return RegTreeNode(node_val)

        best_gain = 0.0
        best_feat = -1
        best_thresh = 0.0
        best_left: List[int] = []
        best_right: List[int] = []

        cand_feats = rng.sample(range(n_feat), k_feat)
        for f in cand_feats:
            vals = sorted(set(X[i][f] for i in idxs))
            if len(vals) <= 1:
                continue
            # Sample up to 12 candidate thresholds for speed
            if len(vals) > 13:
                step = (len(vals) - 1) / 12.0
                thresholds = [(vals[int(k * step)] + vals[int(k * step) + 1]) * 0.5 for k in range(12)]
            else:
                thresholds = [(vals[k] + vals[k + 1]) * 0.5 for k in range(len(vals) - 1)]

            for th in thresholds:
                left = [i for i in idxs if X[i][f] <= th]
                right = [i for i in idxs if X[i][f] > th]
                if len(left) < self.min_samples_leaf or len(right) < self.min_samples_leaf:
                    continue
                gain = parent_sse - (_mse_sum([y[i] for i in left]) + _mse_sum([y[i] for i in right]))
                if gain > best_gain:
                    best_gain = gain
                    best_feat = f
                    best_thresh = th
                    best_left = left
                    best_right = right

        if best_feat == -1:
            return RegTreeNode(node_val)

        self.importances[best_feat] += best_gain
        return RegTreeNode(
            value=node_val,
            feat=best_feat,
            thresh=best_thresh,
            left=self._build(X, y, best_left, depth + 1, rng, n_feat, k_feat),
            right=self._build(X, y, best_right, depth + 1, rng, n_feat, k_feat),
        )

    def fit(self, X: List[List[float]], y: List[float]) -> "RandomForestRegressor":
        rng = random.Random(self.seed)
        n = len(X)
        n_feat = len(X[0])
        k_feat = max(2, int(round(n_feat * self.max_features_ratio)))
        self.trees = []
        self.importances = [0.0] * n_feat
        for _ in range(self.n_estimators):
            boot = [rng.randrange(n) for _ in range(n)]
            self.trees.append(self._build(X, y, boot, 0, rng, n_feat, k_feat))
        tot = sum(self.importances) or 1.0
        self.importances = [v / tot for v in self.importances]
        return self

    def _pred_one(self, node: RegTreeNode, x: List[float]) -> float:
        while node.feat != -1:
            node = node.left if x[node.feat] <= node.thresh else node.right
        return node.value

    def predict(self, X: List[List[float]]) -> List[float]:
        return [
            sum(self._pred_one(t, x) for t in self.trees) / len(self.trees)
            for x in X
        ]


class ElasticNetRegressor:
    """Coordinate-descent ElasticNet (L1 + L2 regularized linear regression)."""

    def __init__(self, alpha: float = 0.05, l1_ratio: float = 0.5, max_iter: int = 120) -> None:
        self.alpha = alpha
        self.l1_ratio = l1_ratio
        self.max_iter = max_iter
        self.intercept: float = 0.0
        self.coef: List[float] = []

    def fit(self, X: List[List[float]], y: List[float]) -> "ElasticNetRegressor":
        n = len(X)
        d = len(X[0])
        self.intercept = sum(y) / n
        yc = [yi - self.intercept for yi in y]
        w = [0.0] * d
        l1 = self.alpha * self.l1_ratio * n
        l2 = self.alpha * (1.0 - self.l1_ratio) * n
        col_sq = [sum(X[i][j] * X[i][j] for i in range(n)) for j in range(d)]
        # Maintain residual r = yc - X w
        r = yc[:]
        for _ in range(self.max_iter):
            max_delta = 0.0
            for j in range(d):
                denom = col_sq[j] + l2
                if denom < 1e-12:
                    continue
                old_wj = w[j]
                rho = 0.0
                for i in range(n):
                    xij = X[i][j]
                    if xij != 0.0:
                        rho += xij * (r[i] + xij * old_wj)
                if rho > l1:
                    new_wj = (rho - l1) / denom
                elif rho < -l1:
                    new_wj = (rho + l1) / denom
                else:
                    new_wj = 0.0
                diff = new_wj - old_wj
                if diff != 0.0:
                    w[j] = new_wj
                    for i in range(n):
                        xij = X[i][j]
                        if xij != 0.0:
                            r[i] -= xij * diff
                    if abs(diff) > max_delta:
                        max_delta = abs(diff)
            if max_delta < 1e-5:
                break
        self.coef = w
        return self

    def predict(self, X: List[List[float]]) -> List[float]:
        return [self.intercept + sum(c * v for c, v in zip(self.coef, row)) for row in X]


class KNNRegressor:
    """Inverse-distance-weighted k-Nearest Neighbors regressor."""

    def __init__(self, k: int = 9) -> None:
        self.k = k
        self.X_tr: List[List[float]] = []
        self.y_tr: List[float] = []

    def fit(self, X: List[List[float]], y: List[float]) -> "KNNRegressor":
        self.X_tr = X
        self.y_tr = y
        return self

    def predict(self, X: List[List[float]]) -> List[float]:
        out: List[float] = []
        k = min(self.k, len(self.X_tr))
        for q in X:
            dists = []
            for xi, yi in zip(self.X_tr, self.y_tr):
                d2 = sum((a - b) ** 2 for a, b in zip(q, xi))
                dists.append((d2, yi))
            dists.sort(key=lambda t: t[0])
            num = 0.0
            den = 0.0
            for d2, yi in dists[:k]:
                w = 1.0 / (math.sqrt(d2) + 1e-4)
                num += w * yi
                den += w
            out.append(num / den if den > 0 else sum(self.y_tr) / len(self.y_tr))
        return out


class KernelRidgeRBF:
    """RBF Kernel Ridge Regression (smooth nonlinear kernel method)."""

    def __init__(self, alpha: float = 1.5, gamma: Optional[float] = None) -> None:
        self.alpha = alpha
        self.gamma = gamma
        self.g: float = 0.03
        self.y_mean: float = 0.0
        self.X_tr: List[List[float]] = []
        self.dual_coef: List[float] = []

    def fit(self, X: List[List[float]], y: List[float]) -> "KernelRidgeRBF":
        n = len(X)
        # Keep pure-Python O(n^3) kernel solve fast on large datasets via even stride subsampling
        max_krr = 320
        if n > max_krr:
            idxs = [int(i * (n - 1) / (max_krr - 1)) for i in range(max_krr)]
            X = [X[i] for i in idxs]
            y = [y[i] for i in idxs]
            n = len(X)
        d = len(X[0])
        self.X_tr = X
        self.y_mean = sum(y) / n
        yc = [yi - self.y_mean for yi in y]
        self.g = self.gamma if self.gamma is not None else (1.0 / max(1, d))
        K = [[0.0] * n for _ in range(n)]
        for i in range(n):
            xi = X[i]
            K[i][i] = 1.0 + self.alpha
            for j in range(i + 1, n):
                xj = X[j]
                d2 = sum((a - b) ** 2 for a, b in zip(xi, xj))
                v = math.exp(-self.g * d2)
                K[i][j] = v
                K[j][i] = v
        self.dual_coef = solve_linear_system(K, yc)
        return self

    def predict(self, X: List[List[float]]) -> List[float]:
        out: List[float] = []
        g = self.g
        for q in X:
            s = self.y_mean
            for xi, a in zip(self.X_tr, self.dual_coef):
                d2 = sum((u - v) ** 2 for u, v in zip(q, xi))
                s += a * math.exp(-g * d2)
            out.append(s)
        return out


class ExtraTreesRegressor:
    """Extremely Randomized Trees (random split thresholds, low variance)."""

    def __init__(self, n_estimators: int = 50, max_depth: int = 5, min_samples_leaf: int = 3,
                 max_features_ratio: float = 0.45, seed: int = 101) -> None:
        self.n_estimators = n_estimators
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.max_features_ratio = max_features_ratio
        self.seed = seed
        self.trees: List[RegTreeNode] = []

    def _build(self, X: List[List[float]], y: List[float], idxs: List[int],
               depth: int, rng: random.Random, n_feat: int, k_feat: int) -> RegTreeNode:
        ys = [y[i] for i in idxs]
        node_val = sum(ys) / len(ys)
        if depth >= self.max_depth or len(idxs) < 2 * self.min_samples_leaf:
            return RegTreeNode(node_val)
        parent_sse = _mse_sum(ys)
        if parent_sse < 1e-10:
            return RegTreeNode(node_val)
        best_gain = 0.0
        best_feat = -1
        best_thresh = 0.0
        best_left: List[int] = []
        best_right: List[int] = []
        for f in rng.sample(range(n_feat), k_feat):
            fvals = [X[i][f] for i in idxs]
            lo, hi = min(fvals), max(fvals)
            if hi - lo < 1e-12:
                continue
            th = rng.uniform(lo, hi)
            left = [i for i in idxs if X[i][f] <= th]
            right = [i for i in idxs if X[i][f] > th]
            if len(left) < self.min_samples_leaf or len(right) < self.min_samples_leaf:
                continue
            gain = parent_sse - (_mse_sum([y[i] for i in left]) + _mse_sum([y[i] for i in right]))
            if gain > best_gain:
                best_gain = gain
                best_feat = f
                best_thresh = th
                best_left = left
                best_right = right
        if best_feat == -1:
            return RegTreeNode(node_val)
        return RegTreeNode(
            value=node_val, feat=best_feat, thresh=best_thresh,
            left=self._build(X, y, best_left, depth + 1, rng, n_feat, k_feat),
            right=self._build(X, y, best_right, depth + 1, rng, n_feat, k_feat),
        )

    def fit(self, X: List[List[float]], y: List[float]) -> "ExtraTreesRegressor":
        rng = random.Random(self.seed)
        n = len(X)
        n_feat = len(X[0])
        k_feat = max(2, int(round(n_feat * self.max_features_ratio)))
        all_idx = list(range(n))
        self.trees = [self._build(X, y, all_idx, 0, rng, n_feat, k_feat) for _ in range(self.n_estimators)]
        return self

    def _pred_one(self, node: RegTreeNode, x: List[float]) -> float:
        while node.feat != -1:
            node = node.left if x[node.feat] <= node.thresh else node.right
        return node.value

    def predict(self, X: List[List[float]]) -> List[float]:
        return [sum(self._pred_one(t, x) for t in self.trees) / len(self.trees) for x in X]


class GradientBoostingRegressor:
    """Sequential Gradient Boosted Regression Trees."""

    def __init__(self, n_estimators: int = 40, learning_rate: float = 0.1,
                 max_depth: int = 2, min_samples_leaf: int = 5,
                 max_features_ratio: float = 0.5, seed: int = 202) -> None:
        self.n_estimators = n_estimators
        self.learning_rate = learning_rate
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.max_features_ratio = max_features_ratio
        self.seed = seed
        self.init_val: float = 0.0
        self.trees: List[RegTreeNode] = []

    def _build(self, X: List[List[float]], r: List[float], idxs: List[int],
               depth: int, rng: random.Random, n_feat: int, k_feat: int) -> RegTreeNode:
        rs = [r[i] for i in idxs]
        node_val = sum(rs) / len(rs)
        if depth >= self.max_depth or len(idxs) < 2 * self.min_samples_leaf:
            return RegTreeNode(node_val)
        parent_sse = _mse_sum(rs)
        if parent_sse < 1e-10:
            return RegTreeNode(node_val)
        best_gain = 0.0
        best_feat = -1
        best_thresh = 0.0
        best_left: List[int] = []
        best_right: List[int] = []
        for f in rng.sample(range(n_feat), k_feat):
            vals = sorted(set(X[i][f] for i in idxs))
            if len(vals) <= 1:
                continue
            if len(vals) > 9:
                step = (len(vals) - 1) / 8.0
                thresholds = [(vals[int(k * step)] + vals[int(k * step) + 1]) * 0.5 for k in range(8)]
            else:
                thresholds = [(vals[k] + vals[k + 1]) * 0.5 for k in range(len(vals) - 1)]
            for th in thresholds:
                left = [i for i in idxs if X[i][f] <= th]
                right = [i for i in idxs if X[i][f] > th]
                if len(left) < self.min_samples_leaf or len(right) < self.min_samples_leaf:
                    continue
                gain = parent_sse - (_mse_sum([r[i] for i in left]) + _mse_sum([r[i] for i in right]))
                if gain > best_gain:
                    best_gain = gain
                    best_feat = f
                    best_thresh = th
                    best_left = left
                    best_right = right
        if best_feat == -1:
            return RegTreeNode(node_val)
        return RegTreeNode(
            value=node_val, feat=best_feat, thresh=best_thresh,
            left=self._build(X, r, best_left, depth + 1, rng, n_feat, k_feat),
            right=self._build(X, r, best_right, depth + 1, rng, n_feat, k_feat),
        )

    def fit(self, X: List[List[float]], y: List[float]) -> "GradientBoostingRegressor":
        rng = random.Random(self.seed)
        n = len(X)
        n_feat = len(X[0])
        k_feat = max(3, int(round(n_feat * self.max_features_ratio)))
        self.init_val = sum(y) / n
        preds = [self.init_val] * n
        all_idx = list(range(n))
        self.trees = []
        for _ in range(self.n_estimators):
            resid = [y[i] - preds[i] for i in range(n)]
            tree = self._build(X, resid, all_idx, 0, rng, n_feat, k_feat)
            self.trees.append(tree)
            for i in range(n):
                preds[i] += self.learning_rate * self._pred_one(tree, X[i])
        return self

    def _pred_one(self, node: RegTreeNode, x: List[float]) -> float:
        while node.feat != -1:
            node = node.left if x[node.feat] <= node.thresh else node.right
        return node.value

    def predict(self, X: List[List[float]]) -> List[float]:
        out: List[float] = []
        for x in X:
            v = self.init_val
            for t in self.trees:
                v += self.learning_rate * self._pred_one(t, x)
            out.append(v)
        return out


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def regression_metrics(y_true: List[float], y_pred: List[float]) -> Dict[str, float]:
    n = len(y_true)
    mae = sum(abs(a - b) for a, b in zip(y_true, y_pred)) / n
    mse = sum((a - b) ** 2 for a, b in zip(y_true, y_pred)) / n
    rmse = math.sqrt(mse)
    mu = sum(y_true) / n
    ss_tot = sum((a - mu) ** 2 for a in y_true)
    r2 = 1.0 - (mse * n / ss_tot) if ss_tot > 1e-12 else 0.0
    return {"MAE": mae, "RMSE": rmse, "R2": r2}


def classification_metrics(y_true: List[float], y_pred: List[float]) -> Dict[str, object]:
    tp = fp = tn = fn = 0
    for a, p in zip(y_true, y_pred):
        ta = classify_free_acid(a) == "GOOD"
        pa = classify_free_acid(p) == "GOOD"
        if ta and pa:
            tp += 1
        elif not ta and pa:
            fp += 1
        elif not ta and not pa:
            tn += 1
        else:
            fn += 1
    n = tp + fp + tn + fn
    acc = (tp + tn) / n if n else 0.0
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    return {
        "Accuracy": acc,
        "GOOD_Precision": prec,
        "GOOD_Recall": rec,
        "GOOD_F1": f1,
        "TP_GOOD": tp,
        "FP_GOOD": fp,
        "TN_BAD": tn,
        "FN_GOOD": fn,
    }


def evaluate_time_series(
    hours: List[str],
    X_raw: List[List[Optional[float]]],
    y: List[float],
    feature_names: List[str],
    mode_name: str,
    start_train_size: int = 36,
    step_size: int = 12,
    include_residual: bool = False,
) -> Tuple[Dict[str, Dict[str, object]], List[Dict[str, object]]]:
    """
    Expanding-window chronological evaluation (no random-split leakage).
    Predicts in blocks of `step_size` hours, always training strictly on past hours.
    """
    n = len(y)
    oof_idx: List[int] = []
    preds_map: Dict[str, List[float]] = {
        "Persistence_Lag1": [],
        "Ridge_alpha100": [],
        "Ridge_alpha250": [],
        "ElasticNet": [],
        "KNN_Weighted_k9": [],
        "KernelRidge_RBF": [],
        "ExtraTrees": [],
        "GradientBoosting": [],
        "RandomForest": [],
    }
    if include_residual:
        preds_map["Residual_Ridge_a250"] = []
        preds_map["Residual_RF"] = []
        preds_map["Residual_ExtraTrees"] = []
        preds_map["Residual_GBR"] = []
        preds_map["Blend_Pers_ResRF"] = []
        preds_map["Stacking_Ensemble"] = []

    for train_end in range(start_train_size, n, step_size):
        test_end = min(train_end + step_size, n)
        X_tr_raw, y_tr = X_raw[:train_end], y[:train_end]
        X_te_raw = X_raw[train_end:test_end]

        scaler = StandardScalerImputer().fit(X_tr_raw)
        X_tr = scaler.transform(X_tr_raw, clip_z=3.5)
        X_te = scaler.transform(X_te_raw, clip_z=3.5)

        # 1. Persistence baseline (previous hour actual)
        p_pers = [y[i - 1] for i in range(train_end, test_end)]

        # 2. Regularized linear models
        p_r100 = RidgeRegressor(alpha=100.0).fit(X_tr, y_tr).predict(X_te)
        p_r250 = RidgeRegressor(alpha=250.0).fit(X_tr, y_tr).predict(X_te)
        p_enet = ElasticNetRegressor(alpha=0.05, l1_ratio=0.5).fit(X_tr, y_tr).predict(X_te)

        # 3. Distance & Kernel models
        p_knn = KNNRegressor(k=9).fit(X_tr, y_tr).predict(X_te)
        p_krr = KernelRidgeRBF(alpha=1.5).fit(X_tr, y_tr).predict(X_te)

        # 4. Tree ensemble models
        et = ExtraTreesRegressor(n_estimators=50, max_depth=5, min_samples_leaf=3, seed=101)
        p_et = et.fit(X_tr, y_tr).predict(X_te)
        gbr = GradientBoostingRegressor(n_estimators=40, learning_rate=0.1, max_depth=2, min_samples_leaf=5, seed=202)
        p_gbr = gbr.fit(X_tr, y_tr).predict(X_te)
        rf = RandomForestRegressor(n_estimators=80, max_depth=4, min_samples_leaf=3, seed=42)
        p_rf = rf.fit(X_tr, y_tr).predict(X_te)

        oof_idx.extend(range(train_end, test_end))
        preds_map["Persistence_Lag1"].extend(p_pers)
        preds_map["Ridge_alpha100"].extend(p_r100)
        preds_map["Ridge_alpha250"].extend(p_r250)
        preds_map["ElasticNet"].extend(p_enet)
        preds_map["KNN_Weighted_k9"].extend(p_knn)
        preds_map["KernelRidge_RBF"].extend(p_krr)
        preds_map["ExtraTrees"].extend(p_et)
        preds_map["GradientBoosting"].extend(p_gbr)
        preds_map["RandomForest"].extend(p_rf)

        if include_residual:
            # Delta target: y_t - y_{t-1}, trained on indices 1..train_end-1
            X_tr_d = X_tr[1:]
            dy_tr = [y_tr[i] - y_tr[i - 1] for i in range(1, train_end)]

            dy_r = RidgeRegressor(alpha=250.0).fit(X_tr_d, dy_tr).predict(X_te)
            p_res_r = [y[train_end + k - 1] + dy_r[k] for k in range(test_end - train_end)]

            rf_d = RandomForestRegressor(n_estimators=80, max_depth=3, min_samples_leaf=4, seed=42)
            dy_rf = rf_d.fit(X_tr_d, dy_tr).predict(X_te)
            p_res_rf = [y[train_end + k - 1] + dy_rf[k] for k in range(test_end - train_end)]

            et_d = ExtraTreesRegressor(n_estimators=50, max_depth=4, min_samples_leaf=4, seed=101)
            dy_et = et_d.fit(X_tr_d, dy_tr).predict(X_te)
            p_res_et = [y[train_end + k - 1] + dy_et[k] for k in range(test_end - train_end)]

            gbr_d = GradientBoostingRegressor(n_estimators=35, learning_rate=0.08, max_depth=2, min_samples_leaf=5, seed=202)
            dy_gbr = gbr_d.fit(X_tr_d, dy_tr).predict(X_te)
            p_res_gbr = [y[train_end + k - 1] + dy_gbr[k] for k in range(test_end - train_end)]

            p_blend = [0.5 * p_pers[k] + 0.5 * p_res_rf[k] for k in range(test_end - train_end)]
            p_stack = [
                (p_res_r[k] + p_res_rf[k] + p_res_et[k] + p_res_gbr[k]) * 0.25
                for k in range(test_end - train_end)
            ]
            preds_map["Residual_Ridge_a250"].extend(p_res_r)
            preds_map["Residual_RF"].extend(p_res_rf)
            preds_map["Residual_ExtraTrees"].extend(p_res_et)
            preds_map["Residual_GBR"].extend(p_res_gbr)
            preds_map["Blend_Pers_ResRF"].extend(p_blend)
            preds_map["Stacking_Ensemble"].extend(p_stack)

    y_oof = [y[i] for i in oof_idx]
    results: Dict[str, Dict[str, object]] = {}
    print(f"\n=== {mode_name} (Chronological Expanding-Window CV: {len(y_oof)} test hours) ===")
    print(f"{'Model':22s} | {'MAE':>6s} | {'RMSE':>6s} | {'R2':>7s} | {'Acc':>6s} | {'GOOD_F1':>7s} | {'TP/FP/TN/FN':>12s}")
    print("-" * 82)
    for name, yp in preds_map.items():
        rm = regression_metrics(y_oof, yp)
        cm = classification_metrics(y_oof, yp)
        results[name] = {**rm, **cm}
        print(
            f"{name:22s} | {rm['MAE']:6.4f} | {rm['RMSE']:6.4f} | {rm['R2']:7.4f} | "
            f"{cm['Accuracy']:6.3f} | {cm['GOOD_F1']:7.3f} | "
            f"{cm['TP_GOOD']}/{cm['FP_GOOD']}/{cm['TN_BAD']}/{cm['FN_GOOD']}"
        )

    best_col = min(results.items(), key=lambda kv: kv[1]["RMSE"])[0]
    print(f"  -> Best model by RMSE: {best_col} (RMSE={results[best_col]['RMSE']:.4f}, R2={results[best_col]['R2']:.4f})")
    records = []
    for k, i in enumerate(oof_idx):
        p_best = preds_map[best_col][k]
        rec = {
            "hour": hours[i],
            "actual_free_acid": round(y[i], 4),
            "actual_status": classify_free_acid(y[i]),
            "pred_persistence": round(preds_map["Persistence_Lag1"][k], 4),
            "pred_ridge250": round(preds_map["Ridge_alpha250"][k], 4),
            "pred_rf": round(preds_map["RandomForest"][k], 4),
            "pred_best": round(p_best, 4),
            "pred_status_best": classify_free_acid(p_best),
            "abs_err_best": round(abs(y[i] - p_best), 4),
        }
        records.append(rec)
    return results, records


def main() -> None:
    csv_path = DEFAULT_CSV
    if len(sys.argv) > 1:
        inp = sys.argv[1]
        if inp.lower().endswith(".xlsx"):
            csv_path = os.path.join(BASE_DIR, "raw_data.csv")
            print(f"Extracting {inp} -> {csv_path} ...")
            extract_xlsx_to_csv(inp, csv_path)
        else:
            csv_path = inp

    # Count raw 1-minute data rows dynamically (excluding CSV header)
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows_1min = max(0, sum(1 for line in f if line.strip()) - 1)

    hours, rows, y, all_features = load_hourly_dataset(csv_path)
    cs = LAST_CLEANING_STATS
    print(f"Loaded {rows_1min} 1-min rows (dropped {cs.get('dropped_null_1min_rows', 0)} null rows -> {cs.get('kept_1min_rows', rows_1min)} kept)")
    print(
        f"Hourly cleaning: {cs.get('raw_hours', len(hours))} raw -> dropped "
        f"{cs.get('dropped_missing_lab_hours', 0)} missing-lab, "
        f"{cs.get('dropped_interpolated_hours', 0)} interpolated, "
        f"{cs.get('dropped_shutdown_hours', 0)} shutdown/low-load "
        f"-> {len(hours)} clean steady-state hours: {hours[0]} to {hours[-1]}"
    )
    n_good = sum(1 for v in y if classify_free_acid(v) == "GOOD")
    n_low = sum(1 for v in y if v < 1.7)
    n_high = sum(1 for v in y if v > 2.5)
    print(f"Target FREE-ACID.PV: min={min(y):.3f}, max={max(y):.3f}, mean={statistics.mean(y):.3f}")
    print(f"Class balance (GOOD=[1.7,2.5]): GOOD={n_good} ({100*n_good/len(y):.1f}%), BAD={len(y)-n_good} ({100*(len(y)-n_good)/len(y):.1f}%)")
    print(f"Values < 1.7: {n_low}, Values > 2.5: {n_high}")

    # Save cleaned hourly dataset for inspection & download
    with open(OUT_CLEANED_CSV, "w", newline="") as f:
        fieldnames = ["hour", TARGET_COL, "status"] + all_features
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for hr, feat, yi in zip(hours, rows, y):
            out_row = {"hour": hr, TARGET_COL: round(yi, 5), "status": classify_free_acid(yi)}
            for fn in all_features:
                v = feat.get(fn)
                out_row[fn] = round(v, 5) if isinstance(v, float) else ("" if v is None else v)
            writer.writerow(out_row)
    print(f"Saved cleaned hourly dataset -> {OUT_CLEANED_CSV}")

    # Mode A: Soft-Sensor (no lagged target — purely from process + lab + process-lag features)
    n_total = len(hours)
    cv_start = 120 if n_total > 1000 else 36
    cv_step = 180 if n_total > 1000 else 12
    lag_cols = {"free_acid_lag1", "free_acid_lag2", "free_acid_diff1", "hours_since_fa_change"}
    soft_feats = [f for f in all_features if f not in lag_cols]
    X_soft = [[r[f] for f in soft_feats] for r in rows]
    soft_res, soft_records = evaluate_time_series(
        hours, X_soft, y, soft_feats, "Mode A: Soft-Sensor (Process Sensors Only, No Target Lag)",
        start_train_size=cv_start, step_size=cv_step,
    )

    # Mode B: 1-Hour-Ahead Forecasting (process features + lag1/lag2 Free Acid + residual ΔFA)
    X_fcst = [[r[f] for f in all_features] for r in rows]
    fcst_res, fcst_records = evaluate_time_series(
        hours, X_fcst, y, all_features,
        "Mode B: 1-Hour Forecasting (Process Sensors + Lagged Free Acid)",
        start_train_size=cv_start, step_size=cv_step,
        include_residual=True,
    )

    # Save best out-of-fold predictions (Mode B: Forecasting)
    with open(OUT_PRED_CSV, "w", newline="") as f:
        fieldnames = [
            "hour", "actual_free_acid", "actual_status",
            "pred_persistence", "pred_ridge250", "pred_rf",
            "pred_best", "pred_status_best", "abs_err_best",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(fcst_records)
    print(f"\nSaved hourly out-of-fold predictions -> {OUT_PRED_CSV}")

    # Fit final Soft-Sensor & Forecasting models on full dataset and inspect top features
    scaler_soft = StandardScalerImputer().fit(X_soft)
    rf_soft = RandomForestRegressor(n_estimators=100, max_depth=4, min_samples_leaf=3, seed=42)
    rf_soft.fit(scaler_soft.transform(X_soft), y)
    top_soft = sorted(zip(soft_feats, rf_soft.importances), key=lambda x: -x[1])[:10]
    print("\nTop 10 Soft-Sensor Feature Importances (RF, no target lag):")
    for fn, imp in top_soft:
        print(f"  {fn:24s}: {imp:.4f}")

    scaler_fcst = StandardScalerImputer().fit(X_fcst)
    ridge_fcst = RidgeRegressor(alpha=50.0).fit(scaler_fcst.transform(X_fcst), y)
    rf_fcst = RandomForestRegressor(n_estimators=100, max_depth=4, min_samples_leaf=3, seed=42)
    rf_fcst.fit(scaler_fcst.transform(X_fcst), y)

    artifact = {
        "classification_rule": {"GOOD_LOW": GOOD_LOW, "GOOD_HIGH": GOOD_HIGH},
        "process_context": {
            "plant": "Coromandel International Ltd. Vizag PAP-02 Reactor-1",
            "pa_price_per_mt_inr": 150000,
            "sa_per_100t_rock_low": 45.0,
            "sa_per_100t_rock_high": 47.0,
            "sa_to_rock_midpoint": 0.46,
            "flow": "Rock + SA + Return Acid -> [A -> B -> C -> D] (Exothermic) -> Old/New Digester -> Slurry -> Vacuum Filtration",
        },
        "dropped_dead_columns": sorted(DEAD_COLS),
        "clipped_zero_columns": sorted(CLIP_ZERO_COLS),
        "training_hours": len(hours),
        "date_range": [hours[0], hours[-1]],
        "forecast_features": all_features,
        "forecast_scaler": {
            "medians": scaler_fcst.medians,
            "means": scaler_fcst.means,
            "stds": scaler_fcst.stds,
        },
        "forecast_ridge_alpha50": {
            "intercept": ridge_fcst.intercept,
            "coef": ridge_fcst.coef,
        },
        "soft_sensor_features": soft_feats,
        "soft_sensor_top_importances": [{"feature": f, "importance": round(imp, 5)} for f, imp in top_soft],
    }
    with open(OUT_MODEL_JSON, "w") as f:
        json.dump(artifact, f, indent=2)

    metrics_summary = {
        "dataset": {
            "rows_1min": rows_1min,
            "hours": len(hours),
            "range": [hours[0], hours[-1]],
            "good_hours": n_good,
            "low_hours": n_low,
            "high_hours": n_high,
            "cleaning": LAST_CLEANING_STATS,
        },
        "process_context": {
            "pa_price_per_mt_inr": 150000,
            "sa_ratio_band": [0.45, 0.47],
        },
        "mode_a_soft_sensor": soft_res,
        "mode_b_forecasting": fcst_res,
    }
    with open(OUT_METRICS_JSON, "w") as f:
        json.dump(metrics_summary, f, indent=2)

    print(f"Saved model artifact -> {OUT_MODEL_JSON}")
    print(f"Saved metrics summary -> {OUT_METRICS_JSON}")


if __name__ == "__main__":
    main()
