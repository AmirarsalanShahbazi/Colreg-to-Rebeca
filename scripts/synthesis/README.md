# Synthesis

Use the current Cloud session for the LLM step; the Python command never
launches a nested CLI. It requires exactly one mode, --prepare-only or --response.
The retained invoke_codex function is legacy code and is not called by this workflow.

Managed permanent output mode is documented in the repository README:

```sh
python -m scripts.synthesis.synthesis --rule Rule22a --prepare-only
python -m scripts.synthesis.synthesis --rule Rule22a \
  --response output/work/Rule22a/synthesis-response.json
```

Prepare prints the request location in ignored output/work. Perform exactly one
current-session pass using agents/synthesis_agent.md, then save/import the actual
response. The request includes any validated refinement candidates. No full
source model, supplementary skills or handbooks are needed for the LLM pass.

The managed runner validates current upstream stages and the saved Rebeca
inventory, computes in scratch and replaces experiments/Rule22a/synthesis only on
success. A failure records its diagnostics outside experiments and retains the
last successful model/Property. Preparing does not replace successful outputs.
run.json tracks hashes and invalidates downstream results after input changes.

Explicit --colreg/--binding/--rebeca/--model/--output-dir modes remain available
for scratch use without --rule. Existing explicit output directories are refused;
managed --rule mode safely updates the same permanent directory instead.

usage.json counts only runner-side calls (zero for imports); it cannot measure
current-session inference. For a hosted synthesis, record the session's one-pass
provenance separately and leave token counts null when unavailable.

Outputs: request.json, response.json, model.rebeca, model.property (only when a
supported assertion exists), model.diff, patches.json, report.json, usage.json.
The report includes every statement disposition, upstream unresolved concepts,
deterministic blocking reasons, source/result hashes, and verification=not_run.
A model copy with no patches retains its original bytes, including line endings.
No input is overwritten. Output directories are exclusively created.

Generation supports scalar numeric/Boolean state invariants, explicit
comparisons or grounded qualitative Boolean predicates, and all instances of a
bound class. Scope stays on the same participant or an evidenced specialization.
Prohibitions negate the supplied comparison. Conditions
are antecedents, never standalone compliance assertions. The runner checks the
entire property against canonical rendering, preventing invented fields, actors,
thresholds and omitted antecedents. Every statement requires a disposition; an
eligible obligation may be left unresolved with a reason.

Eligibility is evaluated per statement. Missing mappings, unsupported comparisons,
type mismatches and unsupported scope remain hard blockers. A blocked scope also
blocks its dependents; an unrelated unresolved concept does not. Every actual
guard of a generated obligation must receive a context disposition.

All generated Properties share one deterministic table of atomic predicates.
Repeated field/operator/literal triples use one name. Only assertions combine
these names with Boolean connectives. The Synthesis runner validates the
entire Property against the canonical rendering, including guard dependencies.

The extractor recognizes explicit state-variable annotations such as
`int length; // @unit cm; quantity: vessel_length` or
`int length; // unit: metres`. A single declarator and an inline unit
annotation associate the quoted evidence with the named field. The optional
quantity names the canonical regulatory concept, independently of the unit.
Field names and constructor numbers do not establish units. Unstructured
comments, documentation, and constructor arithmetic may warrant human review
before a model owner records a declaration annotation.

Binding saves its original JSON response together with a deterministic
`semantic_binding.units.json` when there are mapped scalar numerical statements.
Synthesis independently recomputes those decisions from the original source and
records them in its request and report. Matching units use the same threshold.
Convertible units use exact rational factors. For an integer field, the cutoff
uses ceiling for `>=`/ `<` and floor for `>`/ `<=`. Nonintegral equality cutoffs
and floating thresholds that cannot be encoded exactly remain unresolved.
A dimension or explicit quantity conflict blocks the affected comparison and
its dependent obligations. Ambiguous or unestablished units allow only a
labeled symbolic check with no unit conversion. Boolean predicates have no
unit assessment. Reviewed scenario state retains the units and scope supplied
in its scenario specification.

Binding limitations and per-statement uncertainties, including those inherited
from guards, remain visible in the report. A symbolic check does not establish
physical visibility, legal applicability, or regulatory compliance.
All-round range can be checked symbolically while its absent color semantics
remain unresolved. The report retains original extraction assumptions and
external references. Unscoped assumptions remain visible for all candidates
because the upstream contract does not identify which statements they affect.
Unresolved exception applicability blocks refined checks. Temporal translations
and non-scalar relationships remain unsupported.

Patches use exact UTF-8 byte ranges, full source and section hashes, unique exact
anchors, and overlap rejection. The LLM can submit only fresh, pure Boolean
observation helpers using supported canonical expressions at supplied class
closing braces. Direct field assertions need no helpers. Structural extraction
checks the generated model. The Coordinator runs RMC separately if Synthesis
produces a Property.

## Derived state

The historical RebecAI synthesis contract accepted LLM-authored typed state
variables and initializer strings. The current Binding contract can propose an
optional `refinement` on an unresolved concept. The Synthesis runner generates
the declaration and initialization from a restricted expression grammar. Use
an existing binding when its state variable already represents the concept.

- `all` and `any` take two actor-local scalar Boolean fields. `not` takes one.
- `sum` and `difference` take two actor-local scalar `int` fields. Operands and
  the result must fit a signed 32-bit integer for every actor. A proposal must
  explain the meaning and comparable scale of those fields.
- The proposal cites each specific extracted statement and each operand
  declaration. The evidence must justify the whole regulatory predicate. In
  particular, neither velocity nor light-presence flags establish legal underway
  status or active light exhibition.
