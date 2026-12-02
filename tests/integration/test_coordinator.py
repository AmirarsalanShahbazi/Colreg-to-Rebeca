"""Coordinator handoffs using saved specialist responses and an isolated RMC stub."""
import json
from pathlib import Path

import pytest

from scripts.coordinator import pipeline
from scripts.utilities.experiment_store import ROOT, Experiment
from tests.fixtures import RULE22A_HANDOFF, rule22a_synthesis_response


def invoke(capsys, *args):
    code = pipeline.main(['--rule-id', 'Rule22a', *map(str, args)])
    captured = capsys.readouterr()
    return code, json.loads(captured.out)


def resume(capsys, common, checkpoint, response, *extra):
    return invoke(capsys, *common, '--resume', checkpoint['request_id'],
                  '--response', response, *extra)


def test_discovery():
    rule, agent_id, colreg, model = pipeline.rule_inputs('Rule-22a', None, None)
    assert (rule, agent_id, colreg) == ('Rule22a', 'Rule-22a', ROOT / 'inputs/colreg/Rule22_baseline_colreg.txt')
    assert model == ROOT / 'inputs/rebeca/original_model.rebeca'
    assert pipeline.rule_inputs('Rule19ab', None, None)[:2] == ('Rule19ab', 'Rule-19')
    with pytest.raises(ValueError, match='Supply --colreg'):
        pipeline.rule_inputs('Rule999', None, None)


@pytest.fixture
def run_setup(tmp_path, monkeypatch):
    from scripts.binding import semantic_binding
    from scripts.synthesis import synthesis

    def forbidden(*args, **kwargs):
        pytest.fail('Coordinator attempted nested inference')

    monkeypatch.setattr(semantic_binding, 'call_codex', forbidden)
    monkeypatch.setattr(synthesis, 'invoke_codex', forbidden)
    jar = tmp_path / 'timing.jar'
    jar.write_bytes(b'stub')
    config = tmp_path / 'rmc.json'
    config.write_text(json.dumps({'jar': str(jar), 'sha256': pipeline.digest(jar)}))
    monkeypatch.setattr(pipeline, 'RMC_CONFIG', config)
    exp = Experiment('Rule22a', tmp_path / 'experiments')
    calls = []
    outcome = {'gate': 'satisfied', 'xml': 'satisfied'}

    def gate(**kwargs):
        calls.append(kwargs)
        status = outcome['gate']
        result = {'verified': status == 'satisfied', 'passes_gate': status == 'satisfied',
                  'verification_status': status, 'verification_outcome': status,
                  'rmc_exit_code': 0, 'vacuity_status': None, 'mutation_score': None,
                  'mutation_details': None, 'optional_checks': {'vacuity': 'disabled', 'mutation': 'disabled'},
                  'rmc_details': {'result_artifact': {}, 'model_out': {}}}
        folder = Path(kwargs['output_dir']) / 'rmc'
        folder.mkdir(parents=True)
        xml = folder / 'model_result.xml'
        xml.write_text(f'<model-checking-report><checked-property><result>{outcome["xml"]}'
                       '</result></checked-property></model-checking-report>')
        (folder / 'rmc_stderr.log').write_text('fixture diagnostic')
        result['rmc_details']['output_dir'] = str(folder)
        result['rmc_details']['result_artifact']['path'] = str(xml)
        if status == 'execution_failed':
            result['rmc_details']['model_out']['error'] = 'fixture timeout'
        return result

    monkeypatch.setattr(pipeline.verify_gate, 'run_verification_gate', gate)
    return ['--experiments-dir', str(exp.folder.parent)], exp, calls, outcome, jar


def mock_rebeca_response(checkpoint):
    request = pipeline.read(checkpoint['request'])['input']
    response = dict(request['structural_skeleton'])
    response['extraction_mode'] = 'hybrid_agentic'
    path = Path(checkpoint['response_path'])
    path.write_text(json.dumps(response))
    return path


