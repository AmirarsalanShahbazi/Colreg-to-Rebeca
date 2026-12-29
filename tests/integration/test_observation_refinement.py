"""Regression coverage for refinement and rebinding using fixture responses."""
import json
from pathlib import Path

import pytest

from scripts.coordinator import pipeline
from scripts.synthesis import observation_refinement as observations
from scripts.utilities.experiment_store import REFINED_BINDING, REFINED_MODEL, REFINEMENT_REPORT
from tests.fixtures import mock_reuse_reviews
from tests.integration.test_coordinator import invoke, resume, run_setup
from tests.integration.test_shared_colreg_definitions import RULE, underway
from tests.synthesis.test_synthesis import expanded_assertions, response as synthesis_response


def unresolved_baseline(underway):
    colreg, binding, source = underway
    # Synthetic instrumentation fields supply grounded observations of both
    # the lamp's active state and the position of its fitting.
    source = source.replace(b'boolean display_on;', b'''
boolean display_on; // True when the masthead light is actively exhibited.
boolean mounted_forward; // True when that masthead light is mounted forward.
''').replace(b'range = 2;', b'''
range = 2;
free_of_anchor = true;
made_fast = false;
aground = false;
display_on = false;
mounted_forward = true;
''').replace(b'self.tick() after(1);', b'display_on = !display_on; self.tick() after(1);')
    source = source.replace(b'boolean free_of_anchor; boolean made_fast;',
                            b'boolean free_of_anchor; // True when the vessel is free of anchor.\nboolean made_fast;')
    display = binding['bindings'].pop()
    binding['unresolved_concepts'] = [
        {**{k: display[k] for k in ('kind', 'entity', 'concept', 'statement_ids')},
         'reason': 'The duty needs a relationship between two existing observations.'},
    ]
    binding['status'] = 'partial'
    return colreg, binding, source, display


def proposal(request):
    target = request['targets']['stmt02']
    operands = []
    for field in ('display_on', 'mounted_forward'):
        pointer, evidence = next((p, row) for p, row in request['evidence'].items() if row['field'] == field)
        operands.append({'field': field, 'value': True, 'evidence': pointer,
                         'support_quote': next(quote for quote in evidence['support'] if '//' in quote),
                         'reason': 'The model comment identifies this observed component of the duty.'})
    return {'target': 'stmt02', 'variable': 'obs_forward_masthead_exhibited',
            'source_pointer': target['source_pointer'], 'combine': 'all', 'operands': operands,
            'initialization': 'constructor_exit', 'updates': 'message_exit',
            'justification': 'Active exhibition and forward placement must both be true.', 'assumptions': []}


def reply(capsys, args, checkpoint, payload):
    path = Path(checkpoint['response_path'])
    path.write_text(json.dumps(payload))
    return resume(capsys, args, checkpoint, path, rule_id='Test')


