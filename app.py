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
import json
import math
import mimetypes
import os
import subprocess
import sys
import traceback
from collections import defaultdict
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
    raw_inputs: Dict[str, Any] = payload.get("inputs", {})

    def get_num(key: str, default: Optional[float] = None) -> Optional[float]:
        val = raw_inputs.get(key)
        if val is None or val == "":
            return default
        try:
            f = float(val)
            if math.isnan(f) or math.isinf(f):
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


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"[HTTP] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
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
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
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
            if ".." in rel or rel.startswith("/"):
                self._send_json({"error": "Forbidden"}, 403)
                return
            self._send_file(os.path.join(STATIC_DIR, rel))
            return

        self._send_json({"error": "Not found"}, 404)

    def do_POST(self) -> None:
        global _SAMPLE_CACHE
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        try:
            content_len = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_len = 0
        raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:
            body = {}

        if path == "/api/predict":
            try:
                result = run_inference(body)
                self._send_json(result)
            except Exception as e:
                traceback.print_exc()
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/retrain":
            try:
                proc = subprocess.run(
                    [sys.executable, TRAIN_SCRIPT],
                    cwd=BASE_DIR,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                _SAMPLE_CACHE = None
                self._send_json(
                    {
                        "returncode": proc.returncode,
                        "stdout": proc.stdout,
                        "stderr": proc.stderr,
                        "metrics": load_json(METRICS_PATH) if proc.returncode == 0 and os.path.exists(METRICS_PATH) else None,
                    },
                    status=200 if proc.returncode == 0 else 500,
                )
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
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