def to_synthesis(capsys, common):
    code, first = invoke(capsys, *common)
    assert code == 0 and first['stage'] == 'colreg_extraction'
    request = pipeline.read(first['request'])
    assert request['agent'] == 'colreg_extractor'
    assert Path(request['instructions']) == ROOT / 'agents/colreg_extractor.md'
    assert Path(request['input']['colreg_input']).name == 'Rule22_baseline_colreg.txt'
    code, second = resume(capsys, common, first, RULE22A_HANDOFF / 'colreg_extraction.json')
    assert code == 0 and second['stage'] == 'rebeca_extraction'
    request = pipeline.read(second['request'])
    assert request['agent'] == 'rebeca_extractor'
    assert Path(request['instructions']) == ROOT / 'agents/rebeca_extractor.md'
    assert Path(request['schema']).name == 'rebeca_extraction.schema.json'
    assert 'source_context' in request['input'] and 'structural_skeleton' in request['input']
    rebeca_resp = mock_rebeca_response(second)
    code, third = resume(capsys, common, second, rebeca_resp)
    assert code == 0 and third['stage'] == 'binding'
    request = pipeline.read(third['request'])
    assert request['agent'] == 'semantic_binding_agent'
    assert Path(request['schema']).name == 'semantic-binding.schema.json'
    assert 'message_servers' not in request['input']['rebeca_extraction']['reactive_classes'][0]
    code, fourth = resume(capsys, common, third, RULE22A_HANDOFF / 'semantic_binding.json')
    assert code == 0 and fourth['stage'] == 'synthesis'
    request = pipeline.read(fourth['request'])
    assert request['agent'] == 'synthesis_agent'
    assert Path(request['schema']).name == 'synthesis.schema.json'
    assert request['input']['source_sha256'] == pipeline.digest(ROOT / 'inputs/rebeca/original_model.rebeca')
    return fourth


def mock_synthesis_response(checkpoint, *, with_property=True):
    request = pipeline.read(checkpoint['request'])['input']
    response = rule22a_synthesis_response(request)
    if not with_property:
        response['property_content'] = ''
        for requirement in response['requirements']:
            requirement['disposition'] = 'unresolved'
    path = Path(checkpoint['response_path'])
    path.write_text(json.dumps(response))
    return path, response['property_content']


def test_order_full_rerun_reuse_and_failed_verification(capsys, run_setup):
    common, exp, calls, outcome, jar = run_setup
    full = [*common, '--full-rerun']
    third = to_synthesis(capsys, full)
    assert not calls
    response, property_text = mock_synthesis_response(third)
    code, result = resume(capsys, full, third, response, '--input-tokens', '10')
    assert code == 0 and result['status'] == 'completed'
    report = pipeline.read(result['report'])
    assert all(v['status'] == 'executed' for v in report['stages'].values())
    assert report['binding_status'] == report['synthesis_status'] == 'partial'
    assert report['llm']['passes_reported_this_invocation'] == 4
    assert report['llm']['input_tokens'] is None  # three calls did not supply counts
    accounting = pipeline.read(result['token_usage'])
    assert accounting['actual_totals']['input_tokens'] is None
    assert accounting['reported_actual_subtotals']['input_tokens'] == 10
    extraction = accounting['components']['colreg_extraction']['passes'][0]
    assert extraction['actual']['input_tokens'] is None
    estimate = extraction['estimated_observable']
    if estimate['status'] == 'estimated':
        assert estimate['input_tokens'] > 0 and estimate['output_tokens'] > 0
        assert {p['label'] for p in estimate['parts']} == {
            'checkpoint_read', 'specialist_instructions', 'output_schema',
            'colreg_source', 'delegate_prompt', 'structured_response',
        }
    else:
        assert estimate['input_tokens'] is None and estimate['error']
    assert report['incomplete_checks'] == ['vacuity', 'mutation']
    assert calls[0]['jar'] == str(jar)
    assert Path(calls[0]['model']) == exp.folder / 'synthesis/model.rebeca'
    assert Path(calls[0]['property_file']) == exp.folder / 'synthesis/model.property'
    assert report['verification']['outcome'] == 'satisfied'
    assert report['regulatory_compliance'] == 'not_established'
    assert property_text and exp.folder.joinpath('synthesis/model.property').read_text() == property_text

    code, result = invoke(capsys, *common, '--reuse')
    report = pipeline.read(result['report'])
    assert code == 0 and all(report['stages'][s]['status'] == 'reused' for s in pipeline.STAGES)
    assert report['llm']['passes_reported_this_invocation'] == 0
    assert len(calls) == 1

    previous = (exp.folder / 'verification/result.json').read_bytes()
    outcome.update(gate='execution_failed', xml='unknown')
    third = to_synthesis(capsys, full)
    response, _ = mock_synthesis_response(third)
    code, result = resume(capsys, full, third, response)
    assert code == 1 and result['error']['stage'] == 'verification'
    report = pipeline.read(result['report'])
    assert report['verification']['outcome'] == 'execution_failed'
    assert report['verification']['error'] == 'fixture timeout'
    assert (exp.folder / 'verification/result.json').read_bytes() == previous
    assert exp.inspect()['stages']['verification']['last_attempt']['status'] == 'failed'