def test_rule23_refines_rebinds_and_generates_property(capsys, run_setup, tmp_path, underway):
    common, exp, gate_calls, *_ = run_setup
    exp = type(exp)('Test', exp.folder.parent)
    colreg, baseline, source, display = unresolved_baseline(underway)
    model = tmp_path / 'synthetic.rebeca'
    model.write_bytes(source)
    args = [*(arg for arg in common if arg != '--no-model-refinement'), '--colreg', str(RULE), '--model', str(model)]
    baseline['definition_bindings'].pop(0)
    code, extraction = invoke(capsys, *args, rule_id='Test')
    assert code == 0 and extraction['stage'] == 'colreg_extraction'
    code, binding = reply(capsys, args, extraction, colreg)
    assert code == 0 and binding['stage'] == 'binding'
    baseline = mock_reuse_reviews(baseline, colreg, pipeline.read(binding['request'])['input']['rebeca_extraction'])
    code, refine = reply(capsys, args, binding, baseline)
    assert code == 0 and refine['stage'] == 'model_refinement'
    refinement_packet = pipeline.read(refine['request'])
    assert refine['agent'] == refinement_packet['agent'] == 'synthesis_agent'
    assert Path(refinement_packet['schema']).name == 'model-refinement.schema.json'
    request = refinement_packet['input']
    assert set(request['targets']) == {'stmt01.at_anchor', 'stmt02'}
    assert request['colreg']['extraction']['definitions'][0]['id'] == 'rule_3_i'

    pointer, evidence = next((p, row) for p, row in request['evidence'].items() if row['field'] == 'free_of_anchor')
    anchor_target = 'stmt01.at_anchor'
    anchor = {**proposal(request), 'target': anchor_target, 'variable': 'obs_anchored',
              'source_pointer': request['targets'][anchor_target]['source_pointer'], 'updates': 'constructor_only',
              'justification': 'The model records the inverse of the anchored component.',
              'operands': [{'field': 'free_of_anchor', 'value': False, 'evidence': pointer,
                            'support_quote': evidence['support'][0], 'reason': 'Negate the free-of-anchor observation.'}]}
    code, rebind = reply(capsys, args, refine, {'proposals': [anchor, proposal(request)], 'unresolved': []})
    assert code == 0 and rebind['stage'] == 'rebinding'
    assert rebind['agent'] == 'semantic_binding_agent'
    packet = pipeline.read(rebind['request'])['input']
    assert len(packet['validated_observations']) == 2
    refined = (exp.folder / REFINED_MODEL).read_bytes()
    name = 'obs_forward_masthead_exhibited'
    assert refined.count(f'{name} = (display_on == true) && (mounted_forward == true);'.encode()) == 2
    assert b'display_on = !display_on;' in refined
    assert refined.count(b'obs_anchored = (free_of_anchor == false);') == 1
    assert model.read_bytes() == source

    fields = packet['rebeca_extraction']['reactive_classes'][0]['state_variables']
    field_index = next(i for i, field in enumerate(fields) if field['name'] == name)
    display.update(match_type='semantic', reason='Validated observer captures the full duty.')
    display['target']['variable'] = name
    display['evidence'][1]['pointer'] = f'/reactive_classes/0/state_variables/{field_index}'
    anchor_index = next(i for i, field in enumerate(fields) if field['name'] == 'obs_anchored')
    component = {'statement_id': 'stmt01', 'component_id': 'at_anchor', 'variable': 'obs_anchored',
                 'value_when_true': True, 'reason': 'Validated observation represents the positive component.',
                 'evidence': f'/reactive_classes/0/state_variables/{anchor_index}'}
    rebound = {**baseline, 'status': 'ok', 'bindings': [*baseline['bindings'], display], 'unresolved_concepts': [],
               'definition_bindings': [*baseline['definition_bindings'], component]}
    rebound.pop('reuse_reviews', None)
    code, synthesis = reply(capsys, args, rebind, rebound)
    assert code == 0 and synthesis['stage'] == 'synthesis'
    synthesis_packet = pipeline.read(synthesis['request'])
    assert synthesis['agent'] == synthesis_packet['agent'] == refinement_packet['agent']
    assert synthesis_packet['instructions'] == refinement_packet['instructions']
    assert Path(synthesis_packet['instructions']).name == 'synthesis_agent.md'
    assert Path(synthesis_packet['schema']).name == 'synthesis.schema.json'
    request = synthesis_packet['input']
    assert request['binding'] == rebound
    assert any(Path(path).as_posix().endswith(REFINED_BINDING) for path in request['input_provenance'])
    result = synthesis_response(request)
    assert len(expanded_assertions(result['property_content'])) == 2
    assert f's1.{name} == true' in result['property_content']
    assert 's1.aground == false' in result['property_content']
    assert 's1.obs_anchored == false' in result['property_content']
    code, complete = reply(capsys, args, synthesis, result)
    assert code == 0 and complete['status'] == 'completed'
    components = pipeline.read(complete['token_usage'])['components']
    assert components['model_refinement']['agent'] == components['synthesis']['agent'] == 'synthesis_agent'
    assert len(gate_calls) == 1  # Test fixture intercepts the verification gate.
    assert (exp.folder / 'synthesis/model.rebeca').read_bytes() == refined
    assert model.read_bytes() == source
    stages = exp.inspect()['stages']
    assert all(stages[s]['status'] == 'current' for s in ('model_refinement', 'rebinding', 'synthesis'))
    # Reuse exercises deterministic reconstruction and revalidates the refined handoff.
    code, complete = invoke(capsys, *args, rule_id='Test')
    assert code == 0 and complete['status'] == 'completed'
    assert pipeline.read(complete['report'])['stages']['rebinding']['status'] == 'reused'


