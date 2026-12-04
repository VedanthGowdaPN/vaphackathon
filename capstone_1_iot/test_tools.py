"""Capstone 1 (IoT Fleet): Test missing file recovery, quarantine, custom tools, hardening, and memory speedup."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

from capstone_1_iot.agent import _build_llm_context, run_agent
from capstone_1_iot.ingest import ingest_domain_kb
from capstone_1_iot.tools import (
    TOOL_REGISTRY,
    compute_mosfet_power_loss,
    list_dir,
    rank_maintenance_priority,
    read_telemetry,
    write_report,
)


def test_iot_tools_handle_missing_and_corrupt(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "bad.json").write_text('[{"node_id": "N1", "bus_v": "NaN", "vds_peak_v": 50, "temp_c": 40}]', encoding="utf-8")
    miss = read_telemetry(tmp_path, "nope.json")
    assert miss["ok"] is False and miss["hints"] == ["data/bad.json"]

    res = read_telemetry(tmp_path, "data/bad.json")
    assert res["ok"] is True and len(res["quarantined"]) == 1 and len(res["records"]) == 0
    assert list_dir(tmp_path, "data")["ok"] is True


def test_iot_agent_self_heal_and_recall(tmp_path: Path):
    shutil.copytree(Path(__file__).resolve().parent / "data", tmp_path / "data")
    goal = "Diagnose IoT fleet overvoltage and thermal anomalies."
    r1 = run_agent(goal, workdir=tmp_path, mock_llm=True)
    trace1 = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(row["status"] == "error" for row in trace1)
    assert any(row["status"] == "recovered" for row in trace1)
    assert (tmp_path / "out" / "iot_report.md").exists()

    r2 = run_agent(goal, workdir=tmp_path, mock_llm=True)
    assert r2["recalled"] >= 1
    assert r2["steps"] < r1["steps"]


def test_tool_registry_contains_all_six_tools():
    expected = {
        "list_dir",
        "read_telemetry",
        "query_specs",
        "write_report",
        "compute_mosfet_power_loss",
        "rank_maintenance_priority",
    }
    assert expected.issubset(TOOL_REGISTRY.keys())


def test_compute_mosfet_power_loss_nominal_and_safety_threshold(tmp_path: Path):
    # P = 10^2 * 0.05 = 5.0 W; Tj = 40 + 5.0 * 10 = 90.0 C (< 125 C)
    nominal = compute_mosfet_power_loss(tmp_path, id_a=10.0, rds_ohm=0.05, ta_c=40.0, r_theta_ja=10.0)
    assert nominal["ok"] is True
    assert nominal["power_loss_w"] == 5.0
    assert nominal["estimated_tj_c"] == 90.0
    assert nominal["project_safety_threshold_c"] == 125.0
    assert nominal["exceeds_project_safety_threshold"] is False
    assert nominal["margin_c"] == 35.0
    assert "not a manufacturer-certified" in nominal["threshold_note"].lower()

    # P = 15^2 * 0.06 = 13.5 W; Tj = 50 + 13.5 * 8.0 = 158.0 C (>= 125 C)
    over = compute_mosfet_power_loss(tmp_path, id_a=15.0, rds_ohm=0.06, ta_c=50.0, r_theta_ja=8.0)
    assert over["ok"] is True
    assert over["power_loss_w"] == 13.5
    assert over["estimated_tj_c"] == 158.0
    assert over["exceeds_project_safety_threshold"] is True

    # Configurable safety threshold and negative cold ambient temperature allowed
    custom = compute_mosfet_power_loss(
        tmp_path, id_a=10.0, rds_ohm=0.05, ta_c=-20.0, r_theta_ja=10.0, tj_safety_limit_c=25.0
    )
    assert custom["ok"] is True
    assert custom["estimated_tj_c"] == 30.0
    assert custom["exceeds_project_safety_threshold"] is True


def test_compute_mosfet_power_loss_rejects_invalid_inputs(tmp_path: Path):
    invalid_cases = [
        dict(id_a=-1.0, rds_ohm=0.05, ta_c=25.0, r_theta_ja=10.0),
        dict(id_a=5.0, rds_ohm=-0.01, ta_c=25.0, r_theta_ja=10.0),
        dict(id_a=5.0, rds_ohm=0.05, ta_c=25.0, r_theta_ja=-2.0),
        dict(id_a=math.nan, rds_ohm=0.05, ta_c=25.0, r_theta_ja=10.0),
        dict(id_a=5.0, rds_ohm=math.inf, ta_c=25.0, r_theta_ja=10.0),
        dict(id_a=5.0, rds_ohm=0.05, ta_c=-math.inf, r_theta_ja=10.0),
        dict(id_a="NaN", rds_ohm=0.05, ta_c=25.0, r_theta_ja=10.0),
        dict(id_a=True, rds_ohm=0.05, ta_c=25.0, r_theta_ja=10.0),
    ]
    for kwargs in invalid_cases:
        res = compute_mosfet_power_loss(tmp_path, **kwargs)
        assert res["ok"] is False
        assert res["error"] in {"ValueError", "TypeError"}


def test_rank_maintenance_priority_thresholds_and_validation(tmp_path: Path):
    records = [
        {"node_id": "N-NOM", "bus_v": 20.0, "vds_peak_v": 84.9, "temp_c": 79.9},
        {"node_id": "N-WARN-T", "bus_v": 24.0, "vds_peak_v": 50.0, "temp_c": 80.0},
        {"node_id": "N-WARN-VDS", "bus_v": 24.0, "vds_peak_v": 85.0, "temp_c": 45.0},
        {"node_id": "N-WARN-BUS", "bus_v": 19.9, "vds_peak_v": 50.0, "temp_c": 45.0},
        {"node_id": "N-CRIT-T", "bus_v": 24.0, "vds_peak_v": 50.0, "temp_c": 100.0},
        {"node_id": "N-CRIT-VDS", "bus_v": 24.0, "vds_peak_v": 100.0, "temp_c": 45.0},
        {"node_id": "N-CRIT-BUS", "bus_v": 17.9, "vds_peak_v": 50.0, "temp_c": 45.0},
    ]
    res = rank_maintenance_priority(tmp_path, records)
    assert res["ok"] is True
    assert res["summary"] == {"CRITICAL": 3, "WARNING": 3, "NOMINAL": 1}
    by_id = {item["node_id"]: item for item in res["ranked"]}
    assert by_id["N-NOM"]["priority"] == "NOMINAL"
    assert by_id["N-WARN-T"]["priority"] == "WARNING"
    assert by_id["N-WARN-VDS"]["priority"] == "WARNING"
    assert by_id["N-WARN-BUS"]["priority"] == "WARNING"
    assert by_id["N-CRIT-T"]["priority"] == "CRITICAL"
    assert by_id["N-CRIT-VDS"]["priority"] == "CRITICAL"
    assert by_id["N-CRIT-BUS"]["priority"] == "CRITICAL"
    # CRITICAL nodes always rank before WARNING, which rank before NOMINAL
    priorities = [item["priority"] for item in res["ranked"]]
    assert priorities == ["CRITICAL", "CRITICAL", "CRITICAL", "WARNING", "WARNING", "WARNING", "NOMINAL"]

    # Reject wrong root type or invalid/missing numbers without silent replacement
    assert rank_maintenance_priority(tmp_path, {"not": "a list"})["error"] == "SchemaError"
    assert rank_maintenance_priority(tmp_path, [{"node_id": "N1", "bus_v": 24.0, "vds_peak_v": 50.0}])["error"] == "ValidationError"
    assert rank_maintenance_priority(tmp_path, [{"node_id": "N1", "bus_v": math.inf, "vds_peak_v": 50.0, "temp_c": 40.0}])["error"] == "ValidationError"


def test_tools_harden_path_traversal_nan_inf_and_wrong_root_types(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    # Path escapes blocked across all path-taking tools
    for escape in ("../../.env", "../outside.json"):
        assert list_dir(tmp_path, escape)["error"] == "PermissionError"
        assert read_telemetry(tmp_path, escape)["error"] == "PermissionError"
        assert write_report(tmp_path, escape, "blocked")["error"] == "PermissionError"

    # Reject wrong root JSON types
    for idx, payload in enumerate(['{"node_id": "N1"}', '"just a string"', '123']):
        p = data_dir / f"wrong_{idx}.json"
        p.write_text(payload, encoding="utf-8")
        err = read_telemetry(tmp_path, f"data/wrong_{idx}.json")
        assert err["ok"] is False and err["error"] == "SchemaError"

    # Quarantine "NaN", "Inf", JSON Infinity/-Infinity, bool, and missing fields
    mixed = (
        '[{"node_id": "OK1", "bus_v": 24.0, "vds_peak_v": 50.0, "temp_c": 45.0},'
        ' {"node_id": "BAD_STR_NAN", "bus_v": "NaN", "vds_peak_v": 50.0, "temp_c": 45.0},'
        ' {"node_id": "BAD_STR_INF", "bus_v": 24.0, "vds_peak_v": "Inf", "temp_c": 45.0},'
        ' {"node_id": "BAD_BARE_INF", "bus_v": 24.0, "vds_peak_v": Infinity, "temp_c": 45.0},'
        ' {"node_id": "BAD_NEG_INF", "bus_v": 24.0, "vds_peak_v": 50.0, "temp_c": -Infinity},'
        ' {"node_id": "BAD_BOOL", "bus_v": true, "vds_peak_v": 50.0, "temp_c": 45.0},'
        ' {"node_id": "BAD_MISSING", "bus_v": 24.0, "vds_peak_v": 50.0}]'
    )
    (data_dir / "mixed.json").write_text(mixed, encoding="utf-8")
    res = read_telemetry(tmp_path, "data/mixed.json")
    assert res["ok"] is True
    assert [r["node_id"] for r in res["records"]] == ["OK1"]
    assert len(res["quarantined"]) == 6

    # Invalid write_report content or directory target fails cleanly
    assert write_report(tmp_path, "out/bad.md", None)["error"] == "TypeError"  # type: ignore[arg-type]
    assert write_report(tmp_path, "data", "cannot overwrite dir")["error"] == "IsADirectoryError"


def test_expanded_dataset_and_idempotent_ingest(tmp_path: Path):
    src_data = Path(__file__).resolve().parent / "data"
    shutil.copytree(src_data, tmp_path / "data")

    tel = read_telemetry(tmp_path, "data/fleet_telemetry.json")
    assert tel["ok"] is True
    assert len(tel["records"]) >= 14
    assert len(tel["quarantined"]) == 0

    ranked = rank_maintenance_priority(tmp_path, tel["records"])
    assert ranked["ok"] is True
    assert ranked["summary"]["CRITICAL"] >= 3
    assert ranked["summary"]["WARNING"] >= 3
    assert ranked["summary"]["NOMINAL"] >= 3

    db_dir = tmp_path / "capstone_memory"
    count1 = ingest_domain_kb(tmp_path / "data", db_dir)
    count2 = ingest_domain_kb(tmp_path / "data", db_dir)
    assert count1 >= 8
    assert count2 == count1


def test_rank_maintenance_priority_filepath_and_argument_validation(tmp_path: Path):
    src_data = Path(__file__).resolve().parent / "data"
    shutil.copytree(src_data, tmp_path / "data")

    # Rank complete 15-node fleet directly from filepath
    res = rank_maintenance_priority(tmp_path, filepath="data/fleet_telemetry.json")
    assert res["ok"] is True
    assert res["filepath"] == "data/fleet_telemetry.json"
    assert res["total_ranked"] == 15
    assert len(res["ranked"]) == 15
    assert res["summary"] == {"CRITICAL": 6, "WARNING": 4, "NOMINAL": 5}
    assert res["quarantined"] == []
    top = res["ranked"][0]
    assert top["node_id"] == "NODE-14"
    assert top["priority"] == "CRITICAL"
    assert top["classification"] == "CRITICAL"
    assert top["severity_score"] > 0
    assert {"bus_v", "vds_peak_v", "temp_c", "ta_c", "id_a", "rds_ohm"}.issubset(top.keys())
    assert top["ta_c"] == 46.5 and top["temp_c"] == 102.7
    assert all("ta_c" in r and r["ta_c"] < r["temp_c"] for r in res["ranked"])

    # Backward compatibility with records=...
    tel = read_telemetry(tmp_path, "data/fleet_telemetry.json")
    via_records = rank_maintenance_priority(tmp_path, records=tel["records"])
    assert via_records["ok"] is True
    assert via_records["summary"] == res["summary"]
    assert [r["node_id"] for r in via_records["ranked"]] == [r["node_id"] for r in res["ranked"]]

    # Invalid argument combinations (neither or both)
    assert rank_maintenance_priority(tmp_path)["error"] == "ValueError"
    assert rank_maintenance_priority(tmp_path, records=tel["records"], filepath="data/fleet_telemetry.json")["error"] == "ValueError"

    # Path traversal and missing/invalid telemetry files via filepath
    assert rank_maintenance_priority(tmp_path, filepath="../../.env")["error"] == "PermissionError"
    assert rank_maintenance_priority(tmp_path, filepath="data/does_not_exist.json")["error"] == "FileNotFoundError"
    (tmp_path / "data" / "dict_root.json").write_text('{"node_id": "N1"}', encoding="utf-8")
    assert rank_maintenance_priority(tmp_path, filepath="data/dict_root.json")["error"] == "SchemaError"

    # Quarantined rows in file are excluded from ranking cleanly
    (tmp_path / "data" / "mixed_rank.json").write_text(
        '[{"node_id": "GOOD-1", "bus_v": 24.0, "vds_peak_v": 50.0, "temp_c": 45.0},'
        ' {"node_id": "BAD-1", "bus_v": "NaN", "vds_peak_v": 50.0, "temp_c": 45.0}]',
        encoding="utf-8",
    )
    mixed_res = rank_maintenance_priority(tmp_path, filepath="data/mixed_rank.json")
    assert mixed_res["ok"] is True
    assert mixed_res["total_ranked"] == 1
    assert len(mixed_res["quarantined"]) == 1


def test_compute_mosfet_power_loss_default_and_custom_r_theta_ja(tmp_path: Path):
    # Default r_theta_ja=8.5 C/W: P = 10^2 * 0.05 = 5.0 W; Tj = 40 + 5.0 * 8.5 = 82.5 C
    default_res = compute_mosfet_power_loss(tmp_path, id_a=10.0, rds_ohm=0.05, ta_c=40.0)
    assert default_res["ok"] is True
    assert default_res["r_theta_ja_c_per_w"] == 8.5
    assert default_res["power_loss_w"] == 5.0
    assert default_res["estimated_tj_c"] == 82.5
    assert default_res["project_safety_threshold_c"] == 125.0
    assert default_res["exceeds_project_safety_threshold"] is False
    assert "8.5" in default_res["r_theta_ja_note"]

    # Explicit custom r_theta_ja override: Tj = 40 + 5.0 * 20.0 = 140.0 C (>= 125 C)
    custom_res = compute_mosfet_power_loss(tmp_path, id_a=10.0, rds_ohm=0.05, ta_c=40.0, r_theta_ja=20.0)
    assert custom_res["ok"] is True
    assert custom_res["r_theta_ja_c_per_w"] == 20.0
    assert custom_res["estimated_tj_c"] == 140.0
    assert custom_res["exceeds_project_safety_threshold"] is True


def test_report_generation_after_ranking_and_context_preservation(tmp_path: Path):
    src_data = Path(__file__).resolve().parent / "data"
    shutil.copytree(src_data, tmp_path / "data")

    ranked = rank_maintenance_priority(tmp_path, filepath="data/fleet_telemetry.json")
    assert ranked["ok"] is True
    top = ranked["ranked"][0]
    loss = compute_mosfet_power_loss(tmp_path, id_a=top["id_a"], rds_ohm=top["rds_ohm"], ta_c=top["ta_c"])
    assert loss["ok"] is True
    assert loss["ta_c"] == top["ta_c"]
    assert loss["ta_c"] != top["temp_c"]

    content = (
        f"# Fleet Report\n\n"
        f"- Ranked: {ranked['total_ranked']} nodes\n"
        f"- Summary: {ranked['summary']}\n"
        f"- Top Node {top['node_id']}: Component temp_c={top['temp_c']} C, "
        f"Ambient ta_c={loss['ta_c']} C (simulated), Tj={loss['estimated_tj_c']} C\n"
    )
    written = write_report(tmp_path, "out/iot_report.md", content)
    assert written["ok"] is True
    assert (tmp_path / "out" / "iot_report.md").exists()

    # Verify _build_llm_context preserves earlier ranking/telemetry even past 5 steps
    fake_trace = [
        {"step": 1, "tool": "read_telemetry", "args": {"filepath": "data/fleet_telemetry.json"}, "status": "ok",
         "observation": {"ok": True, "filepath": "data/fleet_telemetry.json", "records": [{"node_id": f"N{i}"} for i in range(15)], "quarantined": []}},
        {"step": 2, "tool": "rank_maintenance_priority", "args": {"filepath": "data/fleet_telemetry.json"}, "status": "ok",
         "observation": ranked},
        {"step": 3, "tool": "query_specs", "args": {"query_text": "limits"}, "status": "ok", "observation": {"ok": True, "hits": [{"text": "limit", "distance": 0.5}]}},
        {"step": 4, "tool": "list_dir", "args": {"directory": "."}, "status": "ok", "observation": {"ok": True, "entries": []}},
        {"step": 5, "tool": "list_dir", "args": {"directory": "data"}, "status": "ok", "observation": {"ok": True, "entries": []}},
        {"step": 6, "tool": "list_dir", "args": {"directory": "out"}, "status": "ok", "observation": {"ok": True, "entries": []}},
        {"step": 7, "tool": "compute_mosfet_power_loss", "args": {"id_a": 17.0}, "status": "ok", "observation": loss},
    ]
    ctx = _build_llm_context("Diagnose fleet", fake_trace, [])
    assert ctx["preserved_state"]["telemetry"]["valid_count"] == 15
    assert ctx["preserved_state"]["ranking_result"]["summary"] == {"CRITICAL": 6, "WARNING": 4, "NOMINAL": 5}
    assert len(ctx["preserved_state"]["ranking_result"]["critical_nodes"]) == 6
    assert ctx["preserved_state"]["power_loss"]["estimated_tj_c"] == loss["estimated_tj_c"]
    assert len(ctx["earlier_steps"]) == 2


def test_mock_agent_uses_ambient_ta_c_and_quarantines_invalid_ta_c(tmp_path: Path):
    src_data = Path(__file__).resolve().parent / "data"
    shutil.copytree(src_data, tmp_path / "data")

    # Quarantine invalid optional ta_c without breaking records missing ta_c
    (tmp_path / "data" / "ta_bad.json").write_text(
        '[{"node_id": "N-OMIT", "bus_v": 24.0, "vds_peak_v": 50.0, "temp_c": 45.0},'
        ' {"node_id": "N-BAD-TA", "bus_v": 24.0, "vds_peak_v": 50.0, "temp_c": 45.0, "ta_c": "NaN"}]',
        encoding="utf-8",
    )
    tel_res = read_telemetry(tmp_path, "data/ta_bad.json")
    assert tel_res["ok"] is True
    assert [r["node_id"] for r in tel_res["records"]] == ["N-OMIT"]
    assert len(tel_res["quarantined"]) == 1

    # Mock agent must pass NODE-14's simulated ta_c (46.5 C), not temp_c (102.7 C)
    run_agent("Diagnose IoT fleet overvoltage and thermal anomalies.", workdir=tmp_path, mock_llm=True)
    trace = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    loss_step = next(row for row in trace if row["tool"] == "compute_mosfet_power_loss")
    assert loss_step["args"]["ta_c"] == 46.5
    assert loss_step["args"]["ta_c"] != 102.7
    report_text = (tmp_path / "out" / "iot_report.md").read_text(encoding="utf-8")
    assert "Ambient ta_c=46.5 C (simulated telemetry)" in report_text
    assert "Component temp_c=102.7 C (measured)" in report_text


def test_ingest_domain_kb_edge_cases_and_stale_cleanup(tmp_path: Path):
    db_dir = tmp_path / "capstone_mem"
    # Missing data_dir returns 0 cleanly without crashing
    assert ingest_domain_kb(tmp_path / "missing_data", db_dir) == 0

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "not_a_file.md").mkdir()
    spec = data_dir / "limits.md"
    spec.write_text("\ufeff- IRF540N max Vds = 100 V.\n- Keep ringing < 85 V.\n", encoding="utf-8")

    # Accepts str paths and ignores directory named *.md
    assert ingest_domain_kb(str(data_dir), str(db_dir)) == 2
    assert ingest_domain_kb(data_dir, db_dir) == 2

    # Shrinking file cleans up stale rules on re-ingest
    spec.write_text("- IRF540N max Vds = 100 V.\n", encoding="utf-8")
    assert ingest_domain_kb(data_dir, db_dir) == 1
