# Rule 23(a) ordinary-night scenario

The fresh Coordinator run reached all stages using three native specialists.
The extraction contained 34 statements. Binding accepted seven mappings and
recorded 27 unresolved concepts. Synthesis selected one obligation and one
context statement, leaving 32 other statements unresolved.

## Scope and model extension

Statement 21 requires a power-driven vessel underway to exhibit a sternlight.
This scenario fixes nighttime and assumes the vessel elects the ordinary Rule
23(a) light configuration. Neither Rule 23(d) substitute is elected. The
scenario does not infer whether either substitute would be available. It uses
the existing power-driven classification on `s1` and adds three Boolean fields
to the generated `Ship` class.

| Field | Meaning and initialization | Scheduled update |
| --- | --- | --- |
| `sc_underway` | True exactly when the vessel is not at anchor, is not made fast to shore, and is not aground. Initialized false before sampling. | Samples false or true once. |
| `sc_stern_light_on` | True when a sternlight is actively exhibited. Initialized false before sampling. | Independently samples false or true once. |
| `sc_ordinary_night_ready` | True once the observation exists. Initialized false. | Set true after both samples in the same message server. |

Only `ship_index == 1` schedules `sc_ordinary_night_sample()` with `after(1)`.
The handler writes only the three new fields, then leaves the sample fixed.
The readiness guard excludes the constructor placeholders. Existing model
assignments, message servers, and queue capacities are preserved. Ship velocity
and the existing sternlight presence flag do not determine the new fields.

## Verification

RMC 2.14-colreg-timing.1 translated the generated model and Property to C++,
which compiled. Execution produced the named assertion failure
`scenario_stmt21_s1` after 18 reached states and 20 transitions. The failure
occurs on `SC_ORDINARY_NIGHT_SAMPLE` from and on `s1`. The asserted implication
can fail only with the power-driven, ready, and underway predicates true and
exhibition false. That is a reachable guard and a counterexample in the
scenario. The process exit code was zero. The exported XML's named assertion
failure supplies the semantic verdict.

The antecedent became true under the reviewed scenario assumptions. The
counterexample establishes that the abstraction permits a vessel categorized
as power-driven and legally underway to fail to exhibit a sternlight. It
provides no evidence of the original vessel's operational light behavior.
The search stops at the counterexample. Color, sector, physical visibility,
Annex I, other lights, masthead geometry and the second light, active sidelight
exhibition, and Rule 23(d) eligibility and alternatives remain unresolved.

Review the [Property](synthesis/model.property), [model diff](synthesis/model.diff),
[scenario inputs and checks](synthesis/scenario.json), [RMC XML](verification/model_result.xml),
[witness summary](verification/witness_summary.json), and [execution provenance](execution_provenance.json).