@pytest.mark.parametrize('problem', ['assumptions', 'quote', 'early_return', 'stale_runtime'])
def test_rejects_invalid_observation_plans(underway, problem):
    colreg, binding, source, _ = unresolved_baseline(underway)
    if problem == 'early_return':
        source = source.replace(b'display_on = !display_on;', b'if (display_on) return; display_on = !display_on;')
    inventory = observations.refined_inventory(source)
    request = observations.prepare(colreg, binding, inventory, source)
    plan = proposal(request)
    if problem == 'assumptions':
        plan['assumptions'] = ['Assume the vessel always has a forward fitting.']
    elif problem == 'quote':
        plan['operands'][0]['support_quote'] = 'Invented lamp evidence.'
    elif problem == 'stale_runtime':
        plan['updates'] = 'constructor_only'
    refined, report = observations.apply_response(request, {'proposals': [plan], 'unresolved': []}, source, inventory)
    assert refined == source and not report['accepted']
    expected = {'assumptions': 'Unreviewed assumptions', 'quote': 'exact supporting',
                'early_return': 'early return', 'stale_runtime': 'unused by runtime code'}
    assert expected[problem] in report['unresolved']['stmt02']


def test_rebinding_cannot_invert_or_repurpose_a_definition_observation():
    accepted = {'variable': 'obs_at_anchor',
                'requirement': {'statement_id': 'stmt01', 'component_id': 'at_anchor'}}
    mapped = {'statement_id': 'stmt01', 'component_id': 'at_anchor',
              'variable': 'obs_at_anchor', 'value_when_true': False}
    result = {'bindings': [], 'definition_bindings': [mapped], 'unresolved_concepts': []}
    with pytest.raises(ValueError, match='outside its validated definition component'):
        observations.validate_rebinding(result, {'accepted': [accepted]})
    mapped.update(value_when_true=True, component_id='aground')
    with pytest.raises(ValueError, match='outside its validated definition component'):
        observations.validate_rebinding(result, {'accepted': [accepted]})