def test_stale_source_blocks_resume_then_rejects_stale_reuse(capsys, run_setup, tmp_path):
    common, exp, _, _, _ = run_setup
    source = tmp_path / 'rule.txt'
    source.write_bytes((ROOT / 'inputs/colreg/Rule22_baseline_colreg.txt').read_bytes())
    common += ['--colreg', str(source)]
    _, pending = invoke(capsys, *common)
    source.write_bytes(source.read_bytes() + b'\n')
    code, result = resume(capsys, common, pending, RULE22A_HANDOFF / 'colreg_extraction.json')
    assert code == 1 and result['error']['stage'] == 'colreg_extraction'
    assert 'changed' in result['error']['message']
    assert not (exp.folder / 'colreg_extraction.json').exists()

    _, pending = invoke(capsys, *common)
    _, binding = resume(capsys, common, pending, RULE22A_HANDOFF / 'colreg_extraction.json')
    source.write_bytes(source.read_bytes() + b'\n')
    code, result = resume(capsys, common, binding, RULE22A_HANDOFF / 'semantic_binding.json')
    assert code == 1 and 'colreg_extraction changed' in result['error']['message']
    _, pending = invoke(capsys, *common)
    assert pending['stage'] == 'colreg_extraction'


def test_valid_partial_without_property_skips_verification(capsys, run_setup):
    common, exp, calls, _, _ = run_setup
    checkpoint = to_synthesis(capsys, common)
    path, _ = mock_synthesis_response(checkpoint, with_property=False)
    code, result = resume(capsys, common, checkpoint, path)
    assert code == 0 and result['status'] == 'partial'
    report = pipeline.read(result['report'])
    assert report['stages']['verification']['status'] == 'skipped'
    assert report['property'] is None and report['unresolved']
    assert not calls
    path.unlink()  # Scratch response is not a durable cache dependency.
    assert exp.inspect()['stages']['synthesis']['status'] == 'current'


def test_bad_contract_fails_before_python_extraction(capsys, run_setup):
    common, exp, calls, _, _ = run_setup
    _, checkpoint = invoke(capsys, *common)
    path = Path(checkpoint['response_path'])
    path.write_text('{}')
    code, result = resume(capsys, common, checkpoint, path)
    assert code == 1 and result['error']['stage'] == 'colreg_extraction'
    assert exp.inspect()['stages']['colreg_extraction']['last_attempt']['status'] == 'failed'
    assert not (exp.folder / 'rebeca_extraction.json').exists()
    assert not calls


