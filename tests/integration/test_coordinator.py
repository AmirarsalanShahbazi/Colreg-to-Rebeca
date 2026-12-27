"""Coordinator handoffs using saved specialist responses and an isolated RMC stub."""
import json
from pathlib import Path

import pytest

from scripts.coordinator import pipeline
from scripts.utilities.experiment_store import ROOT, Experiment
from tests.fixtures import RULE22A_HANDOFF, mock_reuse_reviews, rule22a_synthesis_response


def invoke(capsys, *args, rule_id='Rule22a'):
    code = pipeline.main(['--rule-id', rule_id, *map(str, args)])
    captured = capsys.readouterr()
    return code, json.loads(captured.out)


def resume(capsys, common, checkpoint, response, *extra, rule_id='Rule22a'):
    return invoke(capsys, *common, '--resume', checkpoint['request_id'],
                  '--response', response, *extra, rule_id=rule_id)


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
    return ['--experiments-dir', str(exp.folder.parent), '--no-model-refinement'], exp, calls, outcome, jar


def reviewed_binding(checkpoint):
    packet = pipeline.read(checkpoint['request'])['input']
    result = pipeline.read(RULE22A_HANDOFF / 'semantic_binding.json')
    path = Path(checkpoint['response_path'])
    path.write_text(json.dumps(mock_reuse_reviews(result, packet['colreg_extraction'], packet['rebeca_extraction'])))
    return path


def to_synthesis(capsys, common):
    code, first = invoke(capsys, *common)
    assert code == 0 and first['stage'] == 'colreg_extraction'
    request = pipeline.read(first['request'])
    assert request['agent'] == 'colreg_extractor'
    assert Path(request['instructions']) == ROOT / 'agents/colreg_extractor.md'
    assert Path(request['input']['colreg_input']).name == 'Rule22_baseline_colreg.txt'
    code, second = resume(capsys, common, first, RULE22A_HANDOFF / 'colreg_extraction.json')
    assert code == 0 and second['stage'] == 'binding'
    request = pipeline.read(second['request'])
    assert request['agent'] == 'semantic_binding_agent'
    assert Path(request['schema']).name == 'semantic-binding.schema.json'
    assert 'message_servers' not in request['input']['rebeca_extraction']['reactive_classes'][0]
    code, third = resume(capsys, common, second, reviewed_binding(second))
    assert code == 0 and third['stage'] == 'synthesis'
    request = pipeline.read(third['request'])
    assert request['agent'] == 'synthesis_agent'
    assert Path(request['schema']).name == 'synthesis.schema.json'
    assert request['input']['source_sha256'] == pipeline.digest(ROOT / 'inputs/rebeca/original_model.rebeca')
    return third


@pytest.mark.parametrize('change,error', [
    ({'subjects': []}, None),
    ({'subjects': ['invented_vessel']}, 'Unknown statement subjects'),
    ({'applies_when': ['stmt99']}, 'Dangling COLREG statement dependency'),
    ({'applies_when': ['stmt02']}, 'Dependency must be scope or condition'),
])
def test_extraction_subject_and_dependency_contract(capsys, run_setup, tmp_path, change, error):
    common, exp, *_ = run_setup
    _, first = invoke(capsys, *common)
    colreg = pipeline.read(RULE22A_HANDOFF / 'colreg_extraction.json')
    colreg['extraction']['statements'][1].update(change)
    saved = tmp_path / 'extraction.json'
    saved.write_text(json.dumps(colreg))
    code, result = resume(capsys, common, first, saved)
    if error:
        assert code == 1
        assert result['error'] == {'stage': 'colreg_extraction', 'message': error}
        assert not (exp.folder / 'colreg_extraction.json').exists()
    else:
        assert code == 0 and result['stage'] == 'binding'
        packet = pipeline.read(result['request'])['input']['colreg_extraction']
        assert packet == colreg
        assert all('stmt02' not in ids for ids in pipeline.binding.expected_keys(packet).values())