def test_rebinding_supports_negative_and_grouped_independent_boolean_inputs():
    grouped = {
        'variable': 'input_bell_provided',
        'kind': 'independent',
        'requirement': {
            'statement_id': 'stmt04',
            'statement_ids': ['stmt04', 'stmt11'],
            'component_id': None,
            'entity': 'vessel',
            'actor': {'class': 'Ship', 'instances': ['s1', 's2']},
            'value_kind': 'boolean',
        },
    }
    valid_group = {
        'bindings': [{
            'kind': 'concept', 'entity': 'vessel', 'statement_ids': ['stmt04', 'stmt11'],
            'target': {'class': 'Ship', 'instances': ['s1', 's2'], 'variable': 'input_bell_provided'},
            'boolean_predicates': [
                {'statement_id': 'stmt04', 'value': True},
                {'statement_id': 'stmt11', 'value': False},
            ],
        }],
        'definition_bindings': [],
        'unresolved_concepts': [],
    }
    observations.validate_rebinding(valid_group, {'accepted': [grouped]})

    single_negative = {
        'variable': 'input_appliances_carried',
        'kind': 'independent',
        'requirement': {
            'statement_id': 'stmt03',
            'component_id': None,
            'entity': 'vessel',
            'actor': {'class': 'Ship', 'instances': ['s1', 's2']},
            'value_kind': 'boolean',
        },
    }
    observations.validate_rebinding({
        'bindings': [{
            'kind': 'concept', 'entity': 'vessel', 'statement_ids': ['stmt03'],
            'target': {'class': 'Ship', 'instances': ['s1', 's2'], 'variable': 'input_appliances_carried'},
            'boolean_predicates': [{'statement_id': 'stmt03', 'value': False}],
        }],
        'definition_bindings': [],
        'unresolved_concepts': [],
    }, {'accepted': [single_negative]})

    derived = {**single_negative, 'variable': 'obs_appliances_carried', 'kind': 'derived'}
    with pytest.raises(ValueError, match='outside its validated meaning'):
        observations.validate_rebinding({
            'bindings': [{
                'kind': 'concept', 'entity': 'vessel', 'statement_ids': ['stmt03'],
                'target': {'class': 'Ship', 'instances': ['s1', 's2'], 'variable': 'obs_appliances_carried'},
                'boolean_predicates': [{'statement_id': 'stmt03', 'value': False}],
            }],
            'definition_bindings': [],
            'unresolved_concepts': [],
        }, {'accepted': [derived]})


def test_prepare_groups_repeated_concept_across_obligation_and_exception(underway):
    colreg, binding, source = underway
    colreg['extraction']['definitions'] = []
    colreg['extraction']['statements'] = [
        {'id': 'stmt01', 'role': 'obligation', 'subjects': ['vessel'], 'concept': 'bell_provision',
         'predicate': 'Bell provided', 'source_text': 'shall be provided with a bell',
         'operator': None, 'value': None, 'unit': None, 'applies_when': []},
        {'id': 'stmt02', 'role': 'exception', 'subjects': ['vessel'], 'concept': 'bell_provision',
         'predicate': 'Bell replaced', 'source_text': 'bell may be replaced',
         'operator': None, 'value': None, 'unit': None, 'applies_when': []},
    ]
    binding['bindings'] = [binding['bindings'][0]]
    binding['definition_bindings'] = []
    binding['unresolved_concepts'] = [
        {'kind': 'concept', 'entity': 'vessel', 'concept': 'bell_provision',
         'statement_ids': ['stmt01', 'stmt02'], 'reason': 'No bell state in model.'}
    ]
    request = observations.prepare(colreg, binding, observations.refined_inventory(source), source)
    assert list(request['targets']) == ['stmt01']
    assert request['targets']['stmt01']['statement_ids'] == ['stmt01', 'stmt02']
    assert not request['unavailable']