def test_bad_rebeca_extraction_fails_before_binding(capsys, run_setup):
    common, exp, calls, _, _ = run_setup
    _, first = invoke(capsys, *common)
    code, second = resume(capsys, common, first, RULE22A_HANDOFF / 'colreg_extraction.json')
    assert code == 0 and second['stage'] == 'rebeca_extraction'
    request = pipeline.read(second['request'])['input']
    bad = dict(request['structural_skeleton'])
    bad['extraction_mode'] = 'hybrid_agentic'
    bad['reactive_classes'][0]['state_variables'][0]['name'] = 'hallucinated_var'
    path = Path(second['response_path'])
    path.write_text(json.dumps(bad))
    code, result = resume(capsys, common, second, path)
    assert code == 1 and result['error']['stage'] == 'rebeca_extraction'
    assert exp.inspect()['stages']['rebeca_extraction']['last_attempt']['status'] == 'failed'
    assert not (exp.folder / 'rebeca_extraction.json').exists()
    assert not calls


@pytest.mark.parametrize(('gate', 'xml_status', 'expected'), [
    ('violated', 'queue overflow', 'queue_overflow'),
    ('violated', 'assertion failed', 'violated'),
    ('unknown', 'unknown', 'unknown'),
    ('satisfied', 'satisfied', 'satisfied'),
    ('execution_failed', 'unknown', 'execution_failed'),
])
def test_verification_interpretation(tmp_path, gate, xml_status, expected):
    xml = tmp_path / 'result.xml'
    xml.write_text(f'<report><checked-property><result>{xml_status}</result></checked-property></report>')
    result = {'verification_status': gate, 'rmc_details': {}, 'optional_checks': {}}
    assert pipeline.verification_summary(result, xml)['outcome'] == expected