def test_entirely_subjectless_extraction_reports_unsupported_requirements(capsys, run_setup, tmp_path):
    common, exp, calls, *_ = run_setup
    rule_id = 'ExternalApproval'
    folder = Experiment(rule_id, exp.folder.parent).folder
    source = tmp_path / 'external-approval.txt'
    scope, obligation = 'During a declared inspection period', 'Approval shall be recorded.'
    source.write_text(f'{scope}, {obligation}\n')
    common = [*common, '--colreg', source]
    code, extraction = invoke(capsys, *common, rule_id=rule_id)
    assert code == 0 and extraction['stage'] == 'colreg_extraction'
    extracted = dict(status='ok', rule_id=rule_id, open_assumptions=[], extraction={
        'entities': [], 'references': [], 'statements': [
            dict(id='stmt01', role='scope', concept='declared_inspection_period', source_text=scope,
                 predicate=scope, subjects=[], operator=None, value=None, unit=None, applies_when=[]),
            dict(id='stmt02', role='obligation', concept='approval_record', source_text=obligation,
                 predicate=obligation, subjects=[], operator=None, value=None, unit=None, applies_when=['stmt01']),
        ],
    })
    response = Path(extraction['response_path'])
    response.write_text(json.dumps(extracted))
    code, binding = resume(capsys, common, extraction, response, rule_id=rule_id)
    assert code == 0 and binding['stage'] == 'binding'
    binding_input = pipeline.read(binding['request'])['input']['colreg_extraction']
    assert binding_input == extracted
    assert pipeline.binding.expected_keys(binding_input) == {}

    bound = dict(status='ok', rule_id=rule_id, bindings=[], unresolved_concepts=[])
    response = Path(binding['response_path'])
    response.write_text(json.dumps(bound))
    code, synthesis = resume(capsys, common, binding, response, rule_id=rule_id)
    assert code == 0 and synthesis['stage'] == 'synthesis'
    plan = pipeline.read(synthesis['request'])['input']
    assert plan['colreg'] == extracted and plan['binding'] == bound
    assert plan['eligible_statements'] == [] and plan['canonical_supported_property'] == ''
    assert all('No participant scope' in plan['blocked'][sid] for sid in ('stmt01', 'stmt02'))
    assert 'Unresolved prerequisite stmt01' in plan['blocked']['stmt02']

    requirements = [dict(statement_id=sid, disposition='unresolved', reason='; '.join(reasons))
                    for sid, reasons in plan['blocked'].items()]
    unresolved = [f"{record['statement_id']}: {record['reason']}" for record in requirements]
    response = Path(synthesis['response_path'])
    response.write_text(json.dumps(dict(property_content='', patches=[], requirements=requirements,
                                        unresolved=unresolved)))
    code, terminal = resume(capsys, common, synthesis, response, rule_id=rule_id)
    assert code == 0 and terminal['status'] == 'partial'
    assert pipeline.read(folder / 'colreg_extraction.json') == extracted
    assert pipeline.read(folder / 'semantic_binding.json') == bound
    report = pipeline.read(terminal['report'])
    assert report['synthesis_status'] == 'partial' and report['unresolved'] == unresolved
    assert report['property'] is None and report['verification'] is None
    assert report['stages']['verification']['status'] == 'skipped'
    assert not (folder / 'synthesis/model.property').exists() and not calls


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
    assert report['llm']['passes_reported_this_invocation'] == 3
    assert report['llm']['input_tokens'] is None  # two calls did not supply counts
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
    code, second = resume(capsys, common, first, RULE22A_HANDOFF / 'colreg_extraction.json',
                          '--usage-file', first_usage, '--execution', 'native')
    assert code == 0
    assert second['run_id'] == first['run_id']
    context = tmp_path / 'context.json'
    context.write_text(json.dumps({'mode': 'replace', 'parts': [
        {'direction': 'input', 'label': 'observed_tool', 'text': 'actual tool result'},
        {'direction': 'output', 'label': 'observed_response', 'text': 'actual response'},
    ]}))
    second_usage = reported('specialist_checkpoint', second['request_id'], 'second', 20, binding_coverage)
    code, third = resume(capsys, common, second, reviewed_binding(second),
                         '--usage-file', second_usage, '--observed-context', context)
    assert code == 0
    response, _ = mock_synthesis_response(third)
    third_usage = reported('specialist_checkpoint', third['request_id'], 'third', 30)
    code, terminal = resume(capsys, common, third, response, '--usage-file', third_usage)
    assert code == 0 and len(calls) == 1
    report = pipeline.read(terminal['token_usage'])
    assert Path(terminal['token_usage']) == exp.folder / 'token_usage.json'
    assert report['actual_totals']['total_tokens'] is None
    assert report['reported_actual_subtotals']['total_tokens'] == 78
    legacy = pipeline.read(terminal['report'])['llm']
    assert legacy['input_tokens'] == (60 if binding_coverage == 'complete' else None)
    assert legacy['output_tokens'] == (18 if binding_coverage == 'complete' else None)
    binding = report['components']['binding']['passes'][0]
    assert binding['actual']['model_invocations'] == 2
    assert binding['actual']['duration_seconds'] == 1.25
    assert binding['checkpoint_wall_seconds'] >= 0
    assert binding['estimated_observable']['input_tokens'] == 3
    assert binding['estimated_observable']['output_tokens'] == 2
    for stage in ('rebeca_extraction', 'verification', 'reporting'):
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
            'input_tokens': 100, 'cached_input_tokens': 8, 'output_tokens': 24,
            'reasoning_tokens': 12, 'total_tokens': 124, 'model_invocations': 8,
        }
        assert report['reported_actual_subtotals'] == recorded
        assert report['actual_totals'] == (
            recorded if binding_coverage == 'complete' else dict.fromkeys(recorded))
        assert report['components']['coordinator']['estimated_observable']['input_tokens'] == 3
    assert len(calls) == 1
    historical = exp.folder.joinpath('token_usage.json').read_bytes()
    code, result = invoke(capsys, '--experiments-dir', exp.folder.parent, '--reuse', '--no-model-refinement')
    assert code == 0 and Path(result['token_usage']).name == 'last-token-usage.json'
    assert exp.folder.joinpath('token_usage.json').read_bytes() == historical

    durable = exp.folder / 'token_usage.json'
    durable.unlink()  # Simulate cached stage artifacts from before usage was published.
    reuse = ['--experiments-dir', exp.folder.parent, '--reuse', '--no-model-refinement']
    code, reused = invoke(capsys, *reuse)
    assert code == 0 and Path(reused['token_usage']) == durable
    code, finalized = invoke(capsys, *reuse, '--finalize-usage', reused['run_id'],
                             '--coordinator-context', context)
    assert code == 0
    assert finalized['token_usage'] == reused['token_usage']
    assert pipeline.read(durable)['components']['coordinator']['estimated_observable']['input_tokens'] == 3
    assert len(calls) == 1