@pytest.mark.parametrize('operator', ['==', '!='])
@pytest.mark.parametrize('value', [True, False])
def test_prepare_and_apply_explicit_boolean_values_and_operators(underway, operator, value):
    colreg, binding, source = underway
    colreg['extraction']['definitions'] = []
    colreg['extraction']['statements'] = [
        {'id': 'stmt01', 'role': 'condition', 'subjects': ['vessel'],
         'concept': 'flag_state', 'predicate': f'Flag {operator} {value}',
         'source_text': 'flag condition', 'operator': operator, 'value': value,
         'unit': None, 'applies_when': []},
        {'id': 'stmt02', 'role': 'obligation', 'subjects': ['vessel'],
         'concept': 'action_required', 'predicate': 'Action required',
         'source_text': 'shall act', 'operator': None, 'value': None,
         'unit': None, 'applies_when': ['stmt01']},
    ]
    binding['bindings'] = [binding['bindings'][0]]
    binding['definition_bindings'] = []
    binding['unresolved_concepts'] = [
        {'kind': 'concept', 'entity': 'vessel', 'concept': 'flag_state',
         'statement_ids': ['stmt01'], 'reason': 'No flag field.'},
        {'kind': 'concept', 'entity': 'vessel', 'concept': 'action_required',
         'statement_ids': ['stmt02'], 'reason': 'No action field.'},
    ]
    inventory = observations.refined_inventory(source)
    binding['reuse_reviews'] = [
        {'statement_id': 'stmt01', 'entity': 'vessel', 'summary': 'No match.', 'candidates': []},
        {'statement_id': 'stmt02', 'entity': 'vessel', 'summary': 'No match.', 'candidates': []},
    ]
    request = observations.prepare(colreg, binding, inventory, source)
    assert not request['unavailable']
    target = request['targets']['stmt01']
    assert target['value_kind'] == 'boolean'
    assert target['unit'] is None
    assert target['qualitative_statement_ids'] == []
    assert colreg['extraction']['statements'][0]['value'] is value
    assert colreg['extraction']['statements'][0]['operator'] == operator

    response_payload = {
        'independent': [
            {'target': 'stmt01', 'variable': 'input_flag_state', 'type': 'boolean',
             'source_pointer': '/extraction/statements/0',
             'justification': 'Explicit Boolean external condition.'},
        ],
        'proposals': [],
        'unresolved': [{'target': 'stmt02', 'reason': 'Deferred for test.'}],
    }
    _, report = observations.apply_response(request, response_payload, source, inventory)
    assert len(report['accepted']) == 1
    assert report['accepted'][0]['requirement']['value_kind'] == 'boolean'
    assert report['accepted'][0]['requirement']['qualitative_statement_ids'] == []
    assert colreg['extraction']['statements'][0]['value'] is value

    rebinding = {
        'bindings': [{
            'kind': 'concept', 'entity': 'vessel', 'statement_ids': ['stmt01'],
            'target': {'class': 'Ship', 'instances': ['s1', 's2'], 'variable': 'input_flag_state'},
            'boolean_predicates': [],
        }],
        'definition_bindings': [],
        'unresolved_concepts': [],
    }
    observations.validate_rebinding(rebinding, report)


@pytest.mark.parametrize('bad_value,expect_unavailable', [
    (0, False),      # numeric, NOT boolean
    (1, False),      # numeric, NOT boolean
    ('false', True), # invalid string
    ('true', True),  # invalid string
    (None, True),    # invalid null with operator '=='
])
def test_invalid_values_are_not_accepted_as_explicit_boolean(underway, bad_value, expect_unavailable):
    stmt = {'operator': '==', 'value': bad_value, 'unit': None}
    assert observations.explicit_boolean_statement(stmt) is False
    colreg, binding, source = underway
    colreg['extraction']['definitions'] = []
    colreg['extraction']['statements'] = [
        {'id': 'stmt01', 'role': 'condition', 'subjects': ['vessel'],
         'concept': 'bad_flag', 'predicate': 'Invalid flag',
         'source_text': 'invalid', **stmt, 'applies_when': []},
        {'id': 'stmt02', 'role': 'obligation', 'subjects': ['vessel'],
         'concept': 'action_required', 'predicate': 'Action required',
         'source_text': 'shall act', 'operator': None, 'value': None,
         'unit': None, 'applies_when': ['stmt01']},
    ]
    binding['bindings'] = [binding['bindings'][0]]
    binding['definition_bindings'] = []
    binding['unresolved_concepts'] = [
        {'kind': 'concept', 'entity': 'vessel', 'concept': 'bad_flag',
         'statement_ids': ['stmt01'], 'reason': 'No field.'},
        {'kind': 'concept', 'entity': 'vessel', 'concept': 'action_required',
         'statement_ids': ['stmt02'], 'reason': 'No field.'},
    ]
    request = observations.prepare(colreg, binding, observations.refined_inventory(source), source)
    if expect_unavailable:
        assert 'stmt01' in request['unavailable']
        assert 'stmt01' not in request['targets']
    else:
        assert request['targets']['stmt01']['value_kind'] == 'numeric'


