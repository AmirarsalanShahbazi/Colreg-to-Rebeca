"""Prepare one Rebeca Understanding handoff or import a grounded patch without inference."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from jsonschema import ValidationError

from scripts.extraction.rebeca_enrichment_merge import (
    PATCH_SCHEMA, SourceEvidence, check_skeleton, compact, merge, skeleton_hash,
)
from scripts.utilities import token_usage
from scripts.utilities.experiment_store import ROOT

PROMPT = ROOT / 'agents/rebeca_understanding_agent.md'
DEFAULT_INPUT_TOKENS = 60_000
DEFAULT_OUTPUT_TOKENS = 16_384


class BudgetError(ValueError):
    pass


def prepare(source, skeleton):
    text = check_skeleton(source, skeleton)
    context = SourceEvidence(text, skeleton)
    # Keep original line numbers and one copy of each input without redundant
    # declaration/method slices. Any elision is explicit on the affected line.
    return {
        'source': {'sha256': sha256(source).hexdigest(), 'text': ''.join(context.context_lines)},
        'deterministic_extraction': {'sha256': skeleton_hash(skeleton), 'inventory': skeleton},
    }


def input_parts(packet, *, delegate=None):
    parts = [
        token_usage.text_part('input', 'checkpoint_read', packet),
        token_usage.text_part('input', 'specialist_instructions', PROMPT.read_text(encoding='utf-8')),
        token_usage.text_part('input', 'output_schema', PATCH_SCHEMA.read_text(encoding='utf-8')),
    ]
    if delegate is not None:
        parts.append(token_usage.text_part('input', 'delegate_prompt', delegate))
    return parts


def enforce_budget(parts, direction, limit):
    report = token_usage.estimate(parts)
    count = report[f'{direction}_tokens']
    if count is None:
        raise BudgetError(f'Rebeca Understanding {direction} budget cannot be checked: '
                          + report.get('error', 'tokenizer estimate unavailable'))
    if count > limit:
        raise BudgetError(f'Rebeca Understanding {direction} budget exceeded: {count} > {limit} observable tokens')
    return report


def import_patch(source, skeleton, response, limit):
    report = enforce_budget([token_usage.text_part('output', 'structured_response', response)], 'output', limit)
    patch = json.loads(response)
    enriched, diagnostics = merge(source, skeleton, patch)
    return enriched, diagnostics, report


def positive_tokens(value):
    count = int(value)
    if count <= 0:
        raise argparse.ArgumentTypeError('Token budget must be positive')
    return count


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action', choices=('prepare', 'merge'))
    cli.add_argument('--model', required=True, type=Path)
    cli.add_argument('--skeleton', required=True, type=Path)
    cli.add_argument('--output', required=True, type=Path)
    cli.add_argument('--patch', type=Path)
    cli.add_argument('--input-budget', type=positive_tokens, default=DEFAULT_INPUT_TOKENS)
    cli.add_argument('--output-budget', type=positive_tokens, default=DEFAULT_OUTPUT_TOKENS)
    args = cli.parse_args(argv)
    if (args.action == 'merge') != bool(args.patch):
        cli.error('--patch is required for merge and unavailable for prepare')
    try:
        source = args.model.read_bytes()
        skeleton = json.loads(args.skeleton.read_bytes())
        if args.action == 'prepare':
            data = compact(prepare(source, skeleton)) + '\n'
            measure = enforce_budget(input_parts(data), 'input', args.input_budget)
        else:
            enriched, diagnostics, measure = import_patch(source, skeleton, args.patch.read_bytes().decode('utf-8'),
                                                          args.output_budget)
            data = compact(enriched) + '\n'
        # Refuse to overwrite the original inventory, model, response, or previous artifacts.
        report = {'status': 'ok', 'artifact': str(args.output), 'estimated_observable': measure}
        with args.output.open('x', encoding='utf-8') as output:
            try:
                if args.action == 'merge':
                    diagnostic_path = args.output.with_suffix('.diagnostics.json')
                    with diagnostic_path.open('x', encoding='utf-8') as stream:
                        stream.write(json.dumps(diagnostics, indent=2, ensure_ascii=False) + '\n')
                    report['diagnostics'] = str(diagnostic_path)
                output.write(data)
            except OSError:
                args.output.unlink()
                raise
        print(json.dumps(report))
        return 0
    except (OSError, ValueError, ValidationError) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