def test_static_scenarios_use_one_checkpoint_and_existing_gate(capsys, run_setup, tmp_path):
    common, exp, calls, _, _ = run_setup
    common += ['--verification-scenarios']
    third = to_synthesis(capsys, common)
    response, prop = mock_synthesis_response(third)
    code, fourth = resume(capsys, common, third, response)
    assert code == 0 and fourth['stage'] == 'verification_planning'
    assert fourth['agent'] == 'verification_agent' and not calls
    request = pipeline.read(fourth['request'])['input']
    assert request['property'] == prop
    assert 'model' not in request and request['model_evidence']['classes']
    plan = tmp_path / 'plan.json'
    plan.write_text(json.dumps({'scenarios': [{'id': 'baseline', 'reason': 'Check observed baseline',
                                              'source_quote': request['clause'].splitlines()[0],
                                              'expected': 'unknown', 'assignments': {}}], 'unresolved': []}))
    code, terminal = resume(capsys, common, fourth, plan)
    assert code == 0 and terminal['status'] == 'partial'
    assert len(calls) == 1
    assert Path(calls[0]['property_file']).read_bytes() == prop.encode()
    assert calls[0]['model_out_timeout_seconds'] == 120
    assert calls[0]['model_out_retry_timeout_seconds'] == 300
    saved = pipeline.read(exp.folder / 'scenario_verification/summary.json')
    assert saved['scenarios'][0]['checker_status'] == 'satisfied'
    assert (exp.folder / 'scenario_verification/baseline/model_result.xml').is_file()
    code, reused = invoke(capsys, *common)
    assert code == 0 and reused['status'] == 'partial' and len(calls) == 1
    records = pipeline.read(reused['report'])['stages']
    assert records['verification_planning']['status'] == records['scenario_verification']['status'] == 'reused'

    code, rechecked = invoke(capsys, *common, '--model-out-timeout-seconds', '180',
                             '--model-out-retry-timeout-seconds', '360')
    assert code == 0 and len(calls) == 2
    records = pipeline.read(rechecked['report'])['stages']
    assert records['verification_planning']['status'] == 'reused'
    assert records['scenario_verification']['status'] == 'executed'
    assert calls[1]['model_out_timeout_seconds'] == 180
    assert calls[1]['model_out_retry_timeout_seconds'] == 360
