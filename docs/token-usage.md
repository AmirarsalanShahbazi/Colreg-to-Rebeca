# Pipeline token usage

The Coordinator writes a token report for each terminal invocation. Use the
`token_usage` path in the terminal JSON. A completed or partial run with new
specialist handoffs publishes `experiments/<rule>/token_usage.json`. Failed
runs and reuse-only runs keep their current usage in
`output/work/<rule>/coordinator/last-token-usage.json` when a historical
experiment report already exists. A reuse-only run preserves historical usage.
The pipeline report links to the measurement for its own run.

## Available telemetry

| Source | Attribution and limits |
| --- | --- |
| Native Codex Cloud delegation | The available delegation interface returns the specialist result without a usage breakdown. The hosted workspace exposes no rollout for these native turns and no usage API to the Coordinator. Model identity, cache hits, reasoning tokens, and model-request counts therefore remain unknown unless the host supplies scoped data. |
| Local Codex `exec --json` | The completion event carries reported token counts. The investigated implementation emits the latest cumulative **thread** snapshot. Import the last snapshot of each fresh isolated process and never import a resumed or inherited thread as a fresh attempt. A CLI process and a completed turn can contain multiple upstream requests. |
| Codex local rollouts and app server | Rollout `token_count` entries can contain both last and total snapshots. App-server `thread/tokenUsage/updated` has `threadId`, `turnId`, and last/total breakdowns. These are locally supported interfaces and are separate from the Cloud delegation tools. Account usage is broader than one run. A host can export exclusive measurements when it can establish non-overlapping response or turn boundaries. |
| Provider response metadata | When available to the caller, aggregate the provider usage for every disjoint response in the checkpoint or Coordinator interval. Keep invocation count unknown if only cumulative tokens or a completed-turn count is reported. |

The Coordinator never launches a nested Codex CLI. Standalone binding and
synthesis CLI helpers that already invoke Codex now use the same snapshot
interpretation. This was checked against Codex CLI 0.166.0-alpha.1's local
protocol schema and the [CLI JSON event implementation](https://github.com/openai/codex/blob/main/codex-rs/exec/src/event_processor_with_jsonl_output.rs).

## Importing actual usage

On `--resume REQUEST_ID`, add `--usage-file specialist.json` to import one
provider-reported checkpoint aggregate. Use `null` or omit fields that were
unavailable. This example is illustrative.

```json
{
  "scope": "specialist_checkpoint",
  "scope_id": "REQUEST_ID",
  "source": "provider_responses_api",
  "coverage": "complete",
  "evidence_ids": ["response-id-1", "response-id-2"],
  "model": "gpt-5",
  "input_tokens": 1200,
  "cached_input_tokens": 100,
  "output_tokens": 125,
  "reasoning_tokens": 30,
  "total_tokens": 1325,
  "model_invocations": 2,
  "duration_seconds": 16.2
}
```

Use `coverage: partial` when a known attempt or part of the interval lacks
telemetry. Record actual reported subtotals and include failed attempts when
their usage was reported. Use stable, namespaced evidence IDs when available.
The runner rejects duplicate evidence IDs within a run and rejects mismatched
checkpoint and run scopes. A scope label is the host's attribution and must be
supported by the source data. The older `--input-tokens` and `--output-tokens`
flags remain available for actual counts covering that checkpoint only.

Alternatively, repeat `--codex-events FRESH_EXEC_JSONL` once per **independent
fresh** CLI attempt when resuming a specialist, including failed retries.
Retain each original stream separately. The report records CLI attempts and
completed turns separately from provider model invocations. A stream without
reported usage is unavailable. An incomplete stream may contribute to a
reported subtotal.

For the LLM Coordinator, provide `--coordinator-usage-file coordinator.json`
with the same fields, scope `coordinator_exclusive`, and the returned
`run_id` as `scope_id`. Supply only usage exclusive to the Coordinator's
pipeline execution. Omit specialist responses and work from independent
evaluation or development. When only a shared session total is known, retain
it separately and leave the per-component actual counts unknown. Same-session
execution requires the same disjoint-attribution evidence as native execution.
The final snapshot replaces any earlier Coordinator snapshot for that run.

After terminal output, the host can attach the final snapshot without
rerunning stages. Use the original rule, mode and input options.

```sh
python -m scripts.coordinator.pipeline --rule-id Rule22a --full-rerun \
  --finalize-usage RUN_ID --coordinator-usage-file coordinator.json
```

Actual input already includes cached input. Actual output already includes
reasoning output for the supported provider convention. Total is input plus
output. The report publishes complete totals only for fields with complete
disjoint coverage and labels known partial figures as subtotals. Rebeca
Extraction, RMC, and Python reporting have zero LLM consumption. A
checkpoint duration is host wall time between dispatch and resume.
Deterministic timings measure execution inside the Python runner.
When enabled, [Rebeca Understanding](rebeca-understanding.md) has its own
specialist entry and observable input/output budgets. Preflight rejection adds
no specialist call. A failed or rejected response can still incur usage.

## Observable text estimates

```sh
python -m pip install -r requirements-dev.txt
python -m scripts.utilities.token_usage prepare-tokenizer
```

The tokenizer is tiktoken with `o200k_base`, and the report records the
package version and whether a known model maps to that encoding. Unknown or
differently mapped models use the encoding as a comparison proxy. The
bootstrap populates the normal tiktoken cache using the public package-registry
mirror and verifies the exact SHA-256 pinned by OpenAI's
[tokenizer definition](https://github.com/openai/tiktoken/blob/main/tiktoken_ext/openai_public.py).
Pipeline execution never downloads the vocabulary. If the package or validated
cache is unavailable, it records estimates as unavailable and leaves
provider counts and pipeline behavior intact.

The default reconstruction counts canonical instructions, checkpoint input
and schema, the standard delegation prompt, the source text where required
by the specialist, and the saved structured response. The Coordinator
reconstruction counts its instructions, checkpoint records, and standard
delegation messages. These estimates use ordinary text tokenization per
segment. They exclude unavailable message framing, inherited conversations,
hidden system context, cache behavior, and hidden reasoning. A saved or
reconstructed message can differ from the bytes sent by the host.

Supply exact additional user or delegation prompts, tool outputs, and context
through `--observed-context` on the specialist resume or `--coordinator-context`
for the host. Use `append` for additional distinct text only. Use `replace`
for an observed transcript that already includes the defaults. The report
retains segment labels, checksums and counts, with raw transcript text
remaining in the supplied file.

```json
{
  "mode": "append",
  "parts": [
    {"direction": "input", "label": "user-request", "text": "Exact observed user request"},
    {"direction": "input", "label": "tool-result-1", "text": "Exact observed tool output"},
    {"direction": "output", "label": "final-message", "text": "Exact observed final message"}
  ]
}
```

Observed text estimates and actual usage are independent measurements. On
same-session hosts, reconstructed text for the Coordinator and for specialists
can overlap. The report therefore keeps the Coordinator estimate separate
from the specialist estimate subtotal. Evaluation and development calls never
belong in this report. Already published historical experiments retain their
original usage records.
