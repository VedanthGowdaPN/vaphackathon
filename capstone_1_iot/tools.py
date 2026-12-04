"""Capstone 1 (IoT Fleet): Sandboxed diagnostic tools with quarantine and validation."""

from __future__ import annotations

import json
import math
from pathlib import Path

DEFAULT_TJ_SAFETY_THRESHOLD_C = 125.0
DEFAULT_R_THETA_JA_C_PER_W = 8.5

# Initial project-level maintenance thresholds (distinct from manufacturer ratings)
CRITICAL_TEMP_C = 100.0
CRITICAL_VDS_PEAK_V = 100.0
CRITICAL_BUS_MIN_V = 18.0

WARNING_TEMP_C = 80.0
WARNING_VDS_PEAK_V = 85.0
WARNING_BUS_MIN_V = 20.0

_PRIORITY_ORDER = {"CRITICAL": 2, "WARNING": 1, "NOMINAL": 0}


def _is_finite_number(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))


def _require_finite_number(value: object, name: str, *, allow_negative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"'{name}' must be a numeric int or float, got {type(value).__name__}.")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"'{name}' must be finite (NaN/Inf rejected).")
    if not allow_negative and num < 0:
        raise ValueError(f"'{name}' must be non-negative, got {num}.")
    return num


def _resolve_in_workdir(workdir: Path, rel_path: str) -> tuple[Path | None, dict | None]:
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path:
        return None, {"ok": False, "error": "ValueError", "detail": "Path must be a non-empty string."}
    if Path(rel_path).is_absolute():
        return None, {"ok": False, "error": "PermissionError", "detail": "Absolute paths are outside workspace."}
    root = workdir.resolve()
    target = (root / rel_path).resolve()
    if target != root and root not in target.parents:
        return None, {"ok": False, "error": "PermissionError", "detail": "Path escapes workspace."}
    return target, None


def list_dir(workdir: Path, directory: str = ".") -> dict:
    try:
        target, err = _resolve_in_workdir(workdir, directory)
        if err is not None:
            return err
        if not target.is_dir():
            return {"ok": False, "error": "FileNotFoundError", "detail": f"Missing directory '{directory}'."}
        return {"ok": True, "entries": sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir())}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}


def read_telemetry(workdir: Path, filepath: str) -> dict:
    try:
        target, err = _resolve_in_workdir(workdir, filepath)
        if err is not None:
            return err
        if not target.is_file():
            data_dir = workdir / "data"
            hints = sorted(f"data/{p.name}" for p in data_dir.iterdir()) if data_dir.is_dir() else []
            return {"ok": False, "error": "FileNotFoundError", "detail": f"Missing '{filepath}'.", "hints": hints}
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return {"ok": False, "error": "SchemaError", "detail": "Expected JSON list of telemetry records."}
        valid, quarantined = [], []
        required_metrics = ("bus_v", "vds_peak_v", "temp_c")
        optional_metrics = ("id_a", "rds_ohm", "ta_c")
        for idx, row in enumerate(raw):
            if not isinstance(row, dict):
                quarantined.append({"index": idx, "reason": "malformed_row"})
                continue
            node_id = row.get("node_id")
            if not isinstance(node_id, str) or not node_id.strip():
                quarantined.append({"index": idx, "reason": "malformed_row"})
                continue
            if any(k not in row or not _is_finite_number(row[k]) for k in required_metrics) or any(
                k in row and not _is_finite_number(row[k]) for k in optional_metrics
            ):
                quarantined.append({"index": idx, "node_id": node_id, "reason": "NaN_or_non_numeric"})
                continue
            valid.append(row)
        return {"ok": True, "filepath": filepath, "records": valid, "quarantined": quarantined}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}


def query_specs(workdir: Path, query_text: str) -> dict:
    try:
        if not isinstance(query_text, str) or not query_text.strip():
            return {"ok": False, "error": "ValueError", "detail": "query_text must be a non-empty string."}
        try:
            from .ingest import _get_client
        except ImportError:
            from ingest import _get_client
        db_dir = (workdir / "capstone_memory").resolve()
        client = _get_client(str(db_dir))
        col = client.get_or_create_collection("iot_specs")
        total = col.count()
        if total == 0:
            return {"ok": True, "hits": []}
        res = col.query(query_texts=[query_text], n_results=min(2, total), include=["documents", "distances"])
        return {"ok": True, "hits": [{"text": d, "distance": round(float(dist), 4)} for d, dist in zip(res["documents"][0], res["distances"][0])]}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}