def test_rule33b_mixed_qualitative_and_explicit_false_refines_and_rebinds(underway):
    colreg, binding, source = underway
    colreg['extraction']['definitions'] = []
    colreg['extraction']['statements'] = [
        {'id': 'stmt01', 'role': 'condition', 'subjects': ['vessel'],
         'concept': 'vessel_length', 'predicate': 'length < 12 m',
         'source_text': 'A vessel of less than 12 metres in length',
         'operator': '<', 'value': 12, 'unit': 'metres', 'applies_when': []},
        {'id': 'stmt02', 'role': 'obligation', 'subjects': ['vessel'],
         'concept': 'sound_signalling_appliance_carriage',
         'predicate': 'Carries Rule 33(a) appliances',
         'source_text': 'carry the sound signalling appliances prescribed in paragraph (a)',
         'operator': None, 'value': None, 'unit': None, 'applies_when': []},
        {'id': 'stmt03', 'role': 'exemption', 'subjects': ['vessel'],
         'concept': 'sound_signalling_appliance_carriage',
         'predicate': 'Exempt from Rule 33(a) appliances',
         'source_text': 'A vessel of less than 12 metres in length shall not be obliged',
         'operator': None, 'value': None, 'unit': None, 'applies_when': ['stmt01'],
         'target_duty_id': 'stmt02'},
        {'id': 'stmt04', 'role': 'condition', 'subjects': ['vessel'],
         'concept': 'sound_signalling_appliance_carriage',
         'predicate': 'Does not carry Rule 33(a) appliances',
         'source_text': 'if she does not',
         'operator': '==', 'value': False, 'unit': None, 'applies_when': []},
        {'id': 'stmt05', 'role': 'obligation', 'subjects': ['vessel'],
         'concept': 'alternative_sound_signal_means',
         'predicate': 'Alternative efficient sound signal means',
         'source_text': 'other means of making an efficient sound signal',
         'operator': None, 'value': None, 'unit': None, 'applies_when': ['stmt01', 'stmt04']},
    ]
    binding['bindings'] = [binding['bindings'][0]]
    binding['definition_bindings'] = []
    binding['unresolved_concepts'] = [
        {'kind': 'concept', 'entity': 'vessel', 'concept': 'vessel_length',
         'statement_ids': ['stmt01'], 'reason': 'No length field.'},
        {'kind': 'concept', 'entity': 'vessel',
         'concept': 'sound_signalling_appliance_carriage',
         'statement_ids': ['stmt02', 'stmt04'], 'reason': 'No appliance field.'},
        {'kind': 'concept', 'entity': 'vessel', 'concept': 'alternative_sound_signal_means',
         'statement_ids': ['stmt05'], 'reason': 'No alternative means field.'},
    ]
    from tests.fixtures import mock_reuse_reviews
    inventory = observations.refined_inventory(source)
    binding = mock_reuse_reviews(binding, colreg, inventory)
    request = observations.prepare(colreg, binding, inventory, source)
    assert sorted(request['targets']) == ['stmt01', 'stmt02', 'stmt05']
    assert request['targets']['stmt01']['value_kind'] == 'numeric'
    assert request['targets']['stmt01']['unit'] == 'metres'
    target = request['targets']['stmt02']
    assert target['value_kind'] == 'boolean'
    assert target['unit'] is None
    assert target['statement_ids'] == ['stmt02', 'stmt04']
    assert target['qualitative_statement_ids'] == ['stmt02']
    assert not request['unavailable']

    response_payload = {
        'independent': [
            {'target': 'stmt02', 'variable': 'input_sound_signalling_appliance_carriage',
             'type': 'boolean', 'source_pointer': '/extraction/statements/1',
             'justification': 'Independent Boolean for Rule 33(a) appliance carriage.'},
        ],
        'proposals': [],
        'unresolved': [
            {'target': 'stmt01', 'reason': 'Deferred for test.'},
            {'target': 'stmt05', 'reason': 'Deferred for test.'},
        ],
    }
    _, report = observations.apply_response(request, response_payload, source, inventory)
    accepted = report['accepted'][0]
    assert accepted['requirement']['qualitative_statement_ids'] == ['stmt02']
    assert colreg['extraction']['statements'][3]['value'] is False

    valid_rebinding = {
        'bindings': [{
            'kind': 'concept', 'entity': 'vessel', 'statement_ids': ['stmt02', 'stmt04'],
            'target': {'class': 'Ship', 'instances': ['s1', 's2'],
                       'variable': 'input_sound_signalling_appliance_carriage'},
            'boolean_predicates': [{'statement_id': 'stmt02', 'value': True}],
        }],
        'definition_bindings': [],
        'unresolved_concepts': [],
    }
    observations.validate_rebinding(valid_rebinding, report)

    invalid_rebinding = {
        'bindings': [{
            **valid_rebinding['bindings'][0],
            'boolean_predicates': [
                {'statement_id': 'stmt02', 'value': True},
                {'statement_id': 'stmt04', 'value': False},
            ],
        }],
        'definition_bindings': [],
        'unresolved_concepts': [],
    }
    with pytest.raises(ValueError, match='outside its validated meaning'):
        observations.validate_rebinding(invalid_rebinding, report)


