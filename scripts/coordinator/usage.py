"""Attribute measurements to the Coordinator run and its specialist checkpoints."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import time
from uuid import uuid4

from scripts.utilities import token_usage as meter
from scripts.utilities.experiment_store import OPTIONAL_STAGES, REBINDING, REFINEMENT, UNDERSTANDING, SCENARIO_VERIFICATION, VERIFICATION_PLANNING, path_key

AGENTS = {'coordinator': 'colreg_to_rebeca', 'colreg_extraction': 'colreg_extractor',
          UNDERSTANDING: 'rebeca_understanding_agent', 'binding': 'semantic_binding_agent',
          'synthesis': 'synthesis_agent', REFINEMENT: 'synthesis_agent', REBINDING: 'semantic_binding_agent',
          VERIFICATION_PLANNING: 'verification_agent'}
DETERMINISTIC = ('rebeca_extraction', 'verification', SCENARIO_VERIFICATION, 'reporting')


def start():
    return {'run_id': uuid4().hex, 'started_epoch': time(), 'deterministic_seconds': {},
            'coordinator_handoffs': []}


def update_coordinator(state, args, root):
    usage = state['usage']
    current = usage.get('coordinator_actual', meter.actual())
    if args.coordinator_usage_file:
        current = meter.read_reported(args.coordinator_usage_file, 'coordinator_exclusive', usage['run_id'])
    meter.assert_disjoint([*(call['actual'] for call in state['llm'] if 'actual' in call), current])
    if args.coordinator_usage_file:
        usage['coordinator_actual'] = current
    if args.coordinator_context:
        defaults = [meter.text_part('input', 'coordinator_instructions',
                                    (root / 'agents/colreg_to_rebeca.md').read_bytes().decode('utf-8'))]
        mode, supplied = meter.context_parts(args.coordinator_context)
        usage['coordinator_context'] = {
            'mode': mode,
            'measurement': meter.estimate(supplied if mode == 'replace' else defaults + supplied,
                                          current['model']),
        }


def measure_handoff(state, request_path, handoff):
    # The optional enrichment payload is read by the specialist during native
    # dispatch. Its source text is already measured on the specialist checkpoint.
    parts = [
        meter.text_part('input', 'checkpoint_result', json.dumps(handoff, indent=2)),
        meter.text_part('output', 'delegate_prompt', handoff['delegation_prompt']),
    ]
    if handoff['stage'] != UNDERSTANDING:
        parts.insert(1, meter.text_part('input', 'checkpoint_read', request_path.read_bytes().decode('utf-8')))
    state['usage']['coordinator_handoffs'].append(meter.estimate(parts))


def measure_specialist(state, pending, args, request_path):
    if args.usage_file:
        reported = meter.read_reported(args.usage_file, 'specialist_checkpoint', pending['request_id'])
    elif args.codex_events:
        reported = meter.cli_attempts(args.codex_events, finished=not args.agent_error)
    elif args.input_tokens is not None or args.output_tokens is not None:
        reported = meter.actual({'input_tokens': args.input_tokens, 'output_tokens': args.output_tokens},
                                 source='host_checkpoint_token_flags', coverage='complete')
    else:
        reported = meter.actual()
    meter.assert_disjoint([*(call['actual'] for call in state['llm'] if 'actual' in call),
                           state['usage'].get('coordinator_actual', meter.actual()), reported])

    packet = request_path.read_bytes()
    request = json.loads(packet)
    packet_hash = sha256(packet).hexdigest()
    if (request['request_id'] != pending['request_id']
            or pending.get('request_sha256', packet_hash) != packet_hash):
        raise ValueError('Measurement checkpoint does not match the pending request')
    mode, supplied = meter.context_parts(args.observed_context)
    missing = []
    parts = supplied
    if mode == 'append':
        parts = [meter.text_part('input', 'checkpoint_read', packet.decode('utf-8'))]
        artifacts = {'specialist_instructions': request['instructions'], 'output_schema': request['schema']}
        if pending['stage'] == 'colreg_extraction':
            artifacts['colreg_source'] = request['input']['colreg_input']
        for label, filename in artifacts.items():
            path = Path(filename)
            data = path.read_bytes() if path.is_file() else None
            if data is None or sha256(data).hexdigest() != pending['inputs'].get(path_key(path)):
                missing.append(label)
            else:
                parts.append(meter.text_part('input', label, data.decode('utf-8')))
        if pending.get('delegation_prompt'):
            parts.append(meter.text_part('input', 'delegate_prompt', pending['delegation_prompt']))
        if args.response and args.response.is_file():
            parts.append(meter.text_part('output', 'structured_response',
                                         args.response.read_bytes().decode('utf-8', errors='replace')))
        parts.extend(supplied)
    estimate = meter.estimate(parts, reported['model'])
    if missing:
        estimate['missing_or_changed_parts'] = missing
    return {
        'stage': pending['stage'], 'checkpoint_id': pending['request_id'], 'execution': args.execution,
        'status': 'failed' if args.agent_error else 'response_received',
        'input_tokens': reported['input_tokens'], 'output_tokens': reported['output_tokens'],
        'checkpoint_wall_seconds': (round(time() - pending['dispatched_epoch'], 3)
                                    if 'dispatched_epoch' in pending else None),
        'actual': reported, 'estimated_observable': estimate,
        'estimate_scope': ('host_transcript' if mode == 'replace' else
                           'reconstructed_checkpoint_with_host_context' if supplied else 'reconstructed_checkpoint'),
    }


def estimate_totals(reports):
    totals = {direction + '_tokens': (
        sum(known) if (known := [row[direction + '_tokens'] for row in reports
                                 if row[direction + '_tokens'] is not None]) else None)
        for direction in meter.DIRECTIONS}
    totals['total_tokens'] = (sum(totals.values()) if all(value is not None for value in totals.values()) else None)
    return totals


def summarize(state, stages, root):
    usage = state['usage']
    runtime = usage['deterministic_seconds']
    coordinator = usage.get('coordinator_actual', meter.actual())
    coord_context = usage.get('coordinator_context')
    if coord_context:
        batches = [coord_context['measurement']]
    else:
        instructions = (root / 'agents/colreg_to_rebeca.md').read_bytes().decode('utf-8')
        batches = [meter.estimate([meter.text_part('input', 'coordinator_instructions', instructions)],
                                  coordinator['model'])]
    if not coord_context or coord_context['mode'] == 'append':
        batches.extend(usage['coordinator_handoffs'])
    components = {'coordinator': {
        'agent': AGENTS['coordinator'], 'actual': coordinator,
        'estimated_observable': {**estimate_totals(batches), 'batches': batches,
                                 'source': 'tokenizer_observable_text'},
        'estimate_scope': ('host_transcript' if coord_context and coord_context['mode'] == 'replace' else
                           'reconstructed_handoffs_with_host_context' if coord_context else 'reconstructed_handoffs'),
    }}
    all_actual = [coordinator]
    all_specialist_estimates = []
    for stage, agent in AGENTS.items():
        if stage == 'coordinator' or (stage in OPTIONAL_STAGES and stage not in stages):
            continue
        passes = [call for call in state['llm'] if call['stage'] == stage]
        rows = [call.get('actual', meter.actual({'input_tokens': call['input_tokens'],
                                               'output_tokens': call['output_tokens']},
                                              source='legacy_checkpoint_flags', coverage='partial')) for call in passes]
        status = stages.get(stage, {}).get('status', 'not_run')
        if not rows:
            rows = [zero_for_status(status)]
        all_actual.extend(rows)
        estimates = [call['estimated_observable'] for call in passes if 'estimated_observable' in call]
        all_specialist_estimates.extend(estimates)
        components[stage] = {'agent': agent, 'status': status, 'checkpoint_responses': len(passes),
                             'models_reported': sorted({row['model'] for row in rows if row['model']}),
                             **meter.totals(rows), 'estimated_observable': estimate_totals(estimates),
                             'passes': passes}
    for stage in DETERMINISTIC:
        if stage == SCENARIO_VERIFICATION and stage not in stages:
            continue
        status = stages.get(stage, {}).get('status', 'not_run')
        row = meter.zero('deterministic')
        row['duration_seconds'] = runtime.get(stage)
        components[stage] = {'status': status, 'actual': row}
        all_actual.append(row)
    started, ended = usage.get('started_epoch'), usage.get('finished_epoch')
    return {
        'schema_version': '1.0', 'scope': 'pipeline_execution', 'run_id': usage['run_id'],
        'started_utc': datetime.fromtimestamp(started, timezone.utc).isoformat() if started is not None else None,
        'duration_seconds': round(ended - started, 3) if started is not None and ended is not None else None,
        'components': components, **meter.totals(all_actual),
        'specialist_estimated_observable_subtotal': estimate_totals(all_specialist_estimates),
        'notes': ['Actual totals require complete disjoint attribution for each field.',
                  'Cached input and reasoning output are subsets of input and output.',
                  'Tokenizer estimates cover visible text and are kept separate from provider counts.',
                  'Usage for independent evaluation or development is outside this run.'],
    }


def zero_for_status(status):
    # A specialist attempt may have failed before inference. Only zero the
    # stages known to have been reused, skipped or never reached.
    if status in {'reused', 'skipped', 'not_run', 'fallback'}:
        return meter.zero(status)
    return meter.actual()
