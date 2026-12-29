"""Exercise the optional understanding checkpoint with imported fixture responses."""
import json
from pathlib import Path

import pytest

from scripts.coordinator import pipeline
from scripts.utilities import token_usage
from scripts.utilities.experiment_store import (
    ENRICHED_REBECA, ENRICHMENT_DIAGNOSTICS, ENRICHMENT_PATCH, ROOT, UNDERSTANDING,
)
from tests.fixtures import RULE22A_HANDOFF, mock_reuse_reviews
from tests.integration.test_coordinator import invoke, mock_synthesis_response, resume, run_setup


@pytest.fixture
def tokenizer():
    try:
        return token_usage.get_tokenizer()[0]
    except (ValueError, OSError, ImportError) as exc:
        pytest.skip(str(exc))


def after_colreg(capsys, args):
    code, checkpoint = invoke(capsys, *args)
    assert code == 0 and checkpoint['stage'] == 'colreg_extraction'
    return resume(capsys, args, checkpoint, RULE22A_HANDOFF / 'colreg_extraction.json')


def patch_for(packet):
    payload = packet['input']
    return {
        'schema_version': '1.0',
        'source_sha256': payload['source']['sha256'],
        'skeleton_sha256': payload['deterministic_extraction']['sha256'],
        'annotations': {'state_variables': [{
            'class': 'Ship', 'name': 'ship_length', 'role': 'configuration',
            'description': 'Model length field initialized from the ship size argument',
            'basis': 'inferred', 'evidence': [{'line': 109, 'quote': 'int ship_length;'}],
        }]},
    }


def test_one_enrichment_call_between_extraction_and_binding(capsys, run_setup, tokenizer):
    common, exp, calls, _, _ = run_setup
    args = [*common, '--rebeca-understanding', 'required']
    code, second = after_colreg(capsys, args)
    assert code == 0 and second['stage'] == UNDERSTANDING
    assert second['agent'] == 'rebeca_understanding_agent'
    packet = Path(second['request'])
    original = exp.folder / 'rebeca_extraction.json'
    raw_inventory = original.read_bytes()
    request_text = packet.read_text()
    payload = json.loads(request_text)
    raw_source = (ROOT / 'inputs/rebeca/original_model.rebeca').read_text().splitlines()
    context = payload['input']['source']['text'].splitlines()
    assert len(context) == len(raw_source)
    elided = [(source, line) for source, line in zip(raw_source, context) if source != line]
    assert elided and all('local literal table entries omitted' in line and len(source) > 1024
                          for source, line in elided)
    assert context[108] == raw_source[108] and 'int ship_length;' in context[108]
    assert payload['input']['deterministic_extraction']['inventory'] == json.loads(raw_inventory)
    assert len(request_text.splitlines()) == 1
    assert second['estimated_input_tokens'] >= len(tokenizer.encode_ordinary(request_text))
    patch = patch_for(payload)
    response = Path(second['response_path'])
    response.write_text(json.dumps(patch))
    code, third = resume(capsys, args, second, response, '--execution', 'external')
    assert code == 0 and third['stage'] == 'binding'
    assert original.read_bytes() == raw_inventory
    assert pipeline.read(exp.folder / ENRICHMENT_PATCH) == patch
    assert pipeline.read(exp.folder / ENRICHMENT_DIAGNOSTICS)['rejected_annotations'] == []
    enriched = pipeline.read(exp.folder / ENRICHED_REBECA)
    assert enriched.pop('understanding') == patch
    assert enriched == json.loads(raw_inventory)
    projected = pipeline.read(third['request'])['input']['rebeca_extraction']
    assert projected['understanding']['annotations'] == patch['annotations']

    binding = pipeline.read(RULE22A_HANDOFF / 'semantic_binding.json')
    binding_input = pipeline.read(third['request'])['input']
    binding = mock_reuse_reviews(binding, binding_input['colreg_extraction'], binding_input['rebeca_extraction'])
    mapped = next(x for x in binding['bindings'] if x['target']['variable'] == 'ship_length')
    mapped['evidence'].append({'input': 'rebeca',
                               'pointer': '/understanding/annotations/state_variables/0/evidence/0'})
    binding_path = Path(third['response_path'])
    binding_path.write_text(json.dumps(binding))
    code, fourth = resume(capsys, args, third, binding_path)
    assert code == 0 and fourth['stage'] == 'synthesis'
    response, _ = mock_synthesis_response(fourth)
    code, terminal = resume(capsys, args, fourth, response)
    assert code == 0 and terminal['status'] == 'completed' and len(calls) == 1
    report = pipeline.read(terminal['report'])
    assert report['stages'][UNDERSTANDING]['status'] == 'executed'
    metering = pipeline.read(terminal['token_usage'])['components'][UNDERSTANDING]
    assert metering['checkpoint_responses'] == 1
    estimate = metering['estimated_observable']
    assert estimate['input_tokens'] == second['estimated_input_tokens']
    assert estimate['total_tokens'] == estimate['input_tokens'] + estimate['output_tokens']
    assert metering['passes'][0]['actual']['input_tokens'] is None
    assert metering['passes'][0]['checkpoint_wall_seconds'] >= 0

    code, again = invoke(capsys, *args)
    assert code == 0 and again['status'] == 'completed'
    assert pipeline.read(again['report'])['stages'][UNDERSTANDING]['status'] == 'reused'
    assert len(calls) == 1

    saved = (exp.folder / ENRICHED_REBECA).read_bytes()
    fresh = [*common, '--full-rerun', '--rebeca-understanding', 'optional']
    code, replacement = after_colreg(capsys, fresh)
    assert code == 0 and replacement['stage'] == UNDERSTANDING
    bad = Path(replacement['response_path'])
    bad.write_text('{}')
    code, fallback = resume(capsys, fresh, replacement, bad)
    assert code == 0 and fallback['stage'] == 'binding'
    assert 'understanding' not in pipeline.read(fallback['request'])['input']['rebeca_extraction']
    assert (exp.folder / ENRICHED_REBECA).read_bytes() == saved

    code, disabled = invoke(capsys, *common, '--rebeca-understanding', 'off')
    assert code == 0 and disabled['stage'] == 'binding'
    projected = pipeline.read(disabled['request'])['input']['rebeca_extraction']
    assert 'understanding' not in projected
    assert original.read_bytes() == raw_inventory

    original.write_bytes(raw_inventory + b'\n')
    statuses = exp.inspect()['stages']
    assert statuses[UNDERSTANDING]['status'] == statuses['binding']['status'] == 'stale'


