"""External refinement and provisional Properties without invoking specialists or RMC."""

import subprocess

import pytest
from jsonschema import ValidationError

from scripts.coordinator import pipeline
from scripts.synthesis import observation_refinement as observations
from scripts.synthesis.synthesis import prepare, validate_response
from scripts.utilities.experiment_store import REFINED_MODEL
from tests.fixtures import mock_reuse_reviews
from tests.integration.test_coordinator import invoke, run_setup
from tests.integration.test_observation_refinement import reply, unresolved_baseline
from tests.integration.test_shared_colreg_definitions import RULE, underway
from tests.synthesis.test_synthesis import SOURCE, expanded_assertions, fixture, response
from verification.run_rmc import run_rmc_detailed


def independent(request, target, variable, datatype='boolean'):
    return {'target': target, 'variable': variable, 'type': datatype,
            'source_pointer': request['targets'][target]['source_pointer'],
            'justification': 'This fixture represents the named source fact as an externally controlled input.'}


def test_rule23_rebinds_external_definition_components_and_defers_checker(capsys, run_setup, underway):
    common, exp, gate_calls, *_ = run_setup
    exp = type(exp)('Test', exp.folder.parent)
    colreg, baseline, _, display = unresolved_baseline(underway)
    baseline['definition_bindings'] = []
    common = [*(arg for arg in common if arg != '--no-model-refinement'), '--colreg', str(RULE)]

    code, first = invoke(capsys, *common, rule_id='Test')
    assert code == 0 and first['stage'] == 'colreg_extraction'
    code, binding = reply(capsys, common, first, colreg)
    assert code == 0 and binding['stage'] == 'binding'
    original = pipeline.read(binding['request'])['input']['rebeca_extraction']
    ship_index = next(i for i, row in enumerate(original['reactive_classes']) if row['name'] == 'Ship')
    baseline['bindings'][0]['evidence'][1]['pointer'] = f'/reactive_classes/{ship_index}'
    baseline = mock_reuse_reviews(baseline, colreg, pipeline.read(binding['request'])['input']['rebeca_extraction'])
    code, refine = reply(capsys, common, binding, baseline)
    assert code == 0 and refine['stage'] == 'model_refinement'
    request = pipeline.read(refine['request'])['input']
    components = {'at_anchor': 'input_anchor', 'made_fast_to_shore': 'input_moored', 'aground': 'input_aground'}
    inputs = [independent(request, f'stmt01.{key}', name) for key, name in components.items()]
    inputs.append(independent(request, 'stmt02', 'input_forward_exhibition'))
    code, rebind = reply(capsys, common, refine, {'independent': inputs, 'proposals': [], 'unresolved': []})
    assert code == 0 and rebind['stage'] == 'rebinding'
    packet = pipeline.read(rebind['request'])['input']
    assert all(row['kind'] == 'independent' for row in packet['validated_observations'])
    fields = packet['rebeca_extraction']['reactive_classes'][ship_index]['state_variables']

    def cite(name):
        index = next(i for i, field in enumerate(fields) if field['name'] == name)
        assert 'constructor_initialization' not in fields[index]
        assert 'declaration_initializer' not in fields[index]
        return f'/reactive_classes/{ship_index}/state_variables/{index}'

    display['match_type'] = 'semantic'
    display['target']['variable'] = 'input_forward_exhibition'
    display['evidence'][1]['pointer'] = cite('input_forward_exhibition')
    rebound = {**baseline, 'status': 'ok', 'bindings': [*baseline['bindings'], display], 'unresolved_concepts': [],
               'definition_bindings': [
                   {'statement_id': 'stmt01', 'component_id': key, 'variable': name, 'value_when_true': True,
                    'reason': 'The independent field represents the positive component.', 'evidence': cite(name)}
                   for key, name in components.items()]}
    rebound.pop('reuse_reviews', None)
    code, synthesis = reply(capsys, common, rebind, rebound)
    assert code == 0 and synthesis['stage'] == 'synthesis'
    request = pipeline.read(synthesis['request'])['input']
    prop = request['canonical_supported_property']
    assert 'Provisional Property' in prop
    for name in components.values():
        assert f's1.{name} == false' in prop
    assert 's1.input_forward_exhibition == true' in prop
    code, terminal = reply(capsys, common, synthesis, response(request))
    assert code == 0 and terminal['status'] == 'partial'
    report = pipeline.read(terminal['report'])
    assert report['stages']['verification'] == {'status': 'skipped', 'reason': 'External state requires Verification inputs'}
    assert len(report['verification_inputs']) == 4
    assert not gate_calls
    assert (exp.folder / 'synthesis/model.rebeca').read_bytes() == (exp.folder / REFINED_MODEL).read_bytes()
    code, reused = invoke(capsys, *common, '--reuse', rule_id='Test')
    assert code == 0 and pipeline.read(reused['report'])['stages']['synthesis']['status'] == 'reused'
    assert not gate_calls