- The runner proves that each operand has a sole constructor assignment and
  checks resolved values for every actor. It allows direct literals, unchanged
  constructor parameters initialized by literals, and named environment
  literals. The generated field is initialized at the end of the existing
  constructor. Its inputs are fixed, so it needs no runtime writes.
- An accepted derivation becomes state only when an assertion or its guard uses
  it. The runner creates and validates the declaration and constructor patches.
  Existing initializers, handlers, message scheduling and queue sizes stay intact.
- The canonical Property names derived comparisons in `define` and uses them
  in `Assertion`. These checks describe derived configuration. They do not
  establish that an unmodeled operational state is reachable. The report lists
  candidates, rejections, introduced fields and per-actor initial values. It
  flags permanently false derived guards, rejects checks with such guards on
  every covered actor, and marks other guard reachability unverified.

With the pinned RMC 2.14-colreg-timing.1 build, constructor assignments such as
`flag = ?(true, false);` and `count = ?(1, 2);` fail with `Only message servers
are allowed to have non-deterministic expression`. A scheduled message server
can run these assignments. A probe exported all four combinations as successors
of a single message-server transition. The extra transition and its observable
initial state would require an independent modeling justification, so the
runner never adds or substitutes such a handler.

`tests/synthesis/test_refinement.py` exercises both types, rejected proposals,
applicability, and guarded assertions. The `requires_rmc` test uses the pinned
JAR and verifies an active guard in the exported synthetic fixture state space.
To update or check the portable prompt copies, use
`python -m scripts.utilities.sync_agents` or add `--check`.

## Reviewed scenarios

The scalar planner can apply a single regulatory participant role to several
bound actor instances. A predicate over multiple regulatory roles requires a
separate representation of the relationship. Current scalar and scenario
planners leave such predicates and dependent checks unresolved. They do not
replace an ordered pair with independent tests of actor-local fields.

Pass `--scenario` to the Coordinator to use a reviewed scenario grounded in
the original natural-language source and model. An example is:

```bash
python -m scripts.coordinator.pipeline --rule-id Rule23a --full-rerun \
  --scenario inputs/scenarios/rule23a-ordinary-night.json
```

The Coordinator still calls the three existing specialists. The scenario is an
explicit input and its hashes bind it to the selected source and reference
model. A scenario documents meaning, type, finite values, a source citation,
initialization, and update choices for each new field. It names an existing
class and one actor through a distinct constructor selector. An existing
participant binding must agree with that selection. The plan also cites each
selected obligation, dependencies, exception treatment and limitations. An
unreviewed extracted dependency or exception leaves the check unresolved.
The existing and derived-state workflow remains available without a scenario.

The deterministic generator adds declarations, literal constructor assignments,
and one delayed self-message for the selected actor. Its new handler samples
only from the finite declared choices and sets an observation-ready flag. It
does not schedule more messages or write original state. The scenario supports
up to four scalar variables and sixteen combinations, and it rejects assertions
that the proposed choices make automatically true or that a new guard makes
unreachable. The reference model, existing handlers and queue sizes are unchanged.
The runner verifies source anchors and reparses the generated declarations,
initializations and writes. Synthesis accepts the canonical Property and empty
LLM patches for this mode. The generated diff, checked scenario, and declared
limitations appear in the synthesis outputs.

RMC must evaluate the named guarded assertion. An exact assertion-failure
message supplies direct evidence that its guard is reachable. Otherwise a
separate reachability query can check the antecedent against the same generated
model. A nominal RMC satisfaction with an unreachable or unverified guard
does not produce a verified scenario result. The RMC XML, guard coverage, and
any query and witness are available in the verification outputs.

### Historical design

The RebecAI Abstraction agent at commit
`88856c83cbe93e405c8e864082e917e7bdb93913` matched Legata actors to classes
and instances. It reused state variables with matching semantics or allocated
a camelCase state name with `is_new=true`, a Rebeca type, integer bounds where
applicable, and a list of initial values. Existing fields used constructor
values. New fields used an inferred deterministic value when a Legata value
was present or an open-world list otherwise.

Mapping grouped new variables into per-class patches and emitted literal or
`?(...)` initializer strings, plus queue, `define`, and `Assertion` edits.
The skill described conditions and exclusions as `!condition || exception ||
assurance`. Synthesis applied those lists surgically to working copies of
the model and Property. The schemas and integration tests covered artifact
shape, dispatch order, and recovery. The legacy Mapping instructions placed
multiple choices in constructors. This RMC toolchain instead accepts
nondeterministic assignments in message servers. The present scenario workflow
retains direct natural-language COLREG input and uses a bounded scheduled
sample for those choices.

Historical source:
[Abstraction](https://github.com/3brahimi/RebecAI/blob/88856c83cbe93e405c8e864082e917e7bdb93913/agents/abstraction_agent.md),
[Mapping](https://github.com/3brahimi/RebecAI/blob/88856c83cbe93e405c8e864082e917e7bdb93913/agents/mapping_agent.md),
[Synthesis](https://github.com/3brahimi/RebecAI/blob/88856c83cbe93e405c8e864082e917e7bdb93913/agents/synthesis_agent.md),
[Legata skill](https://github.com/3brahimi/RebecAI/blob/88856c83cbe93e405c8e864082e917e7bdb93913/skills/legata_to_rebeca/SKILL.md),
[schemas](https://github.com/3brahimi/RebecAI/tree/88856c83cbe93e405c8e864082e917e7bdb93913/skills/rebeca_tooling/schemas),
[integration tests](https://github.com/3brahimi/RebecAI/blob/88856c83cbe93e405c8e864082e917e7bdb93913/tests/test_integration_recovery.py).
