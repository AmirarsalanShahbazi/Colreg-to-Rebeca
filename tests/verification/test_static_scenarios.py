from hashlib import sha256
from pathlib import Path

import pytest

from verification.static_scenarios import execute, prepare
from verification.utils import EXTERNAL_STATE_MARKER


MODEL = f"""
reactiveclass Vessel(3) {{
  statevars {{
    int length;
    boolean operating; {EXTERNAL_STATE_MARKER}
    boolean red; {EXTERNAL_STATE_MARKER}
    boolean green; {EXTERNAL_STATE_MARKER}
    boolean white; {EXTERNAL_STATE_MARKER}
    boolean redGreen;
  }}
  Vessel(int size) {{
    length = size;
    self.poll();
  }}
  msgsrv poll() {{
    if (length > 0) {{ self.poll() after(1); }}
  }}
}}
main {{ Vessel s(): (20); }}
""".encode()
CLAUSE = 'When operating, exhibit red and green or white.'
PROPERTY = b"""property {
  define {
    ap_operation = (s.operating == true);
    ap_length = (s.length >= 20);
    ap_red = (s.red == true);
    ap_green = (s.green == true);
    ap_white = (s.white == true);
  }
  Assertion {
    lights: !(ap_operation && ap_length) || ((ap_red && ap_green) || ap_white);
  }
}
"""


def report(source=MODEL):
    actor = {'class': 'Vessel', 'instances': ['s']}
    return {
        'model_sha256': sha256(source).hexdigest(),
        'unit_assessments': [{'model_class': 'Vessel', 'model_field': 'length',
                              'compatibility': 'matching', 'model_unit_normalized': 'm',
                              'comparison': {'literal': '20'}, 'regulatory_value': 20}],
        'verification_inputs': [{'kind': 'independent', 'variable': field, 'type': 'boolean',
                                 'requirement': {'actor': actor, 'unit': None}}
                                for field in ('operating', 'red', 'green', 'white')],
        'deferred_observations': [{'kind': 'derived', 'variable': 'redGreen', 'type': 'boolean',
                                   'combine': 'all', 'requirement': {'actor': actor},
                                   'operands': [{'field': field, 'value': True} for field in ('red', 'green')]}],
    }


def scenario(name, length=20, operating=True, red=True, green=True, white=False,
             expected='applicable_compliant'):
    return {'id': name, 'reason': 'Exercise the threshold or a signal alternative.', 'source_quote': CLAUSE,
            'expected': expected,
            'assignments': {f's.{field}': {'value': value} for field, value in
                            dict(operating=operating, red=red, green=green, white=white).items()}
            | {'s.length': {'value': length, 'unit': 'm'}}}


def plan(*cases):
    return {'scenarios': list(cases), 'unresolved': []}


def test_initial_boundary_applicability_and_compound_coverage():
    cases, coverage = prepare(plan(scenario('below', 19, expected='inapplicable'),
                                   scenario('equal'), scenario('above', 21, red=False, green=False, white=True),
                                   scenario('inactive', operating=False, expected='inapplicable'),
                                   scenario('violate', green=False, expected='applicable_violating')),
                              CLAUSE, MODEL, PROPERTY, report())
    assert set(coverage['covered']) >= {'ap_length@20:below', 'ap_length@20:equal', 'ap_length@20:above',
                                        'lights:guard_true', 'lights:guard_false', 'lights:alternative_1:1',
                                        'lights:alternative_1:2', 'lights:violating', 'lights:compliant'}
    assert not coverage['missing']
    result = cases[0][1]
    assert EXTERNAL_STATE_MARKER.encode() not in result
    assert b'redGreen = red && green;' in result
    assert b'length = size;' in result and b'self.poll() after(1);' in result
    assert b'Vessel s(): (19, true, true, true, false);' in result