@pytest.mark.parametrize('binding_coverage', ['complete', 'partial'])
def test_scoped_usage_finalization_and_deterministic_zero_counts(capsys, run_setup, tmp_path, monkeypatch,
                                                                 binding_coverage):
    from scripts.utilities import token_usage as meter
    from types import SimpleNamespace

    # A predictable encoder isolates attribution from package/cache setup.
    def encoder_fixture():
        encoder = SimpleNamespace(encode_ordinary=lambda text: text.split())
        return encoder, 'fixture', lambda _: 'o200k_base'

    monkeypatch.setattr(meter, 'get_tokenizer', encoder_fixture)
    common, exp, calls, _, _ = run_setup
    common += ['--full-rerun']
    _, first = invoke(capsys, *common)
    assert first['delegation_prompt'] and first['run_id']

    def reported(scope, scope_id, evidence, count, coverage='complete'):
        path = tmp_path / (evidence + '.json')
        path.write_text(json.dumps({'scope': scope, 'scope_id': scope_id, 'source': 'fixture_provider',
                                    'coverage': coverage, 'evidence_ids': [evidence],
                                    'input_tokens': count, 'cached_input_tokens': 2,
                                    'output_tokens': 6, 'reasoning_tokens': 3,
                                    'model_invocations': 2, 'duration_seconds': 1.25, 'model': 'gpt-5'}))
        return path

    first_usage = reported('specialist_checkpoint', first['request_id'], 'first', 10)
    code, rebeca_cp = resume(capsys, common, first, RULE22A_HANDOFF / 'colreg_extraction.json',
                             '--usage-file', first_usage, '--execution', 'native')
    assert code == 0 and rebeca_cp['stage'] == 'rebeca_extraction'
    assert rebeca_cp['run_id'] == first['run_id']
    rebeca_usage = reported('specialist_checkpoint', rebeca_cp['request_id'], 'rebeca', 15)
    code, second = resume(capsys, common, rebeca_cp, mock_rebeca_response(rebeca_cp),
                          '--usage-file', rebeca_usage, '--execution', 'native')
    assert code == 0 and second['stage'] == 'binding'
    assert second['run_id'] == first['run_id']
    context = tmp_path / 'context.json'
    context.write_text(json.dumps({'mode': 'replace', 'parts': [
        {'direction': 'input', 'label': 'observed_tool', 'text': 'actual tool result'},
        {'direction': 'output', 'label': 'observed_response', 'text': 'actual response'},
    ]}))
    second_usage = reported('specialist_checkpoint', second['request_id'], 'second', 20, binding_coverage)
    code, third = resume(capsys, common, second, RULE22A_HANDOFF / 'semantic_binding.json',
                         '--usage-file', second_usage, '--observed-context', context)
    assert code == 0
    response, _ = mock_synthesis_response(third)
    third_usage = reported('specialist_checkpoint', third['request_id'], 'third', 30)
    code, terminal = resume(capsys, common, third, response, '--usage-file', third_usage)
    assert code == 0 and len(calls) == 1
    report = pipeline.read(terminal['token_usage'])
    assert Path(terminal['token_usage']) == exp.folder / 'token_usage.json'
    assert report['actual_totals']['total_tokens'] is None
    assert report['reported_actual_subtotals']['total_tokens'] == 99
    legacy = pipeline.read(terminal['report'])['llm']
    assert legacy['input_tokens'] == (75 if binding_coverage == 'complete' else None)
    assert legacy['output_tokens'] == (24 if binding_coverage == 'complete' else None)
    binding = report['components']['binding']['passes'][0]
    assert binding['actual']['model_invocations'] == 2
    assert binding['actual']['duration_seconds'] == 1.25
    assert binding['checkpoint_wall_seconds'] >= 0
    assert binding['estimated_observable']['input_tokens'] == 3
    assert binding['estimated_observable']['output_tokens'] == 2
    for stage in ('verification', 'reporting'):
        actual = report['components'][stage]['actual']
        assert actual['total_tokens'] == actual['model_invocations'] == 0
        assert actual['duration_seconds'] >= 0

    overlap = reported('coordinator_exclusive', first['run_id'], 'first', 20)
    code, failed = invoke(capsys, *common, '--finalize-usage', first['run_id'],
                          '--coordinator-usage-file', overlap)
    assert code == 1 and 'overlaps' in failed['error']['message']
    assert pipeline.read(terminal['token_usage']) == report
    coordinator_usage = reported('coordinator_exclusive', first['run_id'], 'coord', 40)
    for _ in range(2):  # A replacement snapshot cannot add itself to run totals.
        code, result = invoke(capsys, *common, '--finalize-usage', first['run_id'],
                              '--coordinator-usage-file', coordinator_usage, '--coordinator-context', context)
        assert code == 0 and result['status'] == 'usage_finalized'
        report = pipeline.read(result['token_usage'])
        recorded = {
            'input_tokens': 115, 'cached_input_tokens': 10, 'output_tokens': 30,
            'reasoning_tokens': 15, 'total_tokens': 145, 'model_invocations': 10,
        }
        assert report['reported_actual_subtotals'] == recorded
        assert report['actual_totals'] == (
            recorded if binding_coverage == 'complete' else dict.fromkeys(recorded))
        assert report['components']['coordinator']['estimated_observable']['input_tokens'] == 3
    assert len(calls) == 1
    historical = exp.folder.joinpath('token_usage.json').read_bytes()
    code, result = invoke(capsys, '--experiments-dir', exp.folder.parent, '--reuse')
    assert code == 0 and Path(result['token_usage']).name == 'last-token-usage.json'
    assert exp.folder.joinpath('token_usage.json').read_bytes() == historical

    durable = exp.folder / 'token_usage.json'
    durable.unlink()  # Simulate cached stage artifacts from before usage was published.
    reuse = ['--experiments-dir', exp.folder.parent, '--reuse']
    code, reused = invoke(capsys, *reuse)
    assert code == 0 and Path(reused['token_usage']) == durable
    code, finalized = invoke(capsys, *reuse, '--finalize-usage', reused['run_id'],
                             '--coordinator-context', context)
    assert code == 0
    assert finalized['token_usage'] == reused['token_usage']
    assert pipeline.read(durable)['components']['coordinator']['estimated_observable']['input_tokens'] == 3
    assert len(calls) == 1