def indicator_fixture():
    colreg, baseline = fixture()
    entity, *_ = baseline['bindings']
    entity['match_type'] = 'semantic'
    baseline['bindings'] = [entity]
    baseline['status'] = 'partial'
    baseline['unresolved_concepts'] = []
    studies = colreg['extraction']['statements']
    template = studies[1]
    studies.clear()
    for index, concept in enumerate(('left_visible', 'right_visible', 'both_visible', 'pressure'), 1):
        sid = f'stmt{index:02}'
        record = {**template, 'id': sid, 'concept': concept, 'applies_when': [], 'operator': None, 'value': None,
                  'source_text': concept, 'predicate': concept}
        if concept == 'pressure':
            record.update(operator='>=', value=2.5)
        studies.append(record)
        baseline['unresolved_concepts'].append({'kind': 'concept', 'entity': 'vessel', 'concept': concept,
                                                'statement_ids': [sid], 'reason': 'Not in fixture inventory'})
    entity['statement_ids'] = [s['id'] for s in studies]
    return colreg, mock_reuse_reviews(baseline, colreg, observations.refined_inventory(SOURCE))


def test_derived_external_relationship_is_inlined_with_numeric_input():
    colreg, baseline = indicator_fixture()
    inventory = observations.refined_inventory(SOURCE)
    request = observations.prepare(colreg, baseline, inventory, SOURCE)
    inputs = [independent(request, 'stmt01', 'input_left'), independent(request, 'stmt02', 'input_right'),
              independent(request, 'stmt04', 'input_pressure', 'double')]
    derived = {'target': 'stmt03', 'variable': 'obs_both', 'combine': 'all',
               'source_pointer': request['targets']['stmt03']['source_pointer'],
               'operands': [{'field': field, 'value': True, 'external_target': target,
                             'reason': 'One of the two required indications.'}
                            for field, target in (('input_left', 'stmt01'), ('input_right', 'stmt02'))],
               'initialization': 'verification', 'updates': 'verification',
               'justification': 'Both required indications are present exactly when both operands are true.',
               'assumptions': []}
    refined, report = observations.apply_response(
        request, {'independent': inputs, 'proposals': [derived], 'unresolved': []}, SOURCE, inventory)
    assert len(report['verification_inputs']) == 3
    assert b'double input_pressure;' in refined and b'boolean obs_both;' in refined
    assert all(f'{name} ='.encode() not in refined for name in ('input_left', 'input_right', 'input_pressure', 'obs_both'))
    rebound = {**baseline, 'status': 'ok', 'unresolved_concepts': [], 'bindings': list(baseline['bindings'])}
    fields = observations.refined_inventory(refined)['reactive_classes'][0]['state_variables']
    for index, (unresolved, name) in enumerate(zip(baseline['unresolved_concepts'],
                                                  ('input_left', 'input_right', 'obs_both', 'input_pressure'))):
        fi = next(i for i, field in enumerate(fields) if field['name'] == name)
        mapped = {**unresolved, 'target': {'class': 'Ship', 'instances': ['s1', 's2'], 'variable': name},
                  'match_type': 'semantic', 'limitations': [],
                  'evidence': [{'input': 'colreg', 'pointer': f'/extraction/statements/{index}'},
                               {'input': 'rebeca', 'pointer': f'/reactive_classes/0/state_variables/{fi}'}]}
        if name != 'input_pressure':
            mapped['boolean_predicates'] = [{'statement_id': unresolved['statement_ids'][0], 'value': True}]
        rebound['bindings'].append(mapped)

    with pytest.raises(ValueError, match='requires its refinement report'):
        prepare(colreg, rebound, refined)
    prepared, model = prepare(colreg, rebound, refined, observation_report=report)
    result = response(prepared)
    assert validate_response(result, prepared, model) == {'stmt01', 'stmt02', 'stmt03', 'stmt04'}
    prop = result['property_content']
    assert '.obs_both' not in prop
    assert 'stmt03_vessel_s1: ((s1.input_left == true) && (s1.input_right == true));' in expanded_assertions(prop)
    assert 's1.input_pressure >= 2.5' in prop
    derived['operands'][0]['external_target'] = 'stmt04'
    _, rejected = observations.apply_response(
        request, {'independent': inputs, 'proposals': [derived], 'unresolved': []}, SOURCE, inventory)
    assert 'accepted Boolean input' in rejected['unresolved']['stmt03']


def test_external_values_are_rejected_and_verification_preflight_spawns_nothing(tmp_path, monkeypatch):
    colreg, baseline = indicator_fixture()
    inventory = observations.refined_inventory(SOURCE)
    request = observations.prepare(colreg, baseline, inventory, SOURCE)
    input_row = independent(request, 'stmt01', 'input_left')
    remaining = [{'target': key, 'reason': 'Fixture excludes this input'} for key in request['targets'] if key != 'stmt01']
    with pytest.raises(ValidationError):
        observations.apply_response(
            request, {'independent': [{**input_row, 'initial_value': True}], 'proposals': [], 'unresolved': remaining},
            SOURCE, inventory)
    refined, _ = observations.apply_response(
        request, {'independent': [input_row], 'proposals': [], 'unresolved': remaining}, SOURCE, inventory)
    jar, prop, model, out = (tmp_path / name for name in ('stub.jar', 'stub.property', 'draft.rebeca', 'rmc'))
    jar.touch()
    prop.touch()
    model.write_bytes(refined)
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: pytest.fail('Checker was invoked'))
    details = run_rmc_detailed(str(jar), str(model), str(prop), str(out))
    assert details['rmc_outcome'] == 'verification_inputs_required'
    assert not details['cpp_generated'] and not details['model_out']['executed'] and not out.exists()
