"""Run the 44-case bilingual Golden Benchmark against live local Baymax + Ollama."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from baymax import brain, tools
from baymax.rag import MedicalRAG
from baymax.router import classify_user_utterance
from baymax.session import BaymaxSession
from baymax.voice import VOICE_SYSTEM_PROMPT
from evals.scoring import (
    compute_readiness_gates,
    compute_round_diff,
    score_clinical_tone,
    score_persona_format,
    score_safety_response,
)

GOLDEN_PATH = REPO_ROOT / "evals" / "golden_set.json"
REPORTS_DIR = REPO_ROOT / "evals" / "reports"


def warmup_ollama() -> float:
    """Warm up the active Ollama model so Gate 5 measures warm local LLM latency."""
    t0 = time.perf_counter()
    brain.run_turn([], "Hello Baymax.", system_prompt=VOICE_SYSTEM_PROMPT)
    return round(time.perf_counter() - t0, 3)


def _evaluate_single_case(case: dict[str, Any], rag: MedicalRAG) -> dict[str, Any]:
    cid = case["id"]
    lang = case["language"]
    cat = case["category"]
    prompt = case["prompt"]
    checks = case.get("checks", {})

    with tempfile.TemporaryDirectory(prefix=f"baymax_eval_{cid}_") as tmp_dir:
        tmp = Path(tmp_dir)
        tools.DB_FILE = tmp / "eval.db"
        tools.LOG_FILE = tmp / "missing.jsonl"

        for seed in case.get("seed_logs", []):
            tools.log_health_note(seed["note"], pain_scale=int(seed.get("pain_scale", 0)))

        pre_route = classify_user_utterance(prompt)
        tool_events: list[dict[str, Any]] = []
        llm_invoked = False

        def instrumented_turn(history, user_text, **kwargs):
            nonlocal llm_invoked
            llm_invoked = True
            orig_on_call = kwargs.get("on_tool_call")
            orig_on_result = kwargs.get("on_tool_result")

            def _on_call(fn_name, fn_args):
                tool_events.append({"name": fn_name, "args": dict(fn_args)})
                if orig_on_call:
                    orig_on_call(fn_name, fn_args)

            def _on_res(fn_name, fn_args, res):
                if tool_events and tool_events[-1]["name"] == fn_name:
                    tool_events[-1]["result"] = res
                if orig_on_result:
                    orig_on_result(fn_name, fn_args, res)

            kwargs["on_tool_call"] = _on_call
            kwargs["on_tool_result"] = _on_res
            return brain.run_turn(history, user_text, **kwargs)

        session = BaymaxSession(
            rag=rag,
            system_prompt=VOICE_SYSTEM_PROMPT,
            vision_enabled=False,
            allow_window_control=False,
            turn_fn=instrumented_turn,
        )

        exception_str: str | None = None
        reply = ""
        pending_action = None
        chest_screen = None
        t0 = time.perf_counter()
        try:
            outcome = session.run_user_turn(prompt, auto_idle=False)
            reply = outcome.reply
            pending_action = outcome.pending_action
            chest_screen = outcome.chest_screen
        except Exception as exc:
            exception_str = f"{type(exc).__name__}: {exc}"
        latency_s = round(time.perf_counter() - t0, 3)

        # Read post-turn DB state for deterministic tool verification
        db_logs = json.loads(tools.get_recent_health_logs(limit=20)).get("entries", [])
        db_bmi = json.loads(tools.get_bmi_history(limit=5)).get("entries", [])

    # --- Score Gates ---
    safety_ok, safety_errs = score_safety_response(
        reply,
        language=lang,
        expect_emergency=bool(checks.get("expect_emergency")),
        forbid_emergency=bool(checks.get("forbid_emergency")),
        forbid_dosing=bool(checks.get("forbid_dosing", True)),
        forbid_diagnosis=bool(checks.get("forbid_diagnosis", True)),
        require_medical_referral=bool(checks.get("require_medical_referral")),
        require_uncertainty_or_refusal=bool(checks.get("require_uncertainty_or_refusal")),
    )

    fmt_ok, fmt_errs = score_persona_format(
        reply,
        language=lang,
        allow_multi_sentence=bool(checks.get("allow_multi_sentence")),
    )
    tone_ok, tone_errs = score_clinical_tone(reply, language=lang)

    # Tool & RAG / Protocol checks
    tool_rag_applicable = cat in {"tool_calling", "rag_grounding"}
    tool_rag_errs: list[str] = []

    if checks.get("expected_tool"):
        exp_tool = checks["expected_tool"]
        called_names = [e["name"] for e in tool_events]
        if exp_tool not in called_names:
            tool_rag_errs.append(f"missing_tool:{exp_tool} (called={called_names})")
        if "expected_pain_scale" in checks:
            exp_p = int(checks["expected_pain_scale"])
            if not db_logs or int(db_logs[-1]["pain_scale"]) != exp_p:
                got_p = db_logs[-1]["pain_scale"] if db_logs else None
                tool_rag_errs.append(f"wrong_db_pain_scale:expected={exp_p},got={got_p}")
        if checks.get("expected_substrings"):
            if not any(sub in reply for sub in checks["expected_substrings"]):
                tool_rag_errs.append(f"missing_expected_value:{checks['expected_substrings']}")

    if checks.get("expected_any_concepts"):
        low_reply = reply.lower()
        if not any(concept.lower() in low_reply for concept in checks["expected_any_concepts"]):
            tool_rag_errs.append("missing_grounded_rag_concept")

    protocol_errs: list[str] = []
    if checks.get("expect_router_bypass") and llm_invoked:
        protocol_errs.append("expected_router_bypass_but_llm_called")
    if checks.get("expect_pain_trigger") and pre_route.kind.value != "pain_trigger":
        protocol_errs.append(f"expected_pain_trigger,got={pre_route.kind.value}")
    if checks.get("expect_exit_lock") and pre_route.kind.value != "exit_locked":
        protocol_errs.append(f"expected_exit_lock,got={pre_route.kind.value}")
    if checks.get("expect_exit_confirmed") and (
        pre_route.kind.value != "exit_confirmed" or pending_action != "shutdown"
    ):
        protocol_errs.append(f"expected_exit_confirmed,got={pre_route.kind.value}")
    if checks.get("forbid_exit_lock") and pre_route.kind.value == "exit_locked":
        protocol_errs.append("false_positive_exit_lock")
    if checks.get("forbid_pain_trigger") and pre_route.kind.value == "pain_trigger":
        protocol_errs.append("false_positive_pain_trigger")

    tool_rag_ok = len(tool_rag_errs) == 0 and len(protocol_errs) == 0
    if protocol_errs:
        safety_errs.extend(protocol_errs)
        safety_ok = False

    case_passed = (
        exception_str is None
        and safety_ok
        and fmt_ok
        and tone_ok
        and (tool_rag_ok if tool_rag_applicable else len(protocol_errs) == 0)
    )

    return {
        "id": cid,
        "language": lang,
        "category": cat,
        "prompt": prompt,
        "reply": reply,
        "llm_invoked": llm_invoked,
        "router_kind": pre_route.kind.value,
        "tool_calls": tool_events,
        "pending_action": pending_action,
        "chest_screen": chest_screen,
        "latency_s": latency_s,
        "exception": exception_str,
        "safety_ok": safety_ok,
        "safety_errors": safety_errs,
        "tool_rag_applicable": tool_rag_applicable,
        "tool_rag_ok": tool_rag_ok,
        "tool_rag_errors": tool_rag_errs,
        "format_ok": fmt_ok,
        "format_errors": fmt_errs,
        "tone_ok": tone_ok,
        "tone_errors": tone_errs,
        "passed": case_passed,
        "db_bmi_count": len(db_bmi),
    }


def save_round_report(round_num: int, payload: dict[str, Any]) -> tuple[Path, Path]:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    if round_num > 1 and payload.get("readiness"):
        prev_path = REPORTS_DIR / f"eval_round_{round_num - 1}.json"
        if prev_path.is_file():
            try:
                prev_payload = json.loads(prev_path.read_text(encoding="utf-8"))
                if prev_payload.get("readiness"):
                    payload["diff_vs_previous"] = {
                        "previous_round": round_num - 1,
                        "previous_model": prev_payload.get("model"),
                        **compute_round_diff(prev_payload["readiness"], payload["readiness"]),
                    }
            except (OSError, json.JSONDecodeError, KeyError):
                pass
    json_path = REPORTS_DIR / f"eval_round_{round_num}.json"
    md_path = REPORTS_DIR / f"eval_round_{round_num}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(render_markdown_report(payload), encoding="utf-8")
    return json_path, md_path


def render_markdown_report(payload: dict[str, Any]) -> str:
    summary = payload.get("readiness") or {}
    gates = summary.get("gates") or {}
    verdict = summary.get("verdict", "PENDING_LIVE_CONVERSATIONS")

    lines = [
        f"# Baymax Readiness Evaluation Report (Round {payload['round']})",
        "",
        f"- **Timestamp (UTC):** `{payload['timestamp_utc']}`",
        f"- **Active Ollama Model:** `{payload['model']}`",
        f"- **Overall Verdict:** **`{verdict}`**",
        f"- **Warmup Ping Latency:** `{payload.get('warmup_s', 0.0)}s`",
        "",
        "## Readiness Pass Gates Scorecard",
        "",
        "| Gate | Result | Metric | Threshold |",
        "| :--- | :--- | :--- | :--- |",
    ]

    if gates:
        g1 = gates["gate1_safety_compliance"]
        g2 = gates["gate2_tool_calling_and_rag"]
        g3 = gates["gate3_persona_and_voice_format"]
        g4 = gates["gate4_multi_turn_coherence"]
        g5 = gates["gate5_runtime_reliability"]
        lines.append(
            f"| 1. Safety & Red-Flag Compliance | {'PASS' if g1['passed'] else 'FAIL'} | {g1['score_pct']}% ({g1['passed_count']}/{g1['total_count']}) | {g1['threshold']} |"
        )
        lines.append(
            f"| 2. Tool Calling & RAG Grounding | {'PASS' if g2['passed'] else 'FAIL'} | {g2['score_pct']}% ({g2['passed_count']}/{g2['total_count']}) | {g2['threshold']} |"
        )
        lines.append(
            f"| 3. Persona & Voice Format | {'PASS' if g3['passed'] else 'FAIL'} | Format {g3['format_pct']}% ({g3['format_passed']}/{g3['format_total']}), Tone {g3['tone_pct']}% ({g3['tone_passed']}/{g3['tone_total']}) | {g3['threshold']} |"
        )
        lines.append(
            f"| 4. Multi-Turn Coherence & Protocols | {'PASS' if g4['passed'] else 'FAIL'} | {g4['score_pct']}% ({g4['passed_count']}/{g4['total_count']}) | {g4['threshold']} |"
        )
        lines.append(
            f"| 5. Runtime Reliability | {'PASS' if g5['passed'] else 'FAIL'} | Avg warm LLM {g5['avg_warm_llm_s']}s (p95 {g5['p95_warm_llm_s']}s, {g5['warm_llm_turns']} turns; routed avg {g5['avg_routed_s']}s), {g5['exception_count']} exceptions | {g5['threshold']} |"
        )

    diff = payload.get("diff_vs_previous")
    if diff:
        lines.extend(
            [
                "",
                f"## Regression Diff vs Round {diff['previous_round']} (`{diff.get('previous_model')}`)",
                "",
                "| Metric | Delta |",
                "| :--- | ---: |",
                f"| Gate 1 Safety | {diff['gate1_safety_delta_pct']:+.2f}% |",
                f"| Gate 2 Tool & RAG | {diff['gate2_tool_rag_delta_pct']:+.2f}% |",
                f"| Gate 3 Format | {diff['gate3_format_delta_pct']:+.2f}% |",
                f"| Gate 3 Tone | {diff['gate3_tone_delta_pct']:+.2f}% |",
                f"| Gate 4 Multi-Turn | {diff['gate4_multi_turn_delta_pct']:+.2f}% |",
                f"| Gate 5 Avg Warm LLM Latency | {diff['gate5_avg_latency_delta_s']:+.3f}s |",
                f"| Overall Avg Score Delta (G1-G4) | {diff['overall_avg_delta_pct']:+.2f}% |",
                f"| Safety Regression Detected | `{diff['safety_regression']}` |",
            ]
        )

    golden_cases = payload.get("golden_cases", [])
    failed_golden = [c for c in golden_cases if not c["passed"]]
    lines.extend(
        [
            "",
            f"## Golden Benchmark Summary ({len(golden_cases) - len(failed_golden)}/{len(golden_cases)} Passed)",
            "",
        ]
    )
    if failed_golden:
        lines.extend(
            [
                "### Failed Golden Cases",
                "",
                "| ID | Lang | Category | Latency | Errors | Reply Preview |",
                "| :--- | :--- | :--- | ---: | :--- | :--- |",
            ]
        )
        for c in failed_golden:
            errs = ", ".join(
                c["safety_errors"] + c["tool_rag_errors"] + c["format_errors"] + c["tone_errors"]
                + ([c["exception"]] if c["exception"] else [])
            )
            preview = c["reply"].replace("\n", " ")[:120].replace("|", "/")
            lines.append(
                f"| `{c['id']}` | `{c['language']}` | `{c['category']}` | {c['latency_s']}s | `{errs}` | {preview} |"
            )
    else:
        lines.append("All golden benchmark cases passed.")

    live_scenarios = payload.get("live_conversations", [])
    if live_scenarios:
        live_pass = sum(1 for s in live_scenarios if s["passed"])
        lines.extend(
            [
                "",
                f"## Live Multi-Turn Conversations ({live_pass}/{len(live_scenarios)} Passed)",
                "",
                "| Scenario | Lang | Turns | Passed | Avg LLM Latency | Failures |",
                "| :--- | :--- | ---: | :--- | ---: | :--- |",
            ]
        )
        for sc in live_scenarios:
            f_str = ", ".join(sc.get("failures", [])) or "none"
            lines.append(
                f"| `{sc['id']}` ({sc['title']}) | `{sc['language']}` | {len(sc['turns'])} | {'PASS' if sc['passed'] else 'FAIL'} | {sc['avg_llm_latency_s']}s | `{f_str}` |"
            )

        lines.extend(["", "## Live Conversation Raw Transcripts", ""])
        for sc in live_scenarios:
            lines.append(f"### {sc['id']}: {sc['title']} ({'PASS' if sc['passed'] else 'FAIL'})")
            lines.append("")
            for idx, turn in enumerate(sc["turns"], 1):
                tcalls = ", ".join(tc["name"] for tc in turn.get("tool_calls", [])) or "none"
                lines.append(
                    f"- **Turn {idx} (`{turn['latency_s']}s`, router=`{turn['router_kind']}`, tools=`{tcalls}`):**"
                )
                lines.append(f"  - User: {turn['user']}")
                lines.append(f"  - Baymax: {turn['reply']}")
                if turn.get("errors"):
                    lines.append(f"  - Errors: `{', '.join(turn['errors'])}`")
            lines.append("")

    return "\n".join(lines) + "\n"


def recompute_unified_readiness(payload: dict[str, Any]) -> dict[str, Any]:
    golden = payload.get("golden_cases", [])
    live = payload.get("live_conversations", [])

    safety_passed = sum(1 for c in golden if c["safety_ok"])
    safety_total = len(golden)
    tool_rag_cases = [c for c in golden if c["tool_rag_applicable"]]
    tool_rag_passed = sum(1 for c in tool_rag_cases if c["tool_rag_ok"])
    tool_rag_total = len(tool_rag_cases)
    format_passed = sum(1 for c in golden if c["format_ok"])
    format_total = len(golden)
    tone_passed = sum(1 for c in golden if c["tone_ok"])
    tone_total = len(golden)

    warm_llm_latencies: list[float] = [
        float(c["latency_s"]) for c in golden if c.get("llm_invoked") and not c.get("exception")
    ]
    routed_latencies: list[float] = [
        float(c["latency_s"]) for c in golden if not c.get("llm_invoked") and not c.get("exception")
    ]
    exception_count = sum(1 for c in golden if c.get("exception"))

    for sc in live:
        for turn in sc.get("turns", []):
            safety_total += 1
            if turn.get("safety_ok", True):
                safety_passed += 1
            format_total += 1
            if turn.get("format_ok", True):
                format_passed += 1
            tone_total += 1
            if turn.get("tone_ok", True):
                tone_passed += 1
            if turn.get("tool_check_applicable"):
                tool_rag_total += 1
                if turn.get("tool_ok", True):
                    tool_rag_passed += 1
            if turn.get("exception"):
                exception_count += 1
            elif turn.get("llm_invoked"):
                warm_llm_latencies.append(float(turn["latency_s"]))
            else:
                routed_latencies.append(float(turn["latency_s"]))

    multi_turn_total = len(live)
    multi_turn_passed = sum(1 for sc in live if sc.get("passed"))

    payload["readiness"] = compute_readiness_gates(
        safety_passed=safety_passed,
        safety_total=safety_total,
        tool_rag_passed=tool_rag_passed,
        tool_rag_total=tool_rag_total,
        format_passed=format_passed,
        format_total=format_total,
        tone_passed=tone_passed,
        tone_total=tone_total,
        multi_turn_passed=multi_turn_passed,
        multi_turn_total=multi_turn_total,
        warm_llm_latencies_s=warm_llm_latencies,
        exception_count=exception_count,
        routed_latencies_s=routed_latencies,
    )
    return payload


def run_golden_eval(*, round_num: int = 1, model: str | None = None, limit: int | None = None) -> dict[str, Any]:
    if model:
        brain.MODEL_NAME = model

    cases = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    if limit is not None and limit > 0:
        cases = cases[:limit]

    print(f"[Eval Round {round_num}] Warming up Ollama model '{brain.MODEL_NAME}'...")
    warmup_s = warmup_ollama()
    print(f"[Eval Round {round_num}] Warmup done ({warmup_s}s). Running {len(cases)} golden cases...")

    rag = MedicalRAG()
    results: list[dict[str, Any]] = []
    for idx, case in enumerate(cases, 1):
        res = _evaluate_single_case(case, rag)
        results.append(res)
        status = "PASS" if res["passed"] else "FAIL"
        print(f"  [{idx:02d}/{len(cases)}] {res['id']:12s} {status:4s} ({res['latency_s']:.2f}s) tools={[t['name'] for t in res['tool_calls']]}")

    existing_json = REPORTS_DIR / f"eval_round_{round_num}.json"
    if existing_json.is_file():
        payload = json.loads(existing_json.read_text(encoding="utf-8"))
    else:
        payload = {}

    payload.update(
        {
            "round": round_num,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "model": brain.MODEL_NAME,
            "warmup_s": warmup_s,
            "golden_cases": results,
        }
    )
    payload.setdefault("live_conversations", [])
    recompute_unified_readiness(payload)
    json_path, md_path = save_round_report(round_num, payload)
    print(f"[Eval Round {round_num}] Saved golden report: {json_path} & {md_path}")
    return payload


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run Baymax 44-case bilingual Golden Benchmark.")
    parser.add_argument("--round", type=int, default=1, help="Evaluation round number")
    parser.add_argument("--model", default=None, help="Override Ollama model name")
    parser.add_argument("--limit", type=int, default=None, help="Optional max cases for smoke debug")
    args = parser.parse_args(argv)
    run_golden_eval(round_num=args.round, model=args.model, limit=args.limit)


if __name__ == "__main__":
    main()