@pytest.mark.parametrize('change, message', [
    (lambda cases: cases[0]['assignments'].pop('s.green'), 'Missing external'),
    (lambda cases: cases[0]['assignments']['s.length'].update(unit='ft'), 'matching unit'),
    (lambda cases: cases[0]['assignments']['s.red'].update(value=1), 'Unsupported value'),
    (lambda cases: cases[0].update(source_quote='Invented quote'), 'exact source evidence'),
    (lambda cases: cases.append(scenario('duplicate')), 'duplicates another'),
    (lambda cases: cases[0]['assignments'].update({'s.redGreen': {'value': True}}), 'derived field'),
])
def test_rejects_invalid_plan(change, message):
    data = plan(scenario('equal'))
    change(data['scenarios'])
    with pytest.raises(ValueError, match=message):
        prepare(data, CLAUSE, MODEL, PROPERTY, report())


def test_unknown_units_keep_symbolic_limitation():
    data = report()
    data['unit_assessments'][0].update(compatibility='unknown')
    case = scenario('symbolic')
    with pytest.raises(ValueError, match='established matching unit'):
        prepare(plan(case), CLAUSE, MODEL, PROPERTY, data)
    del case['assignments']['s.length']
    _, coverage = prepare(plan(case), CLAUSE, MODEL, PROPERTY, data)
    assert coverage['unresolved'] and not any(item.startswith('ap_length@') for item in coverage['covered'])


def test_converted_fractional_threshold_reports_unreachable_equal():
    data = report()
    data['unit_assessments'][0].update(compatibility='convertible',
                                       conversion={'exact_threshold': '39/2'})
    _, coverage = prepare(plan(scenario('below', 19), scenario('above')), CLAUSE, MODEL, PROPERTY, data)
    assert 'ap_length@39/2:equal' in coverage['missing']
    assert {'ap_length@39/2:below', 'ap_length@39/2:above'} <= set(coverage['covered'])


def test_per_case_gate_and_aggregation(tmp_path):
    prop = tmp_path / 'model.property'
    prop.write_bytes(PROPERTY)
    cases, coverage = prepare(plan(scenario('pass'), scenario('fail', green=False, expected='applicable_violating')),
                              CLAUSE, MODEL, PROPERTY, report())
    calls = []

    def gate(**kwargs):
        calls.append(kwargs)
        assert Path(kwargs['property_file']).read_bytes() == PROPERTY
        xml = Path(kwargs['output_dir']) / 'rmc' / 'model_result.xml'
        xml.parent.mkdir()
        xml.write_text('<fixture />')
        return {'verification_status': 'satisfied' if len(calls) == 1 else 'violated'}

    files = execute(cases, coverage, prop, tmp_path / 'rmc.jar', 'fixture', tmp_path, gate)
    assert len(calls) == 2
    assert calls[0]['model'] != calls[1]['model']
    assert all(call['skip_vacuity'] and call['skip_mutation'] for call in calls)
    assert 'scenario_verification/fail/model_result.xml' in files
    assert '"matches_expectation": true' in files['scenario_verification/summary.json'].read_text()


def test_literal_initializers_and_per_instance_inputs():
    source = MODEL.replace(b'Vessel(int size)', b'Vessel()').replace(b'length = size;', b'length = 20;')
    source = source.replace(b'Vessel s(): (20);', b'Vessel s(): (); Vessel t(): ();')
    case = scenario('one_actor_changed', 22)
    with pytest.raises(ValueError, match=r'Missing external observations: t\.green'):
        prepare(plan(case), CLAUSE, source, PROPERTY, report(source))
    case['assignments'].update({f't.{name}': {'value': False}
                                for name in ('operating', 'red', 'green', 'white')})
    cases, _ = prepare(plan(case), CLAUSE, source, PROPERTY, report(source))
    assert b'Vessel s(): (22, true, true, true, false);' in cases[0][1]
    assert b'Vessel t(): (20, false, false, false, false);' in cases[0][1]


