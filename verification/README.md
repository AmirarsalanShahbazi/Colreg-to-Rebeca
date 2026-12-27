# Rebeca verification tools

Modules live in `verification/`. They support package imports
and direct CLI execution. Run a CLI with `--help` for its complete options.
No LLM is needed to execute them. Python 3.10+, Java 11+, g++, and RMC are required.

- `run_rmc.py`: parse, generate C++, compile; optionally execute the checker and
  parse its exported result. Exit 0 alone means parse/compile success.
- `rmc_result_parser.py`: XML/text semantic results (`satisfied`, `cex`, `unknown`).
- `rmc_resolver.py`: environment variables, legacy markers, portable JAR locations.
- `verify_gate.py`: semantic verdict plus optional vacuity/mutation diagnostics.
- `mutation_engine.py`: deterministic mutation generation and bounded execution.
- `vacuity_checker.py`: legacy negated-expression comparison heuristic.
- `output_policy.py`: shared artifact paths; old numbered paths remain compatible.
- `utils.py`: path normalization and executable helpers, not a security sandbox.

```bash
python verification/verify_gate.py \
  --jar "$RMC_JAR" --model model.rebeca --property model.property \
  --rule-id Rule22 --output-dir output/Rule22/run01 --output-json
```

Append `--vacuity --mutation` to enable optional diagnostics (CLI defaults: off).
`verified` requires semantic satisfaction. Unknown, execution failures and
counterexamples never pass. `optional_checks` distinguishes disabled, not_run,
unknown, passed and failed. `schemas/verification.schema.json` defines the output.
`--output-file` writes an atomic JSON artifact; stdout in JSON mode contains JSON
only and diagnostics go to stderr. The gate also writes
`output/work/<rule_id>/verification.json` under the selected `--base-dir`.

Use dedicated output directories. Keep final research inputs and selected evidence
in `inputs/` and `experiments/`; generated builds belong in ignored `output/`.
See README for JAR discovery and installation; config is reference documentation,
not automatically loaded. Scoring, reporting and the new upstream stages are not
implemented in this checkout.

Managed per-rule mode: `python -m verification.verify_gate --rule Rule22a`.
It publishes small completed results to experiments/Rule22a/verification and
retains generated C++, executables and logs in ignored output/work. It uses the
existing gate unchanged; unknown/execution-failed attempts preserve last success.
See ../experiments/README.md for hash-based freshness and publication semantics.
This document is technical documentation, never automatically injected into an
LLM prompt. Low-level explicit-output CLI modes remain available for scratch work.

## Static scenario Verification

Use the Coordinator's `--verification-scenarios` flag with a fresh experiment
root. It is mutually exclusive with the legacy `--scenario` option. Once
Synthesis publishes a Property, the host receives at most one fresh
`verification_agent` checkpoint. The normal resume command takes the response
defined by `schemas/verification-scenarios.schema.json`. Reuse mode can reuse a
compatible validated plan and its completed cases.

The plan records exact clause quotes, source-based expectations, rationales,
typed assignments and unresolved goals. Validation allows up to 24 distinct
case models. Existing input overrides are restricted to simple, isolated
constructor initializers. New independent observations are set per instance
before the constructor body executes. Supported deferred relationships use
Boolean operands and initialize at constructor completion. No runtime updates
are inserted. Numeric assignments require supported matching units and do not
imply conversions.

Every case uses the pinned checker, the existing gate and one unchanged
Property. The plan is saved as `scenario_verification_plan.json`. Case models,
gate results, available XML and diagnostics, and the coverage summary are under
`scenario_verification/`. Violating cases can match a scenario's expectation.
Missing goals, unexpected outcomes, and checker failures remain visible.
Coverage is calculated from supported initial constructor values and does not
measure runtime guard reachability or vacuity. The source expectations are
agent interpretations traceable to the clause.

Static scenarios default to 120 seconds for the checker and one 300-second
retry on checker timeout. Use `--model-out-timeout-seconds` and
`--model-out-retry-timeout-seconds` on the Coordinator or standalone gate to
set those limits. The standard gate defaults to 30 seconds and enables a retry
only when a retry timeout is supplied. Java generation keeps its own limit.

A timeout retry uses the executable from that case's successful compilation.
The baseline and retry retain separate checker evidence. Results record Java
generation, C++ compilation, and baseline and retry checker durations. The
scenario summary reports baseline and effective verdicts and labels
**initial-state coverage** separately from runtime guard reachability and
vacuity. The planner sees a compact projection of model evidence. The full
model and Property remain the inputs to deterministic verification.

For static verification, an operator can supply a separate JSON file through
`--verification-unit-assumptions`. For example:

```json
{"Ship.ship_length": "metres"}
```

The deterministic API accepts the same mapping as the `unit_assumptions`
keyword to `static_scenarios.prepare`. The configuration is supplied outside
the specialist response and recorded in coverage as user-provided, alongside
the unchanged original assessments. Assumptions only apply to existing
numeric Property fields with unknown model units and a matching regulatory
unit. Scenario assignments must use that same unit. The Property and its
thresholds are left intact.