@pytest.mark.parametrize('failure', ['input_budget', 'invalid_patch', 'agent_error', 'tokenizer_unavailable'])
def test_optional_enrichment_falls_back_without_losing_extraction(capsys, run_setup, tokenizer,
                                                                  failure, monkeypatch):
    common, exp, _, _, _ = run_setup
    args = [*common, '--rebeca-understanding', 'optional']
    if failure == 'input_budget':
        args += ['--rebeca-input-budget', '1']
    if failure == 'tokenizer_unavailable':
        def unavailable():
            raise ValueError('tokenizer cache unavailable')
        monkeypatch.setattr(token_usage, 'get_tokenizer', unavailable)
    code, result = after_colreg(capsys, args)
    assert code == 0
    original = exp.folder / 'rebeca_extraction.json'
    prior = original.read_bytes()
    if failure == 'invalid_patch':
        assert result['stage'] == UNDERSTANDING
        response = Path(result['response_path'])
        response.write_text('{}')
        code, result = resume(capsys, args, result, response)
    elif failure == 'agent_error':
        assert result['stage'] == UNDERSTANDING
        code, result = invoke(capsys, *args, '--resume', result['request_id'],
                              '--agent-error', 'Specialist not available')
    assert code == 0 and result['stage'] == 'binding'
    assert result.get('warnings') and any(w['stage'] == UNDERSTANDING for w in result['warnings'])
    assert 'understanding' not in pipeline.read(result['request'])['input']['rebeca_extraction']
    assert original.read_bytes() == prior
    assert not (exp.folder / ENRICHED_REBECA).exists()
    record = exp.inspect()['stages'][UNDERSTANDING]['last_attempt']
    assert record['status'] == 'failed' and record['error']


def test_required_enrichment_rejects_over_budget_output(capsys, run_setup, tokenizer):
    common, exp, calls, _, _ = run_setup
    args = [*common, '--rebeca-understanding', 'required', '--rebeca-output-budget', '1']
    code, second = after_colreg(capsys, args)
    assert code == 0 and second['stage'] == UNDERSTANDING
    original = exp.folder / 'rebeca_extraction.json'
    before = original.read_bytes()
    response = Path(second['response_path'])
    response.write_text(json.dumps(patch_for(pipeline.read(second['request']))))
    code, result = resume(capsys, args, second, response)
    assert code == 1 and result['error']['stage'] == UNDERSTANDING
    assert 'output budget exceeded' in result['error']['message']
    assert exp.inspect()['stages']['rebeca_extraction']['status'] == 'current'
    assert original.read_bytes() == before
    assert not (exp.folder / ENRICHED_REBECA).exists()
    assert not calls