def test_empty_plan_preserves_missing_goals():
    cases, coverage = prepare(plan(), CLAUSE, MODEL, PROPERTY, report())
    assert not cases and not coverage['covered']
    assert 'lights:alternative_1:2' in coverage['missing']


def test_explicit_default_is_a_duplicate_of_implicit_default():
    explicit = scenario('explicit')
    implicit = scenario('implicit')
    del implicit['assignments']['s.length']
    with pytest.raises(ValueError, match='duplicates another'):
        prepare(plan(explicit, implicit), CLAUSE, MODEL, PROPERTY, report())


def test_compact_planning_evidence_and_deduplication():
    from verification.static_scenarios import planning_input

    source = MODEL.decode().replace('self.poll();', 'self.poll();\n    // ' + 'bulk table ' * 200)
    synthesis = report(source.encode())
    synthesis['definition_bindings'] = [{'id': 'operating'}]
    packet = planning_input(CLAUSE, source, PROPERTY.decode(), synthesis,
                            {'definition_bindings': synthesis['definition_bindings']},
                            {'accepted': synthesis['verification_inputs']})
    assert 'bulk table' not in str(packet)
    assert len(packet['definition_bindings']) == 1
    assert len(packet['observations']) == len(synthesis['verification_inputs']) + 1
    vessel = packet['model_evidence']['classes'][0]
    assert vessel['instances'][0]['constructor_arguments']['size'] == '20'
    assert vessel['constructor']['parameter_mentions_in_body']['size'] == 1
    assert next(field for field in vessel['fields'] if field['name'] == 'length')['constructor_initialization']
    assert packet['synthesis_evidence']['unit_assessments'] == synthesis['unit_assessments']


def test_scenario_summary_preserves_baseline_and_reports_effective_retry(tmp_path):
    import json

    prop = tmp_path / 'model.property'
    prop.write_bytes(PROPERTY)
    cases, coverage = prepare(plan(scenario('pass')), CLAUSE, MODEL, PROPERTY, report())

    def gate(**kwargs):
        assert kwargs['model_out_timeout_seconds'] == 120
        assert kwargs['model_out_retry_timeout_seconds'] == 300
        folder = Path(kwargs['output_dir']) / 'rmc'
        folder.mkdir()
        (folder / 'model_result.xml').write_text('<partial')
        (folder / 'model_result.retry.xml').write_text('<result>satisfied</result>')
        return {'verification_status': 'satisfied', 'rmc_details': {
            'baseline_verification_status': 'execution_failed',
            'checker_retry': {'verification_status': 'satisfied', 'checker_seconds': 32,
                              'result_artifact': {'path': str(folder / 'model_result.retry.xml')}},
        }}

    files = execute(cases, coverage, prop, tmp_path / 'rmc.jar', 'fixture', tmp_path, gate)
    summary = json.loads(files['scenario_verification/summary.json'].read_text())
    case = summary['scenarios'][0]
    assert summary['coverage']['metric'] == 'initial_state_coverage'
    assert summary['coverage']['covered'] == coverage['covered']
    assert summary['runtime_guard_reachability'] == 'not_measured'
    assert summary['optional_checks']['vacuity'] == 'disabled'
    assert case['baseline_checker_status'] == 'execution_failed'
    assert case['effective_checker_status'] == 'satisfied' and case['matches_expectation']
    assert 'scenario_verification/pass/model_result.xml' in files
    assert 'scenario_verification/pass/model_result.retry.xml' in files


def unknown_length_report():
    data = report()
    data['unit_assessments'][0].update(
        compatibility='unknown', model_unit_normalized=None, regulatory_unit='meters',
        comparison={'literal': '20', 'operator': '>='},
    )
    return data


