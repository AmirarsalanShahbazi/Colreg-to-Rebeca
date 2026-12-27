"""Single-invocation verification gate: RMC → vacuity → mutation."""

from __future__ import annotations

# Permit both python -m and direct script invocation from any working directory.
import sys
from pathlib import Path
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict

if __package__ or TYPE_CHECKING:
    from .run_rmc import run_rmc_detailed, _write_json_artifact
    from .vacuity_checker import check_vacuity
    from .mutation_engine import MutationEngine, run_mutants, write_mutation_artifact
    from .utils import safe_path
    from .output_policy import step_artifact_path
else:
    from run_rmc import run_rmc_detailed, _write_json_artifact
    from vacuity_checker import check_vacuity
    from mutation_engine import MutationEngine, run_mutants, write_mutation_artifact
    from utils import safe_path
    from output_policy import step_artifact_path

_MUTATION_SCORE_THRESHOLD = 80.0


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------

def checker_status(compiled, rmc_outcome, attempt):
    if not compiled:
        return "compilation_failed" if rmc_outcome == "cpp_compile_failed" else "verification_failed"
    execution = attempt.get("model_out", {})
    if execution.get("error") or execution.get("exit_code") != 0 or execution.get("executed") is not True:
        return "execution_failed"
    return {"satisfied": "satisfied", "cex": "violated"}.get(attempt.get("verification_outcome"), "unknown")


def positive_seconds(value):
    seconds = int(value)
    if seconds <= 0:
        raise argparse.ArgumentTypeError("Timeout must be positive")
    return seconds