def write_report(workdir: Path, filepath: str, content: str) -> dict:
    try:
        target, err = _resolve_in_workdir(workdir, filepath)
        if err is not None:
            return err
        if not isinstance(content, str):
            return {"ok": False, "error": "TypeError", "detail": "Report content must be a string."}
        if target.is_dir():
            return {"ok": False, "error": "IsADirectoryError", "detail": f"Target '{filepath}' is a directory."}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"ok": True, "filepath": filepath, "bytes_written": len(content.encode("utf-8"))}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}


def compute_mosfet_power_loss(
    workdir: Path,
    id_a: float,
    rds_ohm: float,
    ta_c: float,
    r_theta_ja: float = DEFAULT_R_THETA_JA_C_PER_W,
    tj_safety_limit_c: float = DEFAULT_TJ_SAFETY_THRESHOLD_C,
) -> dict:
    """Compute MOSFET ohmic loss P = Id^2 * Rds(on) and estimated Tj = Ta + P * R_theta_JA.

    Note: r_theta_ja defaults to 8.5 C/W as a configurable project-level baseline
    assumption for the simulated enclosure/cooling arrangement (not a universal
    IRF540N manufacturer rating).
    """
    try:
        id_val = _require_finite_number(id_a, "id_a", allow_negative=False)
        rds_val = _require_finite_number(rds_ohm, "rds_ohm", allow_negative=False)
        ta_val = _require_finite_number(ta_c, "ta_c", allow_negative=True)
        rth_val = _require_finite_number(r_theta_ja, "r_theta_ja", allow_negative=False)
        limit_val = _require_finite_number(tj_safety_limit_c, "tj_safety_limit_c", allow_negative=False)

        power_loss_w = (id_val ** 2) * rds_val
        estimated_tj_c = ta_val + power_loss_w * rth_val
        exceeds_limit = estimated_tj_c >= limit_val
        return {
            "ok": True,
            "id_a": id_val,
            "rds_ohm": rds_val,
            "ta_c": ta_val,
            "r_theta_ja_c_per_w": rth_val,
            "power_loss_w": round(power_loss_w, 4),
            "estimated_tj_c": round(estimated_tj_c, 4),
            "project_safety_threshold_c": limit_val,
            "exceeds_project_safety_threshold": exceeds_limit,
            "margin_c": round(limit_val - estimated_tj_c, 4),
            "r_theta_ja_note": (
                "Default 8.5 C/W is a configurable project-level baseline assumption for "
                "the simulated enclosure/cooling arrangement (not a universal IRF540N rating)."
            ),
            "threshold_note": (
                "Evaluated against configurable project safety threshold "
                "(not a manufacturer-certified absolute maximum rating)."
            ),
        }
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}