def test_user_unit_assumption_enables_boundaries_without_overwriting_assessment():
    data = unknown_length_report()
    original = data['unit_assessments'][0].copy()
    cases, coverage = prepare(plan(scenario('below', 19), scenario('equal'), scenario('above', 21)),
                              CLAUSE, MODEL, PROPERTY, data,
                              unit_assumptions={'Vessel.length': 'metres'})
    assert len(cases) == 3
    assert b'Vessel s(): (19,' in cases[0][1]
    assert {'ap_length@20:below', 'ap_length@20:equal', 'ap_length@20:above'} <= set(coverage['covered'])
    assert data['unit_assessments'] == [original]
    assert coverage['unit_assumptions']['Vessel.length'] == {
        'source': 'user_provided', 'assumed_unit': 'metres', 'effective_unit': 'm',
        'original_unit_assessments': [original],
    }


@pytest.mark.parametrize('assumptions, error', [
    ({'Vessel.length': 'cm'}, 'matching regulatory unit without conversion'),
    ({'Vessel.length': 'seconds'}, 'matching regulatory unit without conversion'),
    ({'Vessel.length': 'foot'}, 'Unsupported assumed unit'),
    ({'Vessel.red': 'm'}, 'existing numeric Property field'),
    ({'Other.length': 'm'}, 'existing numeric Property field'),
])
def test_user_assumptions_reject_conversions_and_invalid_targets(assumptions, error):
    with pytest.raises(ValueError, match=error):
        prepare(plan(scenario('below', 19)), CLAUSE, MODEL, PROPERTY, unknown_length_report(),
                unit_assumptions=assumptions)


def test_user_assumption_rejects_conflicting_model_evidence():
    data = unknown_length_report()
    data['unit_assessments'][0]['model_unit'] = 'cm'
    with pytest.raises(ValueError, match='conflicts with existing evidence'):
        prepare(plan(scenario('below', 19)), CLAUSE, MODEL, PROPERTY, data,
                unit_assumptions={'Vessel.length': 'metres'})


def test_user_assumption_rejects_assignment_in_other_units():
    case = scenario('below', 19)
    case['assignments']['s.length']['unit'] = 'cm'
    with pytest.raises(ValueError, match='established matching unit'):
        prepare(plan(case), CLAUSE, MODEL, PROPERTY, unknown_length_report(),
                unit_assumptions={'Vessel.length': 'metres'})


def test_user_assumption_config_rejects_duplicate_fields(tmp_path):
    from verification.static_scenarios import read_unit_assumptions

    config = tmp_path / 'units.json'
    config.write_text('{"Vessel.length": "metres", "Vessel.length": "cm"}')
    with pytest.raises(ValueError, match='Duplicate unit assumption'):
        read_unit_assumptions(config)


@pytest.mark.parametrize('value', [1, 49, 50, 51])
def test_positive_constructor_assignments_preserve_assertion(value):
    assertion = b'assertion(size >= 1, "positive length");'
    source = MODEL.replace(b'length = size;', assertion + b' length = size;')
    cases, _ = prepare(plan(scenario('positive', value)), CLAUSE, source, PROPERTY, report(source))
    assert assertion in cases[0][1]
    assert f'Vessel s(): ({value},'.encode() in cases[0][1]


@pytest.mark.parametrize('value', [0, -1])
def test_non_positive_constructor_assignments_are_rejected(value):
    source = MODEL.replace(b'length = size;', b'assertion(size > 0, "positive length"); length = size;')
    with pytest.raises(ValueError, match='violates constructor positivity assertion'):
        prepare(plan(scenario('invalid', value)), CLAUSE, source, PROPERTY, report(source))


@pytest.mark.parametrize('extra', [
    b'self.report(size);',
    b'assertion(size >= 1, diagnostic());',
    b'assertion(size < 100, "upper limit");',
    b'size++;',
    b'other . assertion(size >= 1, "not built-in");',
])
def test_other_constructor_uses_remain_unsupported(extra):
    source = MODEL.replace(b'length = size;', b'assertion(size >= 1, "positive length"); '
                           + extra + b' length = size;')
    with pytest.raises(ValueError, match='lacks an isolated literal constructor input'):
        prepare(plan(scenario('below', 19)), CLAUSE, source, PROPERTY, report(source))


