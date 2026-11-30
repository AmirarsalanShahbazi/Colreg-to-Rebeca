# COLREG-to-Rebeca evaluation protocol

Use this protocol for new evaluations. It adopts the final 10-point TQC
rubric specified for this project. Keep previous scores and their provenance
with the rubric originally used. The legacy 9-point experimental rubric is
historical.

For each evaluation, identify the source clause and its context, reference
model, extraction and binding artifacts, generated model and Property,
scenario inputs, and verification artifacts. Record the revision or hashes
needed to identify the artifacts. Keep CSC, TQC, and RMC judgments separate.

## Clause Selection Criteria (CSC)

Read the original regulation before assessing the generated Property. Identify
the regulated entities, attributes, relations, applicability, exceptions, and
obligations. Check which can be represented as Rebeca actors, state variables,
or observable predicates and which can be supported by the reference model.

- **Fully formalizable.** The obligation and its material guards and exceptions
  can all be encoded with established semantics.
- **Partially formalizable.** An identified subset is encodable. State the
  excluded cases, conditions, or obligations and give the reason for each.
- **Needs model refinement.** A regulatory concept is representable with new
  state or behavior, but its implementation needs a verified derivation or an
  explicit, reviewed modeling assumption. Explain what the refinement can show.
- **Requires interpretation or unsupported context.** An actionable mapping
  depends on subjective judgment, an unresolved definition, unavailable
  observations, or external requirements. Record the missing basis.

Classify applicability, definitions, and exceptions separately from duties
and prohibitions. Report obligations formalized against eligible obligations
when the denominator can be justified. Label scenario-only coverage explicitly
and retain the original rule scope in the coverage audit. CSC has no numerical
point score in this protocol.

## Translation Quality Criteria (TQC, 0–10)

Freeze the attribute and actor inventories before inspecting the translation
for credit. Supply an explicit denominator for each and list the covered,
partially represented, and missing items. Keep the audit of source omissions
alongside the scoring inventory.

| Criterion | Maximum | Scoring rule |
| --- | ---: | --- |
| Syntax correctness | 1 | Award 1 when the as-generated artifacts compile without manual modification. |
| Relevant attribute coverage | 3 | Divide covered relevant attributes by the relevant attributes identified in abstraction. Award 0 below 33%, 1 from 33% to below 67%, 2 from 67% to below 100%, and 3 at 100%. Apply the thresholds before rounding. |
| Actor coverage | 2 | Use the relevant actors identified from the source clause. Award 0 for none, 1 for some, and 2 for all. State how regulatory roles map to model instances and which instances the Property covers. |
| Hallucination freedom | 1 | Award 1 if the translation introduces no fictitious code, identifiers, or operators. Trace introduced state to a validated derivation or a declared scenario assumption. Independently record semantic errors that compilation cannot detect. |
| Logic granularity — expression completeness | 1 | Award 1 when every atomic proposition in `define` is referenced in `Assertion`. |
| Logic granularity — atomic granularity | 2 | Award 2 when each individual `define` predicate is atomic and contains no compound AND/OR. Connectives may combine those atomic propositions in `Assertion`. |

Keep a separate source-rule audit against the original text. Flag required
concepts, actors, relations, or conditions that abstraction missed. A high
abstraction-relative percentage cannot establish whole-rule coverage when
that audit finds omissions. Keep the original denominator when a scenario
covers only one actor, one case, or a subset of obligations. Do not count
scenario bookkeeping fields as regulatory attributes. Document partial
mapping without awarding credit for an unrepresented meaning. If a
denominator or criterion cannot be justified, mark it unscored and explain
the limit on the total.

Assess TQC independently of whether an assertion is satisfied or violated.
Expression completeness refers to proposition use in the generated syntax.
Report source-level completeness in CSC and the source coverage audit.

## Rebeca Model Checking (RMC)

Record the compiler and model-checker version, exact model and Property,
translation and compilation outcomes, and actual assertion verdict. Include
reached states and transitions, the failing assertion and counterexample
when present, and evidence that the generated checker evaluated the assertion
when the result wrapper is generic.

For every guarded assertion record reachability and vacuity. A named
counterexample can witness a true guard. A satisfied result needs separate
guard evidence, such as a reachable state in the export or a reachability
query over the same model. An unreachable guard makes the implication
vacuously true. If the evidence is unavailable, record reachability as
unknown. Separate execution errors and skipped stages from semantic verdicts.

Identify the scope, unmodeled prerequisites, and assumptions behind the
result. A violation in a model can be the correct result of a faithful
translation. Limits of the modeled scenarios bound any compliance conclusion.
The current evaluation excludes mutation testing and fault injection.

## Refinement and comparison

Record the origin of each predicate and new field.

- **Existing state.** Cite its declaration, initialization or updates, any
  conversion, and the evidence for its regulatory meaning.
- **Automatically generated derived state.** Record how Binding proposed the
  derivation and how Synthesis validated and materialized it from existing
  inputs, with the inferred values, guard effects, and source anchors.
- **Externally supplied scenario state.** Record the separately supplied
  specification, source citations, selected actors, domain, initialization,
  transitions, and assumptions. Deterministic generation of the patches and
  Property is an automated transformation from that specification. Record
  scenario authorship and review separately from specialist outputs.

### Baselines to preserve

| Experiment | Recorded outcome and scope |
| --- | --- |
| [Rule 22(a)](experiments/Rule22a/verification/result.json) | Ten guarded assertions. RMC returned satisfied, but the modeled lengths do not reach the applicability guard. The result is vacuous in the saved model. |
| [Rule 23(a)](experiments/Rule23a/scenario_review.md) | One sternlight assertion for a reviewed ordinary-night scenario on `s1`, with partial rule coverage. An externally supplied scenario informed the generated refinement. The original scenario and the non-compliant control violated the assertion. The compliant control satisfied it with a reachable guard. |
