# Rebeca Understanding

The optional specialist adds source-grounded interpretation to the deterministic
Rebeca inventory. The original extractor still produces `rebeca_extraction.json`.
The specialist returns a patch. Python validates it against the source and
inventory, then adds it under `understanding` in a separate full inventory.

## Run in isolation

Use the Coordinator through an agent-capable host, or start its handoff workflow
from a terminal. The following command uses a new experiment root. The CLI
prints a checkpoint when an LLM response is needed. A host can dispatch the
named specialist once and resume with the same options and
`--resume REQUEST_ID --response PATH`. For a host failure, use
`--resume REQUEST_ID --agent-error MESSAGE`.

```sh
python -m scripts.coordinator.pipeline --rule-id Rule22a --reuse \
  --experiments-dir output/understanding-trial/experiments \
  --rebeca-understanding optional
```

Use `required` to stop if enrichment fails, or `off` to run the previous
deterministic-only workflow. `off` is the default. Reuse is local to the
experiment and requires matching source, structural output, prompt, schema, and
implementation hashes. `--full-rerun` requests fresh stages. `run.json` tracks
attempts and hashes, including which inventory was supplied to Binding. An
optional failure selects the raw inventory and records the reason in the
Coordinator report. Any earlier successful patch and enriched inventory remain
on disk with their provenance. A change to the selected inventory invalidates
the cached Binding result. Historic manifests can also show stale Binding or
Synthesis outputs after the input-adapter code or Binding prompt changes.

To prepare the standalone two-input request without running a COLREG pipeline:

```sh
mkdir -p output/understanding-standalone
python -m scripts.extraction.rebeca_extractor \
  --input inputs/rebeca/original_model.rebeca \
  --output output/understanding-standalone/rebeca_extraction.json
python -m scripts.extraction.rebeca_understanding prepare \
  --model inputs/rebeca/original_model.rebeca \
  --skeleton output/understanding-standalone/rebeca_extraction.json \
  --output output/understanding-standalone/request.json
```

Pass that request, [the canonical instructions](../agents/rebeca_understanding_agent.md),
and [the patch schema](../schemas/rebeca-understanding-patch.schema.json) to one
approved specialist invocation. Save its response as `patch.json`, then run:

```sh
python -m scripts.extraction.rebeca_understanding merge \
  --model inputs/rebeca/original_model.rebeca \
  --skeleton output/understanding-standalone/rebeca_extraction.json \
  --patch output/understanding-standalone/patch.json \
  --output output/understanding-standalone/enriched.json
```

Standalone commands never call a model and refuse to overwrite an existing
destination. The Coordinator keeps the validated pair under
`<experiment>/rebeca_understanding/{patch,enriched}.json`. Temporary checkpoint
files and rejected candidates use the existing scratch lifecycle.

## Input and validation

- `source` contains the SHA-256 of the original bytes and 1-based line-preserving
  source text. Models without qualifying bulk tables are sent in full. Explicit omission markers may
  replace the bulk of long lines consisting entirely of literal writes to a
  method-local array. The first two and last writes remain visible. The
  declarations, nearby comments, method logic, calls and timing expressions stay
  in context. Quotes must appear in the source and in the supplied context.
- `deterministic_extraction` contains the complete minified JSON inventory and
  the SHA-256 of its canonical, sorted-key serialization. Source declarations
  and structural data are included once each. The agent's output contains the
  two hashes and compact annotations keyed by existing entity names, with
  optional assumptions and limitations.
- The merger rechecks both hashes and the deterministic source-to-inventory
  correspondence. It rejects invalid schemas, nonexistent entities, inexact
  quotes, unsupported assignment/dependency claims and ungrounded sends,
  timing or guard anchors. The original inventory schema applies to the unchanged
  structural part. The patch schema applies to the additional namespace.
- Binding receives its usual compact projection plus supplementary evidence.
  Comment-derived and inferred units remain separate from formal unit evidence.
  Synthesis keeps its existing structural checks and accepts the optional
  evidence namespace to resolve Binding pointers. Neither stage's regulatory
  decisions, unit rules, Property generation or verification are changed.
  In standalone use, pass an enriched inventory produced by the merger. The
  Binding runner receives the inventory and has no original-source input.
- Evidence checks establish lexical grounding. Descriptions and inferred
  physical meanings still need semantic review. The supported guards are
  enclosing braced `if`, `while` and `for` conditions. Uncertain control forms
  can be recorded as unresolved. The stage does no path or reachability analysis.

## Budgets and measurement

The visible input budget defaults to 60,000 tokens and the visible response
budget to 8,192. Set `--rebeca-input-budget` and `--rebeca-output-budget` on the
Coordinator, or `--input-budget` and `--output-budget` on the standalone CLI.
Preflight counts the compact packet, canonical prompt, schema, and Coordinator
delegation text where applicable. An over-budget input never requests inference.
An over-budget response is rejected at import. Ask the host to respect the
response budget when dispatching. The caps are local text checks and do not
limit provider billing or hidden reasoning. Preparation does not split an input
or schedule retries. If the validated tokenizer cache is unavailable, the
optional run falls back and the required run stops with a diagnostic.

See [token usage](token-usage.md) for vocabulary setup and scoped provider
telemetry. The Coordinator records estimates, tokenizer version and checkpoint
wall time even when the provider exposes no counts. Native dispatch avoids
loading the full enrichment packet into the Coordinator before the specialist
reads it. In a same-session handoff the visible context can overlap.