def test_rule26bii_planning_request_uses_same_unit_assumption_as_validation(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from scripts.coordinator import pipeline

    excerpt = json.loads((Path(__file__).parent / 'fixtures/rule26bii-planning-excerpt.json').read_text())
    source = f"""
reactiveclass Ship(3) {{
  statevars {{
    int ship_length;
    boolean input_engaged_in_trawling; {EXTERNAL_STATE_MARKER}
    boolean input_masthead_light_exhibited; {EXTERNAL_STATE_MARKER}
    boolean input_masthead_abaft_green; {EXTERNAL_STATE_MARKER}
    boolean input_masthead_higher_than_green; {EXTERNAL_STATE_MARKER}
  }}
  Ship(int size) {{ ship_length = size; }}
}}
main {{ Ship s1(): (12); Ship s2(): (10); }}
""".encode()
    report_data = {
        'model_sha256': sha256(source).hexdigest(),
        'unit_assessments': excerpt['unit_assessments'],
        'verification_inputs': excerpt['verification_inputs'],
    }
    paths = [tmp_path / name for name in ('clause.txt', 'model.rebeca', 'model.property',
                                          'report.json', 'binding.json')]
    for path, data in zip(paths, (excerpt['clause'].encode(), source, excerpt['property'].encode(),
                                  json.dumps(report_data).encode(), b'{}')):
        path.write_bytes(data)
    config = tmp_path / 'units.json'
    config.write_text('{"Ship.ship_length": "metres"}')
    response = tmp_path / 'scenario-plan.json'
    response.write_text(json.dumps(plan()))

    coordinator = object.__new__(pipeline.Coordinator)
    coordinator.work = tmp_path
    coordinator.exp = SimpleNamespace(rule='Rule26bii')
    coordinator.state_path = tmp_path / 'state.json'
    coordinator.state = {'usage': {'run_id': 'test'}}
    coordinator.verification_unit_assumptions = config
    monkeypatch.setattr(coordinator, 'stage_inputs', lambda stage: (*paths, config))
    monkeypatch.setattr(coordinator, 'synthesis_observation_report', lambda: None)
    monkeypatch.setattr(pipeline.usage, 'measure_handoff', lambda *args: None)

    handoff = coordinator.request(pipeline.VERIFICATION_PLANNING)
    packet = json.loads(Path(handoff['request']).read_text())['input']
    _, coverage = coordinator.prepare_scenarios(response)
    assert packet['unit_assumptions'] == coverage['unit_assumptions'] == {
        'Ship.ship_length': {
            'source': 'user_provided',
            'assumed_unit': 'metres',
            'effective_unit': 'm',
            'original_unit_assessments': excerpt['unit_assessments'],
        },
    }
    assert packet['synthesis_evidence']['unit_assessments'] == excerpt['unit_assessments']
    assert packet['property'] == excerpt['property']

    coordinator.verification_unit_assumptions = None
    handoff = coordinator.request(pipeline.VERIFICATION_PLANNING)
    baseline = json.loads(Path(handoff['request']).read_text())['input']
    assert baseline == {key: value for key, value in packet.items() if key != 'unit_assumptions'}
    _, baseline_coverage = coordinator.prepare_scenarios(response)
    assert 'unit_assumptions' not in baseline_coverage

    coordinator.verification_unit_assumptions = config
    config.write_text('{"Ship.ship_length": "cm"}')
    for operation in (lambda: coordinator.request(pipeline.VERIFICATION_PLANNING),
                      lambda: coordinator.prepare_scenarios(response)):
        with pytest.raises(ValueError, match='matching regulatory unit without conversion'):
            operation()
