"""Telemetry tests use synthetic events and existing workflow fixtures."""
import json

import pytest

from scripts.utilities import token_usage as meter


def lines(*events):
    return '\n'.join(json.dumps(event) for event in events)


def event(input_tokens, output_tokens, cached, reasoning):
    return {'type': 'turn.completed', 'usage': {
        'input_tokens': input_tokens, 'output_tokens': output_tokens,
        'cached_input_tokens': cached, 'reasoning_output_tokens': reasoning,
    }}


def test_cli_cumulative_snapshots_and_openai_token_subsets():
    stdout = lines({'type': 'thread.started', 'thread_id': 'one'},
                   event(10, 5, 2, 3), event(30, 15, 8, 4))
    usage = meter.codex_exec_usage(stdout, finished=True, duration_seconds=2.5)
    assert {key: usage[key] for key in meter.TOKEN_FIELDS} == {
        'input_tokens': 30, 'cached_input_tokens': 8, 'output_tokens': 15,
        'reasoning_tokens': 4, 'total_tokens': 45,
    }
    assert usage['cli_turns_completed'] == 2
    assert usage['model_invocations'] is None
    assert usage['duration_seconds'] == 2.5


def test_cli_default_zero_and_missing_events_are_unknown():
    usage = meter.codex_exec_usage(lines(event(0, 0, 0, 0)), finished=True)
    assert usage['input_tokens'] is None and usage['coverage'] == 'unavailable'
    usage = meter.codex_exec_usage(lines(event(10, 5, 2, 3), {'type': 'turn.failed'}), finished=False)
    assert usage['total_tokens'] == 15 and usage['coverage'] == 'partial'


def test_cli_retries_record_each_process_without_duplicate_streams(tmp_path):
    first = tmp_path / 'first.jsonl'
    second = tmp_path / 'second.jsonl'
    first.write_text(lines({'type': 'thread.started', 'thread_id': 'one'}, event(10, 4, 2, 1),
                           {'type': 'turn.failed'}))
    second.write_text(lines({'type': 'thread.started', 'thread_id': 'two'}, event(30, 15, 8, 4)))
    report = meter.cli_attempts([first, second], finished=True)
    assert report['cli_process_attempts'] == 2
    assert report['model_invocations'] is None
    assert report['actual_totals']['total_tokens'] is None
    assert report['reported_actual_subtotals']['total_tokens'] == 59
    assert len(report['cli_attempts']) == 2
    with pytest.raises(ValueError, match='overlaps'):
        meter.cli_attempts([first, first], finished=True)


@pytest.mark.parametrize('value, message', [
    ({'input_tokens': 3, 'cached_input_tokens': 4}, 'exceeds'),
    ({'output_tokens': 2, 'reasoning_tokens': 3}, 'exceeds'),
    ({'input_tokens': 3, 'output_tokens': 3, 'total_tokens': 9}, 'must equal'),
    ({'model_invocations': True}, 'nonnegative integer'),
])
def test_reported_count_validation(value, message):
    with pytest.raises(ValueError, match=message):
        meter.actual(value)


def test_session_and_wrong_checkpoint_telemetry_cannot_be_attributed(tmp_path):
    path = tmp_path / 'usage.json'
    for scope, scope_id in [('session', 'wanted'), ('specialist_checkpoint', 'wrong')]:
        path.write_text(json.dumps({'scope': scope, 'scope_id': scope_id}))
        with pytest.raises(ValueError, match='scoped to specialist_checkpoint wanted'):
            meter.read_reported(path, 'specialist_checkpoint', 'wanted')


def test_genuine_tokenizer_counts_visible_parts_only():
    try:
        tokenizer, _, _ = meter.get_tokenizer()
    except (ValueError, ImportError):
        pytest.skip('Install and prepare the optional observable tokenizer')
    parts = [meter.text_part('input', 'instructions', 'Read Rule 22(a).'),
             meter.text_part('input', 'tool', 'Tool result: 你好'),
             meter.text_part('output', 'response', '<|endoftext|>')]
    report = meter.estimate(parts, 'gpt-5')
    assert report['model_compatibility'] == 'matches_tokenizer'
    counts = [len(tokenizer.encode_ordinary(p['text'])) for p in parts]
    assert report['input_tokens'] == sum(counts[:2])
    assert report['output_tokens'] == counts[2]
    assert report['hidden_context_and_reasoning'] == 'unavailable'
    assert 'text' not in report['parts'][0]
    assert meter.estimate(parts, 'gpt-4')['model_compatibility'] == 'approximation_different_encoding'


def test_estimate_is_unavailable_without_tokenizer(monkeypatch):
    def missing():
        raise ImportError('tokenizer missing')

    monkeypatch.setattr(meter, 'get_tokenizer', missing)
    report = meter.estimate([meter.text_part('input', 'instructions', 'payload')])
    assert report['input_tokens'] is None and report['status'] == 'unavailable'
