# Rule 19(a,b) evaluation scope

The scoring inventory was recorded from the original text and fresh
abstraction before Synthesis. The target is the full supplied Rule 19(a,b)
excerpt. The optional experiment scenario narrows the executed check. The
scenario does not change the scoring inventory.

## Attribute denominator

Count the four distinct regulatory concepts produced by COLREG Extraction.

| Abstraction statement | Required concept |
| --- | --- |
| `stmt01` | Mutual visual sight, including the out-of-sight relation. |
| `stmt02` | Navigation in or near an area of restricted visibility. |
| `stmt03` | Safe speed adapted to prevailing circumstances and visibility conditions. |
| `stmt04` | Engines ready for immediate manoeuvre. |

Keep the compound `stmt02` concept in the denominator. Record motion,
visibility, and near-zone scope separately in the source audit. Mark a
representation limited to moving inside the fog zone as partial. The
power-driven classification appears in the source as a participant restriction.
Audit its inclusion separately. The sampling-ready field is implementation
state and supplies no regulatory attribute credit.

## Actor denominator

The source identifies vessels generally and a power-driven specialization.
The model contains two vessels, `s1` and `s2`, whose constructor
`is_powerdriven` arguments are both true. Count two relevant regulated
instances. The specialization does not create additional actors. Both the
safe-speed and readiness obligations can apply to these instances when
their guards hold. Naming a counterpart in an external pair assumption
does not check that counterpart's obligation.

## Separate source-rule audit

- Rule 19(a) places both scope conditions on both duties. Check that the
  Property retains their conjunction and identifies any subset of "in or near"
  and any narrower operational interpretation of navigation.
- Rule 19(b) requires a context-adapted safe speed for every applicable vessel.
  A model speed measurement or fog-induced reduction provides no independent
  definition of a safe speed. Check for a supported policy or report the gap.
- Rule 19(b) also requires the power-driven specialization to have engines ready
  for immediate manoeuvre. Engine on/off status supplies no readiness criterion.
  An external readiness classification can support a conditional scenario
  check, with a documented limit on physical and temporal interpretation.

## Observed evaluation

The full rerun reached all Coordinator stages. Extraction recorded two scope
conditions and two duties. Binding accepted two participant records and one
partial fog-state correspondence. It reported no independently grounded
mutual sight, context-adapted safe-speed rule, or engine-readiness assessment.
Neither Synthesis nor Binding required a code or prompt change.

Synthesis implemented one of the two duties, engine readiness, for a bounded
scenario on `s1`. It used the existing power-driven, fog, and cell-motion
fields. The external scenario supplied two independently sampled Boolean
values, `sc_pair_not_in_sight` and `sc_engines_ready`, and the deterministic
runner added a sampling-ready flag. The two sampled values are held for the
run. The model includes no sensor procedure for mutual visual sight, engine
controller, or measurement of what "immediate" means. The full applicability
part is partial because the scenario excludes the near-zone and navigation
cases without positive cell motion. Safe speed requires a context-adapted
operating policy, never a numerical threshold invented from this excerpt.

| TQC criterion | Maximum | Score | Evidence |
| --- | ---: | ---: | --- |
| Syntax | 1 | 1 | RMC generation and C++ compilation succeeded on the generated files. |
| Relevant attributes | 3 | 1 | Two of four are represented under the disclosed abstraction: mutual visual sight and readiness. The in-or-near navigation scope is partial, and safe speed is unresolved. Coverage is 50%. |
| Actors | 2 | 1 | The assertion checks one of two relevant regulated actors. |
| Hallucination freedom | 1 | 1 | Referenced model fields exist. New scenario fields have declared domains, initialization, and validated updates. The source does not establish an observational basis for the sampled facts. |
| Expression completeness | 1 | 1 | The assertion uses all six definitions. |
| Atomic granularity | 2 | 2 | The six definitions each contain one comparison. Boolean combinations are confined to the assertion. |
| **Total** | **10** | **7** | **Scenario-assisted translation scored against the predeclared abstraction and actor inventories.** |

Timing-corrected RMC 2.14-colreg-timing.1 returned a named violation of
`scenario_stmt04_s1` after 4,024 reached states and 4,786 transitions. The
trace includes the scenario-sampling message before the violation. Immediately
before the failing `UPDATEMOVINGSTATUS` transition, `s1` has the readiness
sample available, the pair assessed as out of mutual sight, and engines
assessed as unready. The terminal assertion failure shows that the fog and
motion predicates also held after the transition. The guard is reachable.
The finding concerns the scenario's admitted readiness classification.
Physical engine performance and legal compliance remain unverified.

The RMC XML exceeded the Coordinator's automatic publication size limit.
The compressed copy in [verification](verification/model_result.xml.gz)
preserves the complete original XML. [Execution provenance](execution_provenance.json)
records its checksum, the trace evidence, and the location and checksum of the
archived previous attempt.
