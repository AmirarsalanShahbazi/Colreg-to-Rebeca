# G1 Evaluation v2 Report (Rules 28, 29, 30, 33, 34)

- **Branch:** `feature/g1-pipeline-v2` (based on `origin/main` commit `39b0a22`)
- **Output directory:** `output/g1_eval_v2/experiments/` (v1 baseline in `output/g1_eval/` preserved untouched)
- **Model:** `inputs/rebeca/original_model.rebeca` — **unmodified** (SHA-256 `cb1bd2ae7a1c9637785c9d7f55d5bc6224299ea3d8d1795b77a6197580a8bc66`, matches `tests/integration/preservation.json`)
- **Ambiguity analysis:** [G1_ambiguity_analysis.md](file:///d:/Colreg-to-Rebeca/docs/colreg/G1_ambiguity_analysis.md)
- **Actual content diff:** 20 files changed (`+385/-54`, excluding CRLF→LF working-tree normalization) plus `.gitattributes` and `docs/colreg/`

---

## 1. Summary of Previous G1 Results (v1 Baseline)

In v1 (`output/g1_eval/experiments/`, run on `39b0a22`):
- **8 `partial`**, **4 `failed`** (`Rule29_a_i` at `binding`, `Rule29_b`/`Rule33_a`/`Rule33_b` at `rebinding`).
- **2 `.property` files generated** (`Rule30_d_i`, `Rule30_d_ii`), **both** relying exclusively on external `input_*` variables.
- **`rebeca_understanding`:** skipped/missing across all 12 runs; standalone test patch (`9,116` tokens) exceeded `DEFAULT_OUTPUT_TOKENS = 8,192`, and `test_enriched.diagnostics.json` recorded 21 rejections (18 `Unassociated documented evidence`, 1 `Unassociated unit evidence for FIELD_OF_VIEW`, 1 method-evidence rejection, 1 quote mismatch).
- **RMC verification:** `0/12` executed (skipped due to external state markers or missing properties).
- **Windows pytest:** Earlier v1 report cited `401 passed, 32 failed, 26 skipped`; our local `.venv` pre-fix baseline measured **`391 passed, 50 failed, 18 skipped`** in `30.09s`.

---

## 2. Root Causes Identified

1. **Architecture gap vs. refinement mechanism:** `scripts/synthesis/observation_refinement.py` never modifies `inputs/rebeca/original_model.rebeca`. It produces either:
   - `obs_*` (`kind: 'derived'`): Boolean combinations over existing, constructor-initialized Boolean actor fields with supporting comments or runtime writes (`observation_sites`), or
   - `input_*` (`kind: 'independent'`): uninitialized scalar declarations marked with `// COLREG external state requires Verification inputs` (`EXTERNAL_STATE_MARKER`), which cause `verification/utils.py::requires_verification_inputs()` to return `True` and `pipeline.py` to skip RMC.
   `scripts/synthesis/refinement.py` similarly adds only fixed constructor-derived `refined_*` variables. Neither stage synthesizes new runtime behavior or physical/operational state machines.
2. **Rule29_a_i (`binding` crash):** Agent bound numeric requirement `stmt02` (`== 2 lights`) to Boolean `Ship.allround_light_on`, which `scripts/binding/semantic_binding.py` properly rejected with `State variable type is incompatible with the extracted scalar constraint`.
3. **Rule29_b (`rebinding` crash):** `scripts/synthesis/observation_refinement.py::validate_rebinding` required `boolean_predicates` on Boolean refinement targets, while `scripts/binding/semantic_binding.py::validate_boolean_predicates` forbade any non-empty `limitations` even on uninitialized external `input_*` fields.
4. **Rule33_a (`rebinding` conflict + `'exception'` role):** `semantic_binding.expected_keys()` grouped `stmt04`+`stmt11` (`bell_provision`) and `stmt06`+`stmt12` (`gong_provision`) by `(entity, concept)`, while `observation_refinement.prepare()` emitted separate per-statement targets and `validate_rebinding()` required single-statement bindings. Additionally, during live v2 rebinding, `semantic_binding.py::validate_boolean_predicates` omitted `'exception'` from its allowed statement roles (`('scope', 'condition', 'obligation', 'prohibition')`).
5. **Rule33_b (`rebinding` crash):** `observation_refinement.py::validate_rebinding` hardcoded `value: True`, rejecting the semantically correct `value: False` polarity for `"if she does not"` (`stmt03`).
6. **Optional `rebeca_understanding` fallback & budget:** `scripts/extraction/rebeca_understanding.py` defaulted `DEFAULT_OUTPUT_TOKENS = 8_192`, and `scripts/coordinator/pipeline.py` silently swallowed optional-stage exceptions without emitting stderr warnings or CLI-visible `warnings`.
7. **Understanding merge gaps:** `agents/rebeca_understanding_agent.md` did not state that `basis: "documented"` requires a source comment (`//` or `/* ... */`), causing 18 rejections on bare declarations; `scripts/extraction/rebeca_enrichment_merge.py::SourceEvidence.variable_evidence` could not trace `FIELD_OF_VIEW` passed into `scanObstacles(..., fov, ...)` when checking `int half_fov = round((double)fov/2.0);`.
8. **Cross-platform Windows failures:** CRLF checkouts broke raw SHA-256 checks (`preservation.json`, `manifest.csv`), `verification/utils.py` resolved `ALLOWED_BASE = Path("/").resolve()` to `D:\` (rejecting temp files on `C:\`), `tests/verification/test_vacuity_checker.py` hardcoded `/tmp`, `tests/synthesis/test_synthesis.py` checked POSIX `0o700`/`0o600`/`0o400` modes, `tests/integration/test_observation_refinement.py` assumed `/` separators, and `scripts/utilities/experiment_store.py::atomic_json` lacked `newline='\n'` (causing a 1-token Windows `\r\n` discrepancy between `read_text()` and `read_bytes()`).

---

## 3. Architecture & Decision on `original_model.rebeca`

`inputs/rebeca/original_model.rebeca` is SHA-256-pinned in `tests/integration/preservation.json` and referenced by baseline rules (`Rule19ab`, `Rule22a`, `Rule23a`). Per the investigation:
- **Existing on `Ship`:** `ship_length`, `ship_width`, `ship_draught` (no `@unit` comments; `MapServer` divides `s_length` by `SCALING_FACTOR = 100` at lines 1067/1239 while `main` passes `12` and `10`), `vessel_type_powerdriven`, `engine_on`, `restricted_visibility`, and 6 light triplets (`masthead_light`, `side_light`/`side_light_on`, `stern_light`, `towing_light`, `signal_light`, `allround_light`/`allround_light_on`) — **all statically initialized to `true` in constructor with zero runtime writes**.
- **Missing concepts:** `constrained_by_draught`, `pilotage_duty`, `at_anchor`, `made_fast_to_shore`, `aground`, light colors/counts/vertical arrangements/mounting positions, ball/cylinder day shapes, whistle/bell/gong equipment, and whistle separation distance.
- **Decision:** **`inputs/rebeca/original_model.rebeca` was NOT modified.** Under the current architecture, these unmodeled domain concepts are honestly represented as external `input_*` verification inputs rather than inventing ungrounded operational state machines or fake runtime behavior.

---

## 4. Fixes Implemented

| Area | File & Function | Change |
|---|---|---|
| **3.1 Type compatibility** | `agents/semantic_binding_agent.md` (synced to `.opencode/agents/` & `tests/integration/preservation.json`) | Explicitly forbids binding numeric constraints to Boolean variables (and vice versa); routes incompatible concepts to `unresolved_concepts`. Validator in `scripts/binding/semantic_binding.py` kept strict. |
| **3.2 External input limitations** | `scripts/binding/semantic_binding.py` (`is_external_input_field`, `validate_boolean_predicates`) | Allows `limitations` alongside `boolean_predicates` **only** for uninitialized external `input_*` fields; normal model fields remain strictly rejected. |
| **3.3 Repeated `(entity, concept)`** | `scripts/synthesis/observation_refinement.py` (`prepare`, `validate_rebinding`), `scripts/binding/semantic_binding.py` (`validate_boolean_predicates`) | Groups unresolved non-component targets sharing `(entity, concept)` when `(value_kind, unit)` match (rejecting conflicting kinds/units into `unavailable`); adds `'exception'` to allowed `boolean_predicates` roles. |
| **3.4 Negative Boolean polarity** | `scripts/synthesis/observation_refinement.py` (`validate_rebinding`) | Supports both `true` and `false` `boolean_predicates` for `kind == 'independent'` (`input_*`) fields; keeps `derived` (`obs_*`) positive-only and `definition_bindings` inversion check intact. |
| **3.5 Fallback visibility & budget** | `scripts/extraction/rebeca_understanding.py` (`DEFAULT_OUTPUT_TOKENS`), `scripts/coordinator/pipeline.py` (`request`, `report`, `advance`) | Raised `DEFAULT_OUTPUT_TOKENS` from `8_192` to `16_384` (configurable via CLI). Optional fallback now prints `WARNING:` to stderr, records `error_type`, and surfaces `warnings` in handoff/final CLI JSON and `coordinator_report.json`. |
| **3.6 Understanding & merge** | `agents/rebeca_understanding_agent.md`, `scripts/extraction/rebeca_enrichment_merge.py` (`_build_param_flows`, `_constant_params_for`, `variable_evidence`) | Documented comment requirement for `basis: "documented"` vs. `inferred`. Added conservative unambiguous constant-to-parameter flow tracing (ignoring self-forwarding and rejecting shadowed/multi-constant parameters). |
| **3.7 Cross-platform Windows** | `.gitattributes`, `verification/utils.py` (`safe_path`), `scripts/utilities/experiment_store.py` (`atomic_json`), `tests/verification/test_vacuity_checker.py`, `tests/synthesis/test_synthesis.py`, `tests/integration/test_observation_refinement.py` | Enforced LF checkouts and normalized 267 tracked CRLF→LF files; allowed multi-drive local roots on Windows when default `ALLOWED_BASE` is unchanged; used `tempfile.gettempdir()` and guarded `/tmp` checks; guarded POSIX `0o700`/`0o600`/`0o400` asserts on Windows while verifying writability/read-only state; normalized path separators with `Path.as_posix()`; added `newline='\n'` to `atomic_json`. |
| **4. Shared definitions** | `inputs/colreg/definitions/links.json` | Linked `"G1/Rule29/29_a_ii.txt": ["rule_3_i"]`. No invented definitions added for `Rule 23`, `Rule 30`, `Annex III`, `Rule 33(a)`, `Rule 20`, or `subparagraph (i)`. |

Regression tests added in `tests/binding/test_semantic_binding.py`, `tests/integration/test_observation_refinement.py`, `tests/integration/test_rebeca_understanding.py`, `tests/extraction/test_rebeca_understanding.py`, and `tests/integration/test_shared_colreg_definitions.py`.

---

## 5. `rebeca_understanding` v2 Results

Executed live via native `rebeca_understanding_agent` (`Model: "inherit"`) on `Rule28_main`, then merged identically across all 12 subsets (`--rebeca-understanding required`):
- **Output size:** **`9,437` exact `o200k_base` tokens** (36,059 bytes) — would have failed v1's `8,192` limit, passed v2's `16,384` limit.
- **`Unassociated documented evidence` rejections:** **`0`** (down from **`18`** in v1).
- **`FIELD_OF_VIEW` unit inference (`degrees`, `quantity: angle`, line 961 `int half_fov = round((double)fov/2.0);`):** **ACCEPTED** in `enriched.json`.
- **Remaining rejections:** `10` strict update/guard lexical checks (3 `Expected one matching operation`, 4 `Guard does not lexically enclose`, 2 `Unsupported assignment dependency`, 1 actor interaction guard). No unsupported evidence was accepted.

---

## 6. Test Results Before and After

| Run | Passed | Failed | Skipped | Duration |
|---|---:|---:|---:|---|
| Earlier v1 report (`39b0a22`) | 401 | 32 | 26 | — |
| Local pre-fix baseline (`.venv`, `39b0a22`) | 391 | 50 | 18 | 30.09s |
| **Post-fix final (`.venv`, `feature/g1-pipeline-v2`)** | **446** | **0** | **18** | **43.47s** |

`python scripts/utilities/sync_agents.py --check` exited 0.

---

## 7. Comparison Table: All 12 G1 Subsets (v1 vs. v2)

> Note on evaluation execution: `colreg_extraction` ran fresh via native subagent for `Rule29_a_ii` (newly linked to `rule_3_i`); the other 11 unchanged subsets reused their validated v1 `colreg_extraction.json`. `rebeca_understanding` ran fresh once against `original_model.rebeca` and its validated `patch.json` merged into all 12 runs. `binding`, `model_refinement`, and `rebinding` ran fresh via native subagents (`Model: "inherit"`) for all 12 subsets; `synthesis` ran fresh via native subagents for all 5 property-generating subsets, and schema-valid `context`/`unresolved` responses were finalized for the 7 `NO_PROP` subsets. After the 1-line `'exception'` role fix in `semantic_binding.py`, affected runs were deterministically replayed against the updated code hash so all 12 reports match current source.

| Subset | v1 Status (stop stage) | v2 Status | v2 `binding` | v2 `refinement` / `rebinding` | v2 `model.property` | Model State Refs | External `input_*` Vars in Property | RMC |
|---|---|---|---|---|---|---|---|---|
| `Rule28_main` | `partial` (no prop) | `partial` | `partial` | ok / ok | **Yes** (2 assertions) | **None** | `input_constrained_by_draught`, `input_three_red_allround_lights_or_cylinder_exhibited` | `skipped` |
| `Rule29_a_i` | **`failed` (`binding`)** | `partial` | `partial` | ok / ok (`int`) | **Yes** (6 assertions) | **None** | `input_engaged_on_pilotage_duty`, `input_all_round_lights_count`, `input_upper_all_round_light_white`, `input_lower_all_round_light_red` | `skipped` |
| `Rule29_a_ii` | `partial` (no prop) | `partial` | **`ok`** (`rule_3_i`) | ok / ok | No | — | — (`input_at_anchor`, `input_made_fast_to_shore`, `input_aground`, `input_pilotage_duty` generated in refinement) | `skipped` |
| `Rule29_a_iii` | `partial` (no prop) | `partial` | `partial` | ok / ok | No | — | — | `skipped` |
| `Rule29_b` | **`failed` (`rebinding`)** | `partial` | `partial` | ok / ok | No | — | — | `skipped` |
| `Rule30_a_i` | `partial` (no prop) | `partial` | `partial` | ok / ok | No | — | — | `skipped` |
| `Rule30_a_ii` | `partial` (no prop) | `partial` | `partial` | ok / ok | No | — | — | `skipped` |
| `Rule30_d_i` | `partial` (prop) | `partial` | `partial` | ok / ok | **Yes** (2 assertions) | **None** | `input_vessel_aground`, `input_all_round_red_lights` | `skipped` |
| `Rule30_d_ii` | `partial` (prop) | `partial` | `partial` | ok / ok | **Yes** (4 assertions) | **None** | `input_vessel_aground`, `input_ball_count`, `input_ball_arrangement` | `skipped` |
| `Rule33_a` | **`failed` (`rebinding`)** | `partial` | `partial` | ok / ok (grouped) | **Yes** (2 assertions) | **`s1.ship_length`, `s2.ship_length`** | `input_has_whistle` | `skipped` |
| `Rule33_b` | **`failed` (`rebinding`)** | `partial` | `partial` | ok / ok (`value: false`) | No | — | — | `skipped` |
| `Rule34_f` | `partial` (no prop) | `partial` | `partial` | ok / ok | No | — | — | `skipped` |

**Totals:** v1 had `8 partial, 4 failed, 2 properties (0 model-state refs), 0 RMC runs`. v2 has **`12 partial, 0 failed, 5 properties (1 hybrid referencing real `Ship.ship_length`), 0 RMC runs`**.

---

## 8. Property Quality Assessment

**None of the 5 generated Properties is ready for unmodified Rebeca model verification or RMC execution**, because every one declares `EXTERNAL_STATE_MARKER` (`input_*` uninitialized external inputs).

| Property | Exact `s1`/`s2` Variable Refs | Quality Classification | Assessment |
|---|---|---|---|
| `Rule28_main` | `input_constrained_by_draught`, `input_three_red_allround_lights_or_cylinder_exhibited` | **Invalid / semantically incomplete (over-constrained) & provisional** | Turns permissive **`"may"`** into mandatory implication `constrained -> exhibited`! External inputs only; omits Rule 23 lights & `"where best seen"`. (Explicitly flagged in `synthesis/report.json` `unresolved`.) |
| `Rule29_a_i` | `input_all_round_lights_count`, `input_engaged_on_pilotage_duty`, `input_lower_all_round_light_red`, `input_upper_all_round_light_white` | **Provisional: external inputs only** | Cleanly fixes v1's numeric→boolean binding bug (`count == 2`), and captures upper white / lower red predicates, but references zero original `Ship` state and leaves `"at or near the masthead"` and `"in a vertical line"` unresolved. |
| `Rule30_d_i` | `input_all_round_red_lights`, `input_vessel_aground` | **Provisional: external inputs only (missing Rule 20 day/night context)** | Captures `aground -> red_lights == 2`, but lacks day/night scoping from Rule 20 (absent from G1), Rule 30(a)/(b), and `"where best seen"`. |
| `Rule30_d_ii` | `input_ball_arrangement`, `input_ball_count`, `input_vessel_aground` | **Provisional: external inputs only (missing Rule 20 day/night context)** | Captures `aground -> ball_count == 3` and vertical arrangement, but lacks day/night scoping from Rule 20 (absent from G1), Rule 30(a)/(b), and `"where best seen"`. |
| `Rule33_a` (`stmt02` only) | **`ship_length`**, `input_has_whistle` | **Model-connected hybrid, provisional (external input + unestablished unit)** | Best property produced: connects real `Ship.ship_length >= 12` to `input_has_whistle`, while properly keeping bell (`stmt04`) and gong (`stmt06`) **blocked** on unresolved qualitative replacement exceptions (`stmt11`/`stmt12`, `stmt13`, `stmt14`). Cannot run RMC until `ship_length` unit is established and `input_has_whistle` is grounded. |

---

## 9. RMC Verification Results

- **Executed:** `0 / 12` (`verification` stage `skipped` in all 12 runs).
- **Reason:** All 5 property-generating models contain `// COLREG external state requires Verification inputs` (`EXTERNAL_STATE_MARKER`), so `verification/verify_gate.py` is intentionally skipped rather than reporting vacuous or fabricated verification over uninitialized inputs. No provisional property is claimed as verified.

---

## 10. Remaining Limitations & Recommended Next Steps

1. **Permissive `"may"` semantics (`Rule28_main`):** Update `synthesis.py` to distinguish permissive (`may`) from mandatory (`shall`) statements so permissive rules never emit unconditional safety implications.
2. **External rule & day/night linking (`links.json`):** Import structured definitions for **Rule 20** (day/night exhibition regime for lights vs. shapes), **Rule 23**, **Rule 30(a)/(b)**, **Rule 33(a)**, **Rule 3(h)**, and **Annex III** before attempting end-to-end verification of Rules 28–33.
3. **Domain-level Rebeca model:** To verify G1 rules directly without `input_*` placeholders, introduce a separate COLREG-capable vessel model (keeping `inputs/rebeca/original_model.rebeca` pinned for baseline preservation) with documented `// @unit m` length, dynamic light/shape/color/count/position state, operational state transitions, and whistle/bell/gong equipment.
4. **Human/legal clarification:** Resolve genuine legal ambiguities documented in [G1_ambiguity_analysis.md](file:///d:/Colreg-to-Rebeca/docs/colreg/G1_ambiguity_analysis.md) — notably `Rule34_f` (`"one whistle only"`), `Rule33_a` acoustic equivalence/distinctness, `Rule33_b` `"efficient"` and partial-carriage boundary, and `Rule29_b` `"similar vessel of her length"`.
5. **Working-tree line endings:** Because 267 tracked files were normalized from CRLF→LF alongside `.gitattributes`, refresh git index line endings (`git add --renormalize .`) only when ready to commit so `git diff` stays clean.