def _classify_telemetry_record(row: dict) -> dict:
    bus_v = float(row["bus_v"])
    vds_peak_v = float(row["vds_peak_v"])
    temp_c = float(row["temp_c"])

    critical_reasons: list[str] = []
    warning_reasons: list[str] = []
    score = 0.0

    if temp_c >= CRITICAL_TEMP_C:
        critical_reasons.append(f"temp_c {temp_c} >= {CRITICAL_TEMP_C}C")
        score += 100.0 + (temp_c - CRITICAL_TEMP_C)
    elif temp_c >= WARNING_TEMP_C:
        warning_reasons.append(f"temp_c {temp_c} >= {WARNING_TEMP_C}C")
        score += 50.0 + (temp_c - WARNING_TEMP_C)

    if vds_peak_v >= CRITICAL_VDS_PEAK_V:
        critical_reasons.append(f"vds_peak_v {vds_peak_v} >= {CRITICAL_VDS_PEAK_V}V")
        score += 100.0 + (vds_peak_v - CRITICAL_VDS_PEAK_V)
    elif vds_peak_v >= WARNING_VDS_PEAK_V:
        warning_reasons.append(f"vds_peak_v {vds_peak_v} >= {WARNING_VDS_PEAK_V}V")
        score += 50.0 + (vds_peak_v - WARNING_VDS_PEAK_V)

    if bus_v < CRITICAL_BUS_MIN_V:
        critical_reasons.append(f"bus_v {bus_v} < {CRITICAL_BUS_MIN_V}V")
        score += 100.0 + (CRITICAL_BUS_MIN_V - bus_v) * 5.0
    elif bus_v < WARNING_BUS_MIN_V:
        warning_reasons.append(f"bus_v {bus_v} < {WARNING_BUS_MIN_V}V")
        score += 50.0 + (WARNING_BUS_MIN_V - bus_v) * 5.0

    if critical_reasons:
        priority = "CRITICAL"
    elif warning_reasons:
        priority = "WARNING"
    else:
        priority = "NOMINAL"

    entry = {
        "node_id": row["node_id"],
        "priority": priority,
        "classification": priority,
        "severity_score": round(score, 2),
        "reasons": critical_reasons + warning_reasons,
        "bus_v": bus_v,
        "vds_peak_v": vds_peak_v,
        "temp_c": temp_c,
    }
    if "ta_c" in row and _is_finite_number(row["ta_c"]):
        entry["ta_c"] = float(row["ta_c"])
    if "id_a" in row and _is_finite_number(row["id_a"]):
        entry["id_a"] = float(row["id_a"])
    if "rds_ohm" in row and _is_finite_number(row["rds_ohm"]):
        entry["rds_ohm"] = float(row["rds_ohm"])
    return entry


def rank_maintenance_priority(
    workdir: Path,
    records: list[dict] | None = None,
    filepath: str | None = None,
) -> dict:
    """Deterministically classify and rank fleet nodes from either records or a telemetry filepath."""
    try:
        if records is None and filepath is None:
            return {"ok": False, "error": "ValueError", "detail": "Provide either 'records' or 'filepath'."}
        if records is not None and filepath is not None:
            return {"ok": False, "error": "ValueError", "detail": "Provide either 'records' or 'filepath', not both."}

        quarantined: list[dict] = []
        if filepath is not None:
            telemetry_res = read_telemetry(workdir, filepath)
            if not telemetry_res.get("ok"):
                return telemetry_res
            records = telemetry_res["records"]
            quarantined = telemetry_res.get("quarantined", [])

        if not isinstance(records, list):
            return {"ok": False, "error": "SchemaError", "detail": "records must be a list of telemetry dicts."}

        required_metrics = ("bus_v", "vds_peak_v", "temp_c")
        classified: list[dict] = []
        summary = {"CRITICAL": 0, "WARNING": 0, "NOMINAL": 0}
        for idx, row in enumerate(records):
            if not isinstance(row, dict) or not isinstance(row.get("node_id"), str) or not row["node_id"].strip():
                return {"ok": False, "error": "ValidationError", "detail": f"Invalid record at index {idx}: missing valid node_id."}
            for metric in required_metrics:
                if metric not in row or not _is_finite_number(row[metric]):
                    return {
                        "ok": False,
                        "error": "ValidationError",
                        "detail": f"Record '{row['node_id']}' at index {idx} has missing or non-finite '{metric}'.",
                    }
            entry = _classify_telemetry_record(row)
            classified.append(entry)
            summary[entry["priority"]] += 1

        classified.sort(key=lambda item: (-_PRIORITY_ORDER[item["priority"]], -item["severity_score"], item["node_id"]))
        result = {
            "ok": True,
            "total_ranked": len(classified),
            "ranked": classified,
            "summary": summary,
            "threshold_note": "Initial project-level maintenance thresholds (not manufacturer-certified ratings).",
        }
        if filepath is not None:
            result["filepath"] = filepath
            result["quarantined"] = quarantined
        return result
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}


TOOL_REGISTRY = {
    "list_dir": list_dir,
    "read_telemetry": read_telemetry,
    "query_specs": query_specs,
    "write_report": write_report,
    "compute_mosfet_power_loss": compute_mosfet_power_loss,
    "rank_maintenance_priority": rank_maintenance_priority,
}
