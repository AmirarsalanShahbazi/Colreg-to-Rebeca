# Rule 23(a) sternlight verification controls

Both controls use the Property from the saved Rule 23(a) experiment. Its
SHA-256 is `a368148532369478e892cc14831211a7e9cc4a92120c5e2bc8159cf6397935e5`.
The model input for each control comes from the same generated Rebeca model.

Nighttime, actor `s1`, the power-driven classification, the nondeterministic
underway sample, the readiness guard, and the ordinary light configuration
are identical. Neither Rule 23(d) substitute is elected in these controls.
Eligibility for the alternatives remains outside the experiment. The unchanged
Property header describes four combinations in the baseline. Each control
deliberately constrains the light output, so that particular comment describes
the baseline rather than the controls.

## Behavioral change

Each control replaces just the sternlight assignment in
`sc_ordinary_night_sample()`. The constructor, callback schedule, underway
choice, readiness assignment, and subsequent hold are byte-identical.

| Control | Sternlight assignment inside the scheduled transition |
| --- | --- |
| A | `sc_stern_light_on = sc_underway && vessel_type_powerdriven;` |
| B | `sc_stern_light_on = false;` |

The policies yield the same off state when the guard is false. When `s1` is
sampled as power-driven and underway, A activates the light in the sampling
transition and B keeps it off. The pre-sampling placeholders are outside the
assertion scope in both controls.

## Observed RMC results

| Control | Rebeca and Property translation, then C++ compile | Assertion | Reached states | Reached transitions | Guard reachable |
| --- | --- | --- | ---: | ---: | --- |
| A | Succeeded | `satisfied` | 10,927 | 13,009 | Yes |
| B | Succeeded | `violated` | 17 | 19 | Yes |

The generated checker calls the original `scenario_stmt21_s1` function in
both runs. In A, the exported transition `15_0 → 17_0` is a concrete
`s1` sampling transition with readiness, power-driven classification,
underway, and sternlight exhibition all true in its successor. All 5,456
exported states with the guard true show the sternlight on. This gives a
non-vacuous satisfied result under the scenario.

In B, the XML names `scenario_stmt21_s1` as the assertion that failed during
`s1`'s sampling transition. The failing implication requires readiness,
power-driven classification, and underway all true with the sternlight off.
The final trace node is an assertion-failure marker. Its field values are
inferred from the named implication, since the XML does not print that
post-transition state. B's counts are those reached before RMC stopped at
the counterexample. Both executables exited zero, so the XML and the generated
assertion evidence determine the results.

A and B test a single sampled lighting policy in a fixed night scenario. They
do not characterize a real vessel's lighting controller, the other Rule 23
obligations, or compliance outside the modeled conditions.

- A artifacts: [model](compliant/model.rebeca), [Property](compliant/model.property),
  [diff](compliant/model.diff), [RMC XML](compliant/rmc/model_result.xml),
  [guard coverage](compliant/guard_coverage.json), [workflow log](compliant/rmc/workflow.log).
- B artifacts: [model](non_compliant/model.rebeca), [Property](non_compliant/model.property),
  [diff](non_compliant/model.diff), [RMC XML](non_compliant/rmc/model_result.xml),
  [guard coverage](non_compliant/guard_coverage.json), [workflow log](non_compliant/rmc/workflow.log).

## Reproduction

Use the pinned `2.14-colreg-timing.1` JAR. From the repository root, pass
`compliant` or `non_compliant` as `variant`.

```bash
variant=compliant
control="experiments/Rule23a/controls/$variant"
scratch="output/rule23a-control-replay/$variant"
mkdir -p "$scratch"
python -m verification.run_rmc \
  --jar output/toolchains/rmc-2.14-colreg-timing.1/rmc-2.14-colreg-timing.1.jar \
  --model "$control/model.rebeca" --property "$control/model.property" \
  --output-dir "$scratch" --run-model-outcome --model-out-timeout-seconds 120 \
  --model-out-export-statespace statespace.xml --output-file "$scratch/result.json"
```

The original runs keep full generated C++, executables, and state graphs in
`output/rule23a-controls/`. Each guard coverage file records its graph path
and checksum. Existing Rule 23(a) artifacts and inputs passed a comparison
against 37 saved file hashes taken before this experiment.
