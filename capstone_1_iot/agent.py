"""Capstone 1 (IoT Fleet): ReAct loop that finds and reports hardware faults."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
import requests
from dotenv import load_dotenv

try:
    from .ingest import ingest_domain_kb
    from .memory import EpisodicMemory
    from .tools import TOOL_REGISTRY
except ImportError:
    from ingest import ingest_domain_kb
    from memory import EpisodicMemory
    from tools import TOOL_REGISTRY

DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"


def _compact_step(entry: dict) -> dict:
    obs = entry.get("observation", {})
    if isinstance(obs, dict):
        compact_obs = dict(obs)
        if isinstance(compact_obs.get("records"), list) and len(compact_obs["records"]) > 3:
            compact_obs["records"] = f"<{len(compact_obs['records'])} records preserved in state>"
        if isinstance(compact_obs.get("ranked"), list) and len(compact_obs["ranked"]) > 3:
            compact_obs["ranked"] = f"<{len(compact_obs['ranked'])} ranked items preserved in state>"
    else:
        compact_obs = obs
    return {
        "step": entry["step"],
        "tool": entry["tool"],
        "args": entry["args"],
        "status": entry["status"],
        "observation": compact_obs,
    }


def _build_llm_context(goal: str, trace: list[dict], precedents: list[dict]) -> dict:
    preserved: dict = {}
    for entry in trace:
        obs = entry.get("observation", {})
        if not isinstance(obs, dict) or not obs.get("ok"):
            continue
        tool = entry["tool"]
        if tool == "read_telemetry":
            preserved["telemetry"] = {
                "filepath": obs.get("filepath"),
                "valid_count": len(obs.get("records", [])),
                "quarantined_count": len(obs.get("quarantined", [])),
            }
        elif tool == "query_specs":
            preserved["spec_hits"] = obs.get("hits", [])
        elif tool == "rank_maintenance_priority":
            ranked = obs.get("ranked", [])
            preserved["ranking_result"] = {
                "total_ranked": obs.get("total_ranked", len(ranked)),
                "summary": obs.get("summary", {}),
                "quarantined_count": len(obs.get("quarantined", [])),
                "critical_nodes": [r for r in ranked if r.get("priority") == "CRITICAL"],
                "warning_nodes": [r["node_id"] for r in ranked if r.get("priority") == "WARNING"],
                "nominal_nodes": [r["node_id"] for r in ranked if r.get("priority") == "NOMINAL"],
            }
        elif tool == "compute_mosfet_power_loss":
            preserved["power_loss"] = obs
        elif tool == "write_report":
            preserved["report_written"] = obs

    earlier_summary = [
        {"step": e["step"], "tool": e["tool"], "status": e["status"]}
        for e in trace[:-5]
    ]
    return {
        "goal": goal,
        "precedents": precedents,
        "preserved_state": preserved,
        "earlier_steps": earlier_summary,
        "recent_trace": [_compact_step(e) for e in trace[-5:]],
    }


def _llm_decide(goal: str, trace: list[dict], precedents: list[dict]) -> dict:
    load_dotenv()
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key or key == "gsk_replace_with_your_real_key":
        raise RuntimeError("Missing GROQ_API_KEY; use --mock-llm offline.")
    model = os.environ.get("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Output ONLY a single raw JSON object starting with '{' and ending with '}'. "
                    "Never write text outside JSON. "
                    'Schema: {"thought": "...", "tool": "list_dir|read_telemetry|query_specs|rank_maintenance_priority|compute_mosfet_power_loss|write_report|FINAL_ANSWER", "args": {...}}. '
                    "Tools:\n"
                    "- list_dir(directory='.')\n"
                    "- read_telemetry(filepath)\n"
                    "- query_specs(query_text)\n"
                    "- rank_maintenance_priority(filepath=None, records=None) [prefer filepath='data/fleet_telemetry.json' to rank all records without copying JSON]\n"
                    "- compute_mosfet_power_loss(id_a, rds_ohm, ta_c, r_theta_ja=8.5, tj_safety_limit_c=125.0) [r_theta_ja defaults to 8.5 C/W project baseline]\n"
                    "- write_report(filepath, content)\n"
                    "- FINAL_ANSWER()\n"
                    "Workflow rules:\n"
                    "1. If precedents identify data/fleet_telemetry.json, do NOT call list_dir.\n"
                    "2. Rank the complete fleet via rank_maintenance_priority(filepath='data/fleet_telemetry.json'); NEVER copy all 15 records into tool arguments.\n"
                    "3. Query query_specs at most once if needed; never repeat identical tool calls and never search ChromaDB repeatedly for thermal resistance (use default r_theta_ja=8.5).\n"
                    "4. From preserved_state.ranking_result, take the highest-severity CRITICAL node and call compute_mosfet_power_loss once using its id_a, rds_ohm, and ta_c (simulated ambient/enclosure temperature). NEVER substitute temp_c (measured component temperature) for ta_c.\n"
                    "5. Write a concise Markdown report (under 240 words) to 'out/iot_report.md' with write_report clearly distinguishing simulated ambient temperature (ta_c), measured component temperature (temp_c), and estimated junction temperature (Tj), then return FINAL_ANSWER and stop."
                ),
            },
            {"role": "user", "content": json.dumps(_build_llm_context(goal, trace, precedents))},
        ],
        "temperature": 0.1,
        "max_tokens": 800,
        "response_format": {"type": "json_object"},
    }
    if "qwen" in model.lower():
        payload["reasoning_effort"] = "none"
    resp = None
    for attempt in range(4):
        req_body = dict(payload)
        if attempt >= 1 and resp is not None and resp.status_code == 400:
            req_body["messages"] = payload["messages"] + [
                {"role": "user", "content": "Return ONLY a valid JSON object starting with '{'. No prose."}
            ]
            req_body["max_tokens"] = 700
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=req_body,
            timeout=30,
        )
        if resp.status_code not in (400, 429) or attempt == 3:
            break
        wait_s = min(float(resp.headers.get("Retry-After", 4 * (attempt + 1))), 25.0) if resp.status_code == 429 else 1.0
        time.sleep(wait_s)
    resp.raise_for_status()
    raw = resp.json()["choices"][0]["message"]["content"].strip()
    start, end = raw.find("{"), raw.rfind("}")
    return json.loads(raw[start : end + 1] if start != -1 and end > start else raw)


def _mock_decide(step: int, trace: list[dict], precedents: list[dict], telemetry_rel: str) -> dict:
    warm = any("fleet_telemetry" in p["lesson"] or "data/" in p["lesson"] for p in precedents)
    last_obs = trace[-1]["observation"] if trace else {}

    if warm and step == 1:
        return {"thought": "Recalled AAR precedent: read data telemetry directly.", "tool": "read_telemetry", "args": {"filepath": telemetry_rel}}
    if not warm:
        if step == 1:
            return {"thought": "Try default telemetry filename.", "tool": "read_telemetry", "args": {"filepath": "missing_fleet.json"}}
        if step == 2 and not last_obs.get("ok"):
            return {"thought": "Recover from FileNotFoundError by listing data/.", "tool": "list_dir", "args": {"directory": "data"}}
        if step == 3:
            entries = [e for e in last_obs.get("entries", []) if e.endswith(".json")]
            target = telemetry_rel if (telemetry_rel != "data/fleet_telemetry.json") else f"data/{entries[0]}" if entries else telemetry_rel
            return {"thought": f"Inspect discovered file {target}.", "tool": "read_telemetry", "args": {"filepath": target}}

    # Query domain spec, rank fleet priority, compute worst-node loss, and write Markdown report
    telemetry_step = next((r["observation"] for r in reversed(trace) if r["tool"] == "read_telemetry" and r["observation"].get("ok")), {})
    records = telemetry_step.get("records", [])
    quarantined = telemetry_step.get("quarantined", [])
    if not any(r["tool"] == "query_specs" for r in trace):
        return {
            "thought": "Check IRF540N Vds, TVS clamp, and thermal derating limits from Chroma specs.",
            "tool": "query_specs",
            "args": {"query_text": "MOSFET max Vds, TVS clamp, and thermal derating"},
        }

    rank_step = next((r["observation"] for r in reversed(trace) if r["tool"] == "rank_maintenance_priority" and r["observation"].get("ok")), None)
    if rank_step is None and records:
        return {
            "thought": "Classify and rank node maintenance priority using deterministic thresholds.",
            "tool": "rank_maintenance_priority",
            "args": {"records": records},
        }

    ranked = (rank_step or {}).get("ranked", [])
    summary = (rank_step or {}).get("summary", {})
    top_node_id = ranked[0]["node_id"] if ranked else None
    top_rec = next((r for r in records if r.get("node_id") == top_node_id), records[0] if records else None)
    loss_step = next((r["observation"] for r in reversed(trace) if r["tool"] == "compute_mosfet_power_loss" and r["observation"].get("ok")), None)
    if loss_step is None and top_rec and "id_a" in top_rec and "rds_ohm" in top_rec:
        ambient_c = top_rec.get("ta_c", top_rec["temp_c"])
        return {
            "thought": f"Estimate MOSFET ohmic power loss and junction temperature for {top_rec['node_id']} using ambient ta_c.",
            "tool": "compute_mosfet_power_loss",
            "args": {
                "id_a": top_rec["id_a"],
                "rds_ohm": top_rec["rds_ohm"],
                "ta_c": ambient_c,
                "r_theta_ja": 8.5,
            },
        }

    critical_nodes = [item["node_id"] for item in ranked if item["priority"] == "CRITICAL"]
    warning_nodes = [item["node_id"] for item in ranked if item["priority"] == "WARNING"]
    loss_line = (
        f"- **Top Node Thermal Check ({top_rec['node_id']})**: "
        f"Component temp_c={top_rec['temp_c']} C (measured), "
        f"Ambient ta_c={loss_step['ta_c']} C (simulated telemetry), "
        f"P={loss_step['power_loss_w']} W, "
        f"Estimated Tj={loss_step['estimated_tj_c']} C (project limit {loss_step['project_safety_threshold_c']} C)\n"
        if loss_step and top_rec
        else ""
    )
    report = (
        "# IoT Fleet Fault Diagnosis Report\n\n"
        f"- **Valid Nodes Analyzed**: {len(records)}\n"
        f"- **Quarantined Corrupt Rows**: {len(quarantined)}\n"
        f"- **Priority Summary**: CRITICAL={summary.get('CRITICAL', 0)}, WARNING={summary.get('WARNING', 0)}, NOMINAL={summary.get('NOMINAL', 0)}\n"
        f"- **CRITICAL Nodes**: {', '.join(critical_nodes) if critical_nodes else 'None'}\n"
        f"- **WARNING Nodes**: {', '.join(warning_nodes) if warning_nodes else 'None'}\n"
        f"{loss_line}"
    )
    return {"thought": "Generate final IoT diagnostic Markdown report.", "tool": "write_report", "args": {"filepath": "out/iot_report.md", "content": report}}


def run_agent(
    goal: str,
    workdir: Path | None = None,
    db_dir: Path | None = None,
    telemetry_rel: str = "data/fleet_telemetry.json",
    max_steps: int = 10,
    mock_llm: bool = False,
) -> dict:
    workdir = workdir or Path(__file__).resolve().parent
    db_dir = db_dir or (workdir / "capstone_memory")
    ingest_domain_kb(workdir / "data", db_dir)
    mem = EpisodicMemory(db_dir)
    precedents = mem.recall(goal)

    trace: list[dict] = []
    for step in range(1, max_steps + 1):
        t0 = time.perf_counter()
        try:
            decision = _mock_decide(step, trace, precedents, telemetry_rel) if mock_llm else _llm_decide(goal, trace, precedents)
            if not isinstance(decision, dict) or not isinstance(decision.get("tool"), str):
                raise ValueError("Decision must be a JSON object with a string 'tool'.")
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            trace.append({
                "step": step,
                "thought": "",
                "tool": "INVALID_DECISION",
                "args": {},
                "status": "error",
                "observation": {"ok": False, "error": type(exc).__name__, "detail": str(exc)},
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
            })
            continue
        tool = decision["tool"]
        args = decision.get("args", {})
        if tool == "FINAL_ANSWER":
            break
        fn = TOOL_REGISTRY.get(tool)
        if fn is None:
            obs = {"ok": False, "error": "UnknownTool"}
        elif not isinstance(args, dict):
            obs = {"ok": False, "error": "SchemaError", "detail": "Tool 'args' must be a JSON object."}
        else:
            try:
                obs = fn(workdir, **args)
            except Exception as exc:
                obs = {"ok": False, "error": type(exc).__name__, "detail": str(exc)}
        status = "ok" if obs.get("ok") else "error"
        if status == "ok" and any(e["status"] == "error" for e in trace):
            status = "recovered"
        trace.append({
            "step": step,
            "thought": decision.get("thought", ""),
            "tool": tool,
            "args": args,
            "status": status,
            "observation": obs,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        if tool == "write_report" and obs.get("ok"):
            break

    trace_path = workdir / "trace.jsonl"
    trace_path.write_text("\n".join(json.dumps(r) for r in trace) + "\n", encoding="utf-8")
    lesson = f"Inspect '{telemetry_rel}' directly in data/, query Chroma specs, and rank maintenance priority before writing the report."
    mem.store_aar(goal, lesson, len(trace))
    return {"goal": goal, "steps": len(trace), "recalled": len(precedents), "trace_path": str(trace_path)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("goal", nargs="?", default="Diagnose IoT fleet overvoltage and thermal anomalies.")
    ap.add_argument("--telemetry", default="data/fleet_telemetry.json")
    ap.add_argument("--mock-llm", action="store_true")
    args = ap.parse_args()
    print(json.dumps(run_agent(args.goal, telemetry_rel=args.telemetry, mock_llm=args.mock_llm), indent=2))