def run_verification_gate(
    jar: str,
    model: str,
    property_file: str,
    rule_id: str,
    output_dir: str,
    rmc_timeout: int = 120,
    vacuity_timeout: int = 60,
    max_mutants: int = 50,
    mutation_timeout: int = 600,
    seed: int = 42,
    skip_vacuity: bool = False,
    skip_mutation: bool = False,
    model_out_timeout_seconds: int = 30,
    model_out_retry_timeout_seconds: int | None = None,
) -> Dict[str, Any]:
    """Run RMC, vacuity, and mutation and return all results in one dict.

    Semantic satisfaction is required for verified/passes_gate. Secondary checks
    require a compiled model with an available semantic baseline. Disabled,
    not-run and unknown optional checks are represented separately.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Phase 0 — RMC
    # ------------------------------------------------------------------
    rmc_result = run_rmc_detailed(
        jar=jar,
        model=model,
        property_file=property_file,
        output_dir=str(out / "rmc"),
        timeout_seconds=rmc_timeout,
        run_model_outcome=True,
        model_out_timeout_seconds=model_out_timeout_seconds,
        model_out_retry_timeout_seconds=model_out_retry_timeout_seconds,
    )

    exit_code: int = rmc_result.get("rmc_exit_code", 1)
    compiled = exit_code == 0 and rmc_result.get("cpp_compile_ok") is True
    baseline_status = checker_status(compiled, rmc_result.get("rmc_outcome"), rmc_result)
    retry = rmc_result.get("checker_retry")
    rmc_result["baseline_verification_status"] = baseline_status
    if retry is not None:
        retry["verification_status"] = checker_status(compiled, rmc_result.get("rmc_outcome"), retry)
    status = retry["verification_status"] if retry else baseline_status
    outcome = (retry or rmc_result).get("verification_outcome", "unknown")
    verified = status == "satisfied"

    payload: Dict[str, Any] = {
        "verified": verified,
        "verification_status": status,
        "verification_outcome": outcome,
        "optional_checks": {
            "vacuity": "disabled" if skip_vacuity else "not_run",
            "mutation": "disabled" if skip_mutation else "not_run",
        },
        "rmc_exit_code": exit_code,
        "rmc_details": rmc_result,
        "vacuity_status": None,
        "mutation_score": None,
        "mutation_details": None,
        "passes_gate": False,
    }

    if not compiled or status in ("unknown", "execution_failed"):
        # No trustworthy baseline is available for secondary checks.
        return payload

    # ------------------------------------------------------------------
    # Phase 1 — Vacuity
    # ------------------------------------------------------------------
    vacuity_passed = skip_vacuity
    mutation_passed = skip_mutation
    if not skip_vacuity:
        vacuity_result = check_vacuity(
            jar=jar,
            model=model,
            property_file=property_file,
            output_dir=str(out / "vacuity"),
            timeout_seconds=vacuity_timeout,
            assertion_id=rule_id,
            rule_id=rule_id,
        )
        payload["vacuity_status"] = vacuity_result
        is_vacuous = vacuity_result.get("is_vacuous")
        vacuity_passed = is_vacuous is False
        payload["optional_checks"]["vacuity"] = (
            "unknown" if is_vacuous is None else "passed" if vacuity_passed else "failed"
        )

    # ------------------------------------------------------------------
    # Phase 2 — Mutation (always runs when model is parseable)
    # ------------------------------------------------------------------
    if not skip_mutation:
        engine = MutationEngine()
        model_content = Path(model).read_text(encoding="utf-8")
        prop_content = Path(property_file).read_text(encoding="utf-8")

        mutations = (
            engine.mutate_model(model_content, rule_id) + engine.mutate_property(prop_content, rule_id)
        )

        kill_stats = run_mutants(
            mutations=mutations,
            jar=jar,
            model_path=Path(model),
            property_path=Path(property_file),
            timeout_seconds=60,
            max_mutants=max_mutants,
            total_timeout=mutation_timeout,
            seed=seed,
        )

        mutation_out = out / "mutation_killrun.json"
        write_mutation_artifact(mutation_out, {"rule_id": rule_id, "kill_stats": kill_stats})

        score: float = kill_stats.get("mutation_score", 0.0)
        payload["mutation_score"] = score
        payload["mutation_details"] = kill_stats
        comparable = (kill_stats.get("baseline_outcome") == "satisfied" and kill_stats.get("total_run", 0) > 0 and kill_stats.get("errors", 0) == 0 and not kill_stats.get("budget_exceeded", False))
        mutation_passed = comparable and score >= _MUTATION_SCORE_THRESHOLD
        payload["optional_checks"]["mutation"] = (
            "unknown" if not comparable else "passed" if mutation_passed else "failed"
        )
    else:
        score = 0.0

    # ------------------------------------------------------------------
    # Gate result
    # ------------------------------------------------------------------
    payload["passes_gate"] = (
        verified and vacuity_passed and mutation_passed
    )

    return payload


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _write_atomic(path: Path, data: Dict[str, Any]) -> None:
    _write_json_artifact(path, data)


def _main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="RMC + vacuity + mutation in one call"
    )
    parser.add_argument("--jar", required=True, help="Path to rmc.jar")
    parser.add_argument("--model", required=True, help="Path to .rebeca file")
    parser.add_argument("--property", required=True, help="Path to .property file")
    parser.add_argument("--rule-id", required=True, help="Rule identifier (e.g. Rule-22)")
    parser.add_argument("--output-dir", required=True, help="Directory for verification artefacts")
    parser.add_argument("--base-dir", default="output", help="Pipeline base dir for artifacts (default: output)")
    parser.add_argument("--output-file", metavar="PATH", help="Also write JSON result atomically to PATH")
    parser.add_argument("--output-json", action="store_true", help="Print JSON result to stdout")
    parser.add_argument("--rmc-timeout", type=int, default=120)
    parser.add_argument("--model-out-timeout-seconds", type=positive_seconds, default=30)
    parser.add_argument("--model-out-retry-timeout-seconds", type=positive_seconds)
    parser.add_argument("--scenario-plan", type=Path, help="Check scenario assertion and reachability evidence")
    parser.add_argument("--vacuity-timeout", type=int, default=60)
    parser.add_argument("--max-mutants", type=int, default=50)
    parser.add_argument("--mutation-timeout", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)

    parser.add_argument("--vacuity", dest="vacuity", action="store_true", default=False,
                        help="Enable vacuity checking (default: off)")
    parser.add_argument("--no-vacuity", dest="vacuity", action="store_false",
                        help="Skip vacuity checking")
    parser.add_argument("--mutation", dest="mutation", action="store_true", default=False,
                        help="Enable mutation-based testing (default: off)")
    parser.add_argument("--no-mutation", dest="mutation", action="store_false",
                        help="Skip mutation-based testing")

    args = parser.parse_args(argv)

    jar = str(safe_path(args.jar))
    model = str(safe_path(args.model))
    prop = str(safe_path(args.property))
    plan = None
    if args.scenario_plan:
        if args.mutation or args.vacuity:
            parser.error("Scenario coverage uses direct antecedent queries and cannot be combined with optional checks")
        from verification.scenario_coverage import prove_coverage, validate_plan
        plan = json.loads(args.scenario_plan.read_text())
        validate_plan(plan, model, prop)

    skip_vacuity = not args.vacuity
    skip_mutation = not args.mutation

    result = run_verification_gate(
        jar=jar,
        model=model,
        property_file=prop,
        rule_id=args.rule_id,
        output_dir=args.output_dir,
        rmc_timeout=args.rmc_timeout,
        model_out_timeout_seconds=args.model_out_timeout_seconds,
        model_out_retry_timeout_seconds=args.model_out_retry_timeout_seconds,
        vacuity_timeout=args.vacuity_timeout,
        max_mutants=args.max_mutants,
        mutation_timeout=args.mutation_timeout,
        seed=args.seed,
        skip_vacuity=skip_vacuity,
        skip_mutation=skip_mutation,
    )
    if plan is not None:
        coverage = prove_coverage(plan, result, jar, model, Path(args.output_dir), args.rmc_timeout)
        _write_atomic(Path(args.output_dir) / "guard_coverage.json", coverage)
        if (result['verification_status'] == 'satisfied'
                and any(row['reachability'] != 'reachable' or row['assertion_outcome'] != 'satisfied'
                        for row in coverage.values())):
            result['verification_status'] = 'unknown'
            result['verified'] = result['passes_gate'] = False
        if result['verification_status'] == 'violated' and not any(
            row['assertion_outcome'] == 'violated' for row in coverage.values()
        ):
            result['verification_status'] = 'unknown'

    # Always write the canonical pipeline artifact — no LLM handover needed.
    artifact_path = step_artifact_path(args.rule_id, "verification", Path(args.base_dir))
    _write_atomic(artifact_path, result)

    if args.output_file:
        _write_atomic(Path(args.output_file), result)

    if args.output_json:
        print(json.dumps(result, indent=2))
    else:
        print(json.dumps({"status": "ok", "passes_gate": result["passes_gate"], "artifact": str(artifact_path)}))


def main(argv: list[str] | None = None) -> int | None:
    from scripts.utilities.stage_cli import managed_main
    return managed_main('verification', argv, _main)


if __name__ == "__main__":
    raise SystemExit(main())