def test_missing_underway_evidence_leaves_original_rule23_unresolved(capsys, tmp_path, underway):
    colreg, baseline, _, _ = unresolved_baseline(underway)
    # Use the actual model with a saved partial Binding rather than call an agent.
    baseline['definition_bindings'] = []
    args = ['--experiments-dir', str(tmp_path / 'experiments'), '--colreg', str(RULE)]
    code, extraction = invoke(capsys, *args, rule_id='Test')
    assert code == 0
    code, binding = reply(capsys, args, extraction, colreg)
    assert code == 0
    classes = pipeline.read(binding['request'])['input']['rebeca_extraction']['reactive_classes']
    ship = next(i for i, row in enumerate(classes) if row['name'] == 'Ship')
    baseline['bindings'][0]['evidence'][1]['pointer'] = f'/reactive_classes/{ship}'
    baseline = mock_reuse_reviews(baseline, colreg, pipeline.read(binding['request'])['input']['rebeca_extraction'])
    code, refine = reply(capsys, args, binding, baseline)
    assert code == 0 and refine['stage'] == 'model_refinement'
    request = pipeline.read(refine['request'])['input']
    assert set(request['targets']) == {
        'stmt01.at_anchor', 'stmt01.made_fast_to_shore', 'stmt01.aground', 'stmt02'}
    unavailable = [{'target': key, 'reason': 'The existing model lacks evidence for this observation.'}
                   for key in request['targets']]
    code, synthesis = reply(capsys, args, refine, {'proposals': [], 'unresolved': unavailable})
    assert code == 0 and synthesis['stage'] == 'synthesis'
    request = pipeline.read(synthesis['request'])['input']
    assert not request['canonical_supported_property']
    code, terminal = reply(capsys, args, synthesis, synthesis_response(request))
    assert code == 0 and terminal['status'] == 'partial'
    folder = Path(terminal['report']).parent
    assert not (folder / REFINED_MODEL).exists()
    assert not (folder / 'synthesis/model.property').exists()
    assert len(pipeline.read(folder / REFINEMENT_REPORT)['unresolved']) == 4
    report = pipeline.read(terminal['report'])
    assert report['stages']['rebinding']['status'] == 'skipped'
    assert report['stages']['verification']['status'] == 'skipped'
