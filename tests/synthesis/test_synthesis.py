"""Synthetic unit fixtures are not recovered Rule 22(a) binding artifacts."""
import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.synthesis.synthesis import ROOT, main, prepare, validate_response
from scripts.synthesis.apply_model_patches import apply_patches, digest
from scripts.extraction.colreg_contract import validate_extraction
from tests.fixtures import RULE22A_HANDOFF, rule22a_synthesis_response

SOURCE = b'''reactiveclass Ship(5) {
statevars { int length; int range; }
Ship(int l) { length = l; range = 2; }
msgsrv tick() { self.tick() after(1); }
}
main { Ship s1():(12); Ship s2():(10); }
'''


def fixture():
    colreg = {'status': 'ok', 'rule_id': 'Test', 'extraction': {
        'entities': [{'id': 'vessel', 'name': 'vessel', 'type': 'participant', 'source_text': 'vessel'}],
        'statements': [], 'references': []}, 'open_assumptions': []}
    for sid, role, concept, value, deps in [('stmt01', 'scope', 'length', 50, []), ('stmt02', 'obligation', 'range', 6, ['stmt01'])]:
        colreg['extraction']['statements'].append({'id': sid, 'role': role, 'source_text': 'test source', 'subjects': ['vessel'], 'concept': concept, 'predicate': 'test comparison', 'operator': '>=', 'value': value, 'unit': None, 'applies_when': deps})
    bindings = []
    for concept, ids in [(None, ['stmt01', 'stmt02']), ('length', ['stmt01']), ('range', ['stmt02'])]:
        bindings.append({'kind': 'entity' if concept is None else 'concept', 'entity': 'vessel', 'concept': concept, 'statement_ids': ids,
                         'target': {'class': 'Ship', 'instances': ['s1', 's2'], 'variable': concept}, 'match_type': 'exact', 'reason': 'Synthetic established dimensionless test mapping',
                         'evidence': [{'input': 'colreg', 'pointer': '/extraction/entities/0'}, {'input': 'rebeca', 'pointer': '/reactive_classes/0'}], 'limitations': []})
    return colreg, {'status': 'ok', 'rule_id': 'Test', 'bindings': bindings, 'unresolved_concepts': []}


def response(request):
    return {'property_content': request['canonical_supported_property'], 'patches': [],
            'requirements': [{'statement_id': s['id'], 'disposition': 'unresolved' if s['id'] in request['blocked'] else ('context' if s['role'] == 'scope' else 'generated'), 'reason': 'Synthetic test disposition'} for s in request['colreg']['extraction']['statements']],
            'unresolved': ['Synthetic unresolved summary'] if request['blocked'] or request['semantic_uncertainties'] else []}


def expanded_assertions(property_text):
    """Inline the new definitions to compare against the previous invariants."""
    definitions = dict(re.findall(r'^    (\w+) = (\(.+\));$', property_text, re.M))
    return [re.sub(r'\bap_\w+\b', lambda m: definitions[m[0]], line.strip())
            for line in property_text.splitlines() if re.match(r'^    \w+: ', line)]


def test_supported_scoped_property_and_actors():
    request, model = prepare(*fixture(), SOURCE)
    result = response(request)
    validate_response(result, request, model)
    assert expanded_assertions(result['property_content']) == [
        'stmt02_vessel_s1: !((s1.length >= 50)) || (s1.range >= 6);',
        'stmt02_vessel_s2: !((s2.length >= 50)) || (s2.range >= 6);',
    ]
    assert 'self.tick' not in json.dumps(request)


@pytest.mark.parametrize('relational_sid', ['stmt01', 'stmt02'])
def test_multiple_participant_roles_are_not_projected_onto_actor_local_fields(relational_sid):
    colreg, binding = fixture()
    colreg['extraction']['entities'].append({
        'id': 'counterpart', 'name': 'other vessel', 'type': 'participant', 'source_text': 'other vessel',
    })
    scope, obligation = colreg['extraction']['statements']
    relation = scope if relational_sid == 'stmt01' else obligation
    relation['subjects'] = ['vessel', 'counterpart']
    relation['predicate'] = 'Compare a measurement for an ordered pair of vessels.'
    relation_binding = next(b for b in binding['bindings'] if b['concept'] == relation['concept'])
    for original in (binding['bindings'][0], relation_binding):
        record = copy.deepcopy(original)
        record.update(entity='counterpart', statement_ids=[relational_sid])
        binding['bindings'].append(record)

    colreg['extraction']['statements'].append({
        **obligation, 'id': 'stmt03', 'subjects': ['vessel'], 'applies_when': [],
    })
    binding['bindings'][0]['statement_ids'].append('stmt03')
    binding['bindings'][2]['statement_ids'].append('stmt03')
    request, model = prepare(colreg, binding, SOURCE)
    assert 'Multiple participant roles require an explicit relational predicate' in request['blocked'][relational_sid]
    if relational_sid == 'stmt01':
        assert request['blocked']['stmt02'] == ['Unresolved prerequisite stmt01']
    assert request['eligible_statements'] == ['stmt03']
    result = response(request)
    assert validate_response(result, request, model) == {'stmt03'}
    assert 'counterpart' not in result['property_content']


@pytest.fixture
def boolean_display():
    colreg, binding = fixture()
    length, display = colreg['extraction']['statements']
    display.update(concept='display_on', operator=None, value=None,
                   predicate='The display shall be on.', applies_when=['stmt01', 'stmt03'])
    colreg['extraction']['statements'].append({
        **length, 'id': 'stmt03', 'concept': 'display_required', 'operator': None,
        'value': None, 'predicate': 'Display is required.',
    })
    binding['bindings'][0]['statement_ids'].append('stmt03')
    record = binding['bindings'][2]
    for sid, concept, statement_index, field_index in (
        ('stmt02', 'display_on', 1, 1), ('stmt03', 'display_required', 2, 2)
    ):
        if sid == 'stmt03':
            record = copy.deepcopy(record)
            binding['bindings'].append(record)
        record.update(concept=concept, statement_ids=[sid],
                      boolean_predicates=[{'statement_id': sid, 'value': True}],
                      evidence=[{'input': 'colreg', 'pointer': f'/extraction/statements/{statement_index}'},
                                {'input': 'rebeca', 'pointer': f'/reactive_classes/0/state_variables/{field_index}'}])
        record['target']['variable'] = concept
    source = SOURCE.replace(b'int range;', b'boolean display_on; boolean display_required;').replace(
        b'range = 2;', b'display_on = false; display_required = true;')
    return colreg, binding, source


def test_boolean_grounding_preserves_both_applicability_guards(boolean_display):
    colreg, binding, source = boolean_display
    request, model = prepare(colreg, binding, source)
    assert colreg['extraction']['statements'][1]['operator'] is None
    assert request['boolean_predicates'] == {'stmt02': True, 'stmt03': True}
    assert request['eligible_statements'] == ['stmt02']
    result = response(request)
    assert validate_response(result, request, model) == {'stmt02'}
    for actor in ('s1', 's2'):
        assert (f'stmt02_vessel_{actor}: !(({actor}.length >= 50) && ({actor}.display_required == true))'
                f' || ({actor}.display_on == true);') in expanded_assertions(result['property_content'])
    assert {a['statement_id'] for a in request['unit_assessments']} == {'stmt01'}


def test_qualitative_statement_without_grounding_stays_unresolved(boolean_display):
    colreg, binding, source = boolean_display
    binding['bindings'][2].pop('boolean_predicates')
    request, _ = prepare(colreg, binding, source)
    assert 'No supported scalar comparison' in request['blocked']['stmt02']
    assert request['canonical_supported_property'] == ''


@pytest.mark.parametrize('explicit', [False, True])
def test_unresolved_exception_blocks_boolean_obligation(boolean_display, explicit):
    colreg, binding, source = boolean_display
    obligation = colreg['extraction']['statements'][1]
    colreg['extraction']['statements'].append({**obligation, 'id': 'stmt04', 'role': 'exception'})
    binding['bindings'][0]['statement_ids'].append('stmt04')
    binding['bindings'][2]['statement_ids'].append('stmt04')
    if explicit:
        obligation.update(operator='==', value=True)
        binding['bindings'][2].pop('boolean_predicates')
    request, _ = prepare(colreg, binding, source)
    assert request['blocked']['stmt02'] == ['Unresolved exception applicability: stmt04']
    assert request['canonical_supported_property'] == ''


@pytest.fixture
def specialized_scope():
    colreg, binding = fixture()
    colreg['extraction']['entities'].append({
        'id': 'pilot_vessel', 'name': 'pilot vessel', 'type': 'participant',
        'source_text': 'pilot vessel',
    })
    scope, obligation = colreg['extraction']['statements']
    obligation['subjects'] = ['pilot_vessel']
    scope['applies_when'] = ['stmt03']
    colreg['extraction']['statements'].append({
        **scope, 'id': 'stmt03', 'operator': '<=', 'value': 70, 'applies_when': [],
    })
    vessel, length, range_binding = binding['bindings']
    vessel['statement_ids'] = length['statement_ids'] = ['stmt01', 'stmt03']
    special = copy.deepcopy(vessel)
    special.update(entity='pilot_vessel', statement_ids=['stmt02'])
    special['evidence'] = [
        {'input': 'colreg', 'pointer': '/extraction/entities/1'},
        {'input': 'rebeca', 'pointer': '/reactive_classes/0'},
        {'input': 'rebeca', 'pointer': '/reactive_classes/0/state_variables/2'},
    ]
    binding['bindings'].append(special)
    range_binding['entity'] = 'pilot_vessel'
    source = SOURCE.replace(b'int range;', b'int range; boolean vessel_type_pilot;').replace(
        b'range = 2;', b'range = 2; vessel_type_pilot = true;')
    return colreg, binding, source


def test_specialized_participant_inherits_all_general_scope_guards(specialized_scope):
    request, model = prepare(*specialized_scope)
    result = response(request)
    assert request['blocked'] == {}
    assert validate_response(result, request, model) == {'stmt02'}
    assertions = expanded_assertions(result['property_content'])
    assert assertions == [
        f'stmt02_pilot_vessel_{actor}: !(({actor}.length <= 70) && ({actor}.length >= 50)) || ({actor}.range >= 6);'
        for actor in ('s1', 's2')
    ]
    result['property_content'] = result['property_content'].replace('ap_s1_length && ', '')
    with pytest.raises(ValueError, match='Property differs'):
        validate_response(result, request, model)


@pytest.mark.parametrize('case', ['different_class', 'unrelated', 'uncited', 'not_a_member', 'mutable_category'])
def test_incompatible_participant_scopes_still_fail(specialized_scope, case):
    colreg, binding, source = specialized_scope
    special = binding['bindings'][-1]
    if case == 'different_class':
        source = source.replace(b'main {', b'''reactiveclass Other(5) {
statevars { int range; }
Other() { range = 2; }
}
main { Other other():();''')
        for record in (special, binding['bindings'][2]):
            record['target'].update({'class': 'Other', 'instances': ['other']})
    elif case == 'unrelated':
        colreg['extraction']['entities'][1].update(name='observer', source_text='observer')
    elif case == 'uncited':
        special['evidence'].pop()
    elif case == 'not_a_member':
        source = source.replace(b'vessel_type_pilot = true;', b'vessel_type_pilot = false;')
    else:
        source = source.replace(b'self.tick() after(1);', b'vessel_type_pilot = false; self.tick() after(1);')
    with pytest.raises(ValueError, match='Cross-participant scope requires explicit semantics'):
        prepare(colreg, binding, source)


def test_qualitative_specialized_obligation_and_scope_remain_unresolved(specialized_scope):
    colreg, binding, source = specialized_scope
    for statement in colreg['extraction']['statements']:
        statement.update(operator=None, value=None)
    binding['status'] = 'partial'
    for concept in binding['bindings'][1:3]:
        binding['unresolved_concepts'].append({
            key: concept[key] for key in ('kind', 'entity', 'concept', 'statement_ids', 'reason')
        })
    del binding['bindings'][1:3]
    request, model = prepare(colreg, binding, source)
    assert request['eligible_statements'] == []
    assert 'Unresolved prerequisite stmt01' in request['blocked']['stmt02']
    assert 'No supported scalar comparison' in request['blocked']['stmt02']
    assert request['canonical_supported_property'] == ''
    assert not validate_response(response(request), request, model)


@pytest.fixture
def rule22a_inputs():
    colreg = json.loads((RULE22A_HANDOFF / 'colreg_extraction.json').read_text())
    binding = json.loads((RULE22A_HANDOFF / 'semantic_binding.json').read_text())
    return colreg, binding, (ROOT / 'inputs/rebeca/original_model.rebeca').read_bytes()


def test_prescribed_light_assumption_preserves_ten_scoped_checks(rule22a_inputs):
    request, model = prepare(*rule22a_inputs)
    result = rule22a_synthesis_response(request)
    assumed = request['assumed_prerequisites']
    assert set(request['blocked']) == {'stmt01', 'stmt02'}
    assert assumed == {f'stmt{i:02}': 'stmt01' for i in range(4, 9)}
    assert validate_response(result, request, model) == set(assumed)
    note = ('These symbolic range checks assume the checked lights are prescribed for the vessel. '
            'Legal applicability remains unresolved.')
    text = result['property_content']
    assert '// ' + note in text
    assertions = expanded_assertions(text)
    ranges = (('masthead_light_range', 6), ('side_light_range', 3), ('stern_light_range', 3),
              ('towing_light_range', 3), ('allround_light_range', 3))
    assert assertions == [
        f'stmt{i:02}_vessel_{actor}: !(({actor}.ship_length >= 50)) || ({actor}.{field} >= {threshold});'
        for i, (field, threshold) in enumerate(ranges, start=4) for actor in ('s1', 's2')
    ]
    result['unresolved'].remove(note)
    with pytest.raises(ValueError, match='Missing prescribed-light applicability assumption'):
        validate_response(result, request, model)


def test_prescribed_scope_assumption_is_independent_of_rule_and_threshold(rule22a_inputs):
    colreg, binding, source = rule22a_inputs
    colreg['rule_id'] = binding['rule_id'] = 'OtherRule'
    colreg['extraction']['statements'][2].update(operator='<', value=12)
    request, model = prepare(colreg, binding, source)
    result = rule22a_synthesis_response(request)
    assert len(validate_response(result, request, model)) == 5
    assert len(expanded_assertions(result['property_content'])) == 10
    assert all('.ship_length < 12)' in line for line in expanded_assertions(result['property_content']))


@pytest.mark.parametrize('case', ['unknown_qualifier', 'missing_length', 'nested_qualifier'])
def test_prescribed_light_exception_cannot_erase_other_guards(rule22a_inputs, case):
    colreg, binding, source = rule22a_inputs
    qualifier, _, length, *ranges = colreg['extraction']['statements']
    if case == 'unknown_qualifier':
        qualifier['source_text'] = 'A different unmodeled condition'
    elif case == 'nested_qualifier':
        qualifier['applies_when'] = [length['id']]
    else:
        for statement in ranges:
            statement['applies_when'].remove(length['id'])
    request, _ = prepare(colreg, binding, source)
    assert not request['assumed_prerequisites']
    assert not request['eligible_statements']
    assert all('Unresolved prerequisite stmt01' in request['blocked'][s['id']] for s in ranges)
    assert request['canonical_supported_property'] == ''


@pytest.fixture
def masthead_exception():
    colreg, binding = fixture()
    scope, base = colreg['extraction']['statements']
    scope['value'] = 12
    base['value'] = 5
    upper = {**scope, 'id': 'stmt03', 'operator': '<', 'value': 50}
    narrow = {**upper, 'id': 'stmt04', 'role': 'condition', 'value': 20}
    base['applies_when'] = ['stmt01', 'stmt03']
    exception = {**base, 'id': 'stmt05', 'role': 'exception', 'value': 3,
                 'applies_when': ['stmt01', 'stmt03', 'stmt04']}
    colreg['extraction']['statements'] += [upper, narrow, exception]
    for record, ids in zip(binding['bindings'], [['stmt03', 'stmt04', 'stmt05'],
                                                   ['stmt03', 'stmt04'], ['stmt05']]):
        record['statement_ids'] += ids
    return colreg, binding


def test_masthead_shorter_vessel_exception_keeps_both_thresholds(masthead_exception):
    request, model = prepare(*masthead_exception, SOURCE)
    assert request['exception_overrides'] == {'stmt02': 'stmt05'}
    result = response(request)
    for record in result['requirements']:
        if record['statement_id'] in ('stmt04', 'stmt05'):
            record['disposition'] = 'context'
    assert validate_response(result, request, model) == {'stmt02'}
    for actor, assertion in zip(('s1', 's2'), expanded_assertions(result['property_content'])):
        # Evaluate the generated invariant at every boundary, including the
        # transition from the 3-mile exception back to the 5-mile requirement.
        expression = assertion.split(': ', 1)[1].rstrip(';')
        expression = re.sub(r'!(?!=)', 'not ', expression.replace('&&', 'and').replace('||', 'or'))
        for length in (11, 12, 19, 20, 49, 50):
            for distance in (2, 3, 4, 5):
                expected = length < 12 or length >= 50 or distance >= (3 if length < 20 else 5)
                assert eval(expression, {'__builtins__': {}},
                            {actor: SimpleNamespace(length=length, range=distance)}) == expected
    altered = {**result, 'property_content': result['property_content'].replace('.range >= 3', '.range >= 5')}
    with pytest.raises(ValueError, match='Property differs'):
        validate_response(altered, request, model)
    result['requirements'][-1]['disposition'] = 'unresolved'
    with pytest.raises(ValueError, match='requires context disposition for its exception'):
        validate_response(result, request, model)


@pytest.mark.parametrize('change', [
    {'applies_when': ['stmt01', 'stmt03']},
    {'unit': 'kilometres'},
])
def test_unsupported_numeric_exception_blocks_base(masthead_exception, change):
    colreg, binding = masthead_exception
    colreg['extraction']['statements'][-1].update(change)
    request, _ = prepare(colreg, binding, SOURCE)
    assert 'Unresolved exception applicability: stmt05' in request['blocked']['stmt02']
    assert not request['canonical_supported_property']


@pytest.fixture
def cooling_limits():
    source = b'''reactiveclass CoolingLoop(3) {
statevars { int pressure; int thermal_index; double flow; }
CoolingLoop() { pressure = 42; thermal_index = -3; flow = 2.0; }
}
main { CoolingLoop loop():(); }
'''
    specs = [
        ('stmt01', 'scope', 'pressure', '>', 40, [], 'For pressure above 40'),
        ('stmt02', 'obligation', 'flow', '<', 7.25, ['stmt01'], 'Flow must be below 7.25'),
        ('stmt03', 'condition', 'thermal_index', '<=', -2, [], 'When the thermal index is at most -2'),
        ('stmt04', 'exception', 'flow', '<', 2.5, ['stmt01', 'stmt03'], 'Use a flow limit below 2.5 instead'),
        ('stmt05', 'obligation', 'pressure', '<=', 90, [], 'Pressure must not exceed 90'),
    ]
    colreg = {
        'status': 'ok', 'rule_id': 'CoolingLimits',
        'extraction': {
            'entities': [dict(id='loop', name='cooling loop', type='participant', source_text='cooling loop')],
            'statements': [dict(id=sid, role=role, subjects=['loop'], concept=concept, source_text=quote,
                                predicate=quote, operator=op, value=value, unit=None, applies_when=deps)
                           for sid, role, concept, op, value, deps, quote in specs],
            'references': [],
        },
        'open_assumptions': [],
    }
    bindings = [
        dict(kind='entity' if concept is None else 'concept', entity='loop', concept=concept,
             statement_ids=[sid for sid, _, field, *_ in specs if concept is None or field == concept],
             target={'class': 'CoolingLoop', 'instances': ['loop'], 'variable': concept},
             match_type='exact', reason='Synthetic scalar correspondence',
             evidence=[{'input': 'colreg', 'pointer': '/extraction/entities/0'},
                       {'input': 'rebeca', 'pointer': '/reactive_classes/0'}], limitations=[])
        for concept in (None, 'pressure', 'thermal_index', 'flow')
    ]
    return colreg, dict(status='ok', rule_id=colreg['rule_id'], bindings=bindings, unresolved_concepts=[]), source


def test_exception_preserves_strict_fractional_upper_limits(cooling_limits):
    request, model = prepare(*cooling_limits)
    assert request['exception_overrides'] == {'stmt02': 'stmt04'}
    result = response(request)
    for record in result['requirements']:
        if record['statement_id'] in ('stmt03', 'stmt04'):
            record['disposition'] = 'context'
    assert validate_response(result, request, model) == {'stmt02', 'stmt05'}
    flow_assertion, pressure_assertion = expanded_assertions(result['property_content'])
    assert pressure_assertion == 'stmt05_loop_loop: (loop.pressure <= 90);'
    expression = flow_assertion.split(': ', 1)[1].rstrip(';')
    expression = expression.replace('!', 'not ').replace('&&', 'and').replace('||', 'or')
    for pressure in (40, 41):
        for thermal_index in (-3, -2, -1):
            for flow in (2.49, 2.5, 7.24, 7.25):
                expected = pressure <= 40 or flow < (2.5 if thermal_index <= -2 else 7.25)
                loop = SimpleNamespace(pressure=pressure, thermal_index=thermal_index, flow=flow)
                assert eval(expression, {'__builtins__': {}}, {'loop': loop}) == expected


def test_competing_numeric_exceptions_block_only_the_affected_obligation(cooling_limits):
    colreg, binding, source = cooling_limits
    statements = colreg['extraction']['statements']
    statements.extend([
        dict(statements[2], id='stmt06', operator='>=', value=-5,
             source_text='When the thermal index is at least -5', predicate='Thermal index is at least -5'),
        dict(statements[3], id='stmt07', value=1.5, applies_when=['stmt01', 'stmt06'],
             source_text='Use a flow limit below 1.5 instead', predicate='Flow is below 1.5'),
    ])
    for record in binding['bindings']:
        record['statement_ids'].extend({None: ['stmt06', 'stmt07'], 'thermal_index': ['stmt06'],
                                        'flow': ['stmt07']}.get(record['concept'], []))
    request, model = prepare(colreg, binding, source)
    assert request['exception_overrides'] == {}
    assert request['blocked'] == {
        'stmt02': ['Unresolved exception applicability: stmt04, stmt07'],
        'stmt04': ['Exception overrides require explicit precedence'],
        'stmt07': ['Exception overrides require explicit precedence'],
    }
    result = response(request)
    for record in result['requirements']:
        if record['statement_id'] in ('stmt03', 'stmt06'):
            record['disposition'] = 'context'
    assert validate_response(result, request, model) == {'stmt05'}
    assert expanded_assertions(result['property_content']) == ['stmt05_loop_loop: (loop.pressure <= 90);']


@pytest.fixture
def external_scope():
    colreg, binding = fixture()
    scope, obligation = colreg['extraction']['statements']
    qualifier = {**scope, 'id': 'stmt03', 'concept': 'external_scope',
                 'source_text': 'Equipment in the designated area', 'operator': None, 'value': None}
    colreg['extraction']['statements'].append(qualifier)
    obligation['applies_when'].append('stmt03')
    binding['bindings'][0]['statement_ids'].append('stmt03')
    binding.update(status='partial', unresolved_concepts=[{
        'kind': 'concept', 'entity': 'vessel', 'concept': 'external_scope',
        'statement_ids': ['stmt03'], 'reason': 'External designation not represented',
    }])
    colreg['open_assumptions'] = [{'scope_statement_id': 'stmt03',
                                  'source_text': qualifier['source_text'], 'reason': 'External designation'}]
    return colreg, binding


def test_explicit_external_scope_with_matching_subject(external_scope):
    colreg, binding = external_scope
    qualifier = colreg['extraction']['statements'][2]
    request, model = prepare(colreg, binding, SOURCE)
    assert request['assumed_prerequisites'] == {'stmt02': 'stmt03'}
    result = response(request)
    with pytest.raises(ValueError, match='Missing external applicability assumption'):
        validate_response(result, request, model)
    result['unresolved'].extend(request['semantic_uncertainties']['stmt02'])
    assert validate_response(result, request, model) == {'stmt02'}
    assert qualifier['source_text'] in result['property_content']
    assert all('.length >= 50)' in line for line in expanded_assertions(result['property_content']))


@pytest.mark.parametrize('linked', [True, False])
def test_subjectless_assumption_is_local_to_explicit_dependents(external_scope, linked):
    colreg, binding = external_scope
    _, obligation, qualifier = colreg['extraction']['statements']
    qualifier['subjects'] = []
    binding['bindings'][0]['statement_ids'].remove('stmt03')
    binding.update(status='ok', unresolved_concepts=[])
    if not linked:
        obligation['applies_when'].remove('stmt03')
    colreg['extraction']['statements'].append(dict(obligation, id='stmt04', value=4, applies_when=[]))
    for record in (binding['bindings'][0], binding['bindings'][2]):
        record['statement_ids'].append('stmt04')
    validate_extraction(colreg)
    original = copy.deepcopy(colreg)
    request, model = prepare(colreg, binding, SOURCE)
    assert colreg == request['colreg'] == original
    assert request['blocked']['stmt03'] == ['No participant scope', 'No supported scalar comparison']
    assert request['assumed_prerequisites'] == ({'stmt02': 'stmt03'} if linked else {})
    assert 'stmt04' not in request['semantic_uncertainties']
    result = response(request)
    if linked:
        with pytest.raises(ValueError, match='Missing external applicability assumption'):
            validate_response(result, request, model)
        result['unresolved'].extend(request['semantic_uncertainties']['stmt02'])
        assert '// Assumed prerequisite stmt03 for statements: stmt02.' in result['property_content']
    else:
        assert qualifier['source_text'] not in result['property_content']
        assert 'stmt02' not in request['semantic_uncertainties']
    assert validate_response(result, request, model) == {'stmt02', 'stmt04'}
    assert expanded_assertions(result['property_content']) == [
        *(f'stmt02_vessel_{actor}: !(({actor}.length >= 50)) || ({actor}.range >= 6);' for actor in ('s1', 's2')),
        *(f'stmt04_vessel_{actor}: ({actor}.range >= 4);' for actor in ('s1', 's2')),
    ]


def test_linked_assumption_does_not_cross_mismatched_subjects(external_scope):
    colreg, binding = external_scope
    qualifier = colreg['extraction']['statements'][2]
    qualifier['subjects'] = ['inspector']
    colreg['extraction']['entities'].append(dict(id='inspector', name='inspector', type='participant',
                                                 source_text='inspector'))
    binding['bindings'][0]['statement_ids'].remove('stmt03')
    concept = binding['unresolved_concepts'][0]
    concept['entity'] = 'inspector'
    binding['unresolved_concepts'].append(dict(concept, kind='entity', concept=None))
    validate_extraction(colreg)
    with pytest.raises(ValueError, match='Cross-participant scope requires explicit semantics'):
        prepare(colreg, binding, SOURCE)


@pytest.mark.parametrize('reference', [
    {'scope_statement_id': 'stmt99'},
    {'source_text': 'A different designation'},
])
def test_external_assumption_requires_known_scope_and_exact_quote(external_scope, reference):
    colreg, _ = external_scope
    colreg['open_assumptions'][0].update(reference)
    with pytest.raises(ValueError, match='Applicability assumption must cite its exact scope statement'):
        validate_extraction(colreg)


@pytest.mark.parametrize('declare_second_assumption', [False, True])
def test_independent_unresolved_prerequisites_block_conditional_check(external_scope, declare_second_assumption):
    colreg, binding = external_scope
    _, obligation, qualifier = colreg['extraction']['statements']
    quote = 'Equipment in an active inspection period'
    colreg['extraction']['statements'].append(dict(qualifier, id='stmt04', concept='inspection_period',
                                                  source_text=quote, predicate=quote))
    obligation['applies_when'].append('stmt04')
    binding['bindings'][0]['statement_ids'].append('stmt04')
    binding['unresolved_concepts'].append(dict(binding['unresolved_concepts'][0],
        concept='inspection_period', statement_ids=['stmt04'], reason='Inspection period is unrepresented'))
    if declare_second_assumption:
        colreg['open_assumptions'].append(dict(scope_statement_id='stmt04', source_text=quote,
                                               reason='Inspection period specified externally'))
    validate_extraction(colreg)
    request, model = prepare(colreg, binding, SOURCE)
    assert request['blocked']['stmt02'] == ['Unresolved prerequisite stmt03', 'Unresolved prerequisite stmt04']
    assert request['assumed_prerequisites'] == {}
    assert not request['eligible_statements'] and not request['canonical_supported_property']
    assert validate_response(response(request), request, model) == set()


@pytest.mark.parametrize('mutation', ['threshold', 'actor', 'scope', 'tautology'])
def test_rejects_invented_property(mutation):
    request, model = prepare(*fixture(), SOURCE)
    result = response(request)
    before, after = {'threshold': ('>= 6', '>= 3'), 'actor': ('s2.range', 's3.range'), 'scope': ('>= 50', '> 50'), 'tautology': ('(s1.range >= 6)', 'true')}[mutation]
    result['property_content'] = result['property_content'].replace(before, after)
    with pytest.raises(ValueError, match='Property differs'):
        validate_response(result, request, model)


@pytest.mark.parametrize('uncertainty', ['unit', 'limitation', 'assumption'])
def test_uncertainty_is_reported_without_vetoing_symbolic_candidates(uncertainty):
    colreg, binding = fixture()
    if uncertainty == 'unit':
        colreg['extraction']['statements'][0]['unit'] = 'metres'
    elif uncertainty == 'limitation':
        binding['bindings'][1]['limitations'] = ['Unknown semantics']
    else:
        colreg['open_assumptions'] = [{'source_text': 'test', 'reason': 'unknown'}]
    request, model = prepare(colreg, binding, SOURCE)
    assert request['blocked'] == {}
    assert request['eligible_statements'] == ['stmt02']
    assert 'stmt02' in request['semantic_uncertainties']
    assert 'CONDITIONAL SYMBOLIC CHECKS' in request['canonical_supported_property']
    assert ('stmt02_vessel_s1: !((s1.length >= 50)) || (s1.range >= 6);'
            in expanded_assertions(request['canonical_supported_property']))
    validate_response(response(request), request, model)


@pytest.mark.parametrize('fault', ['field', 'instance', 'coverage', 'evidence', 'cycle', 'partial_actors', 'duplicate'])
def test_invalid_inputs(fault):
    colreg, binding = fixture()
    if fault == 'field':
        binding['bindings'][1]['target']['variable'] = 'invented'
    elif fault == 'instance':
        binding['bindings'][1]['target']['instances'] = ['s3']
    elif fault == 'coverage':
        binding['bindings'].pop()
    elif fault == 'evidence':
        binding['bindings'][1]['evidence'][0]['pointer'] = '/missing'
    elif fault == 'cycle':
        colreg['extraction']['statements'][0]['applies_when'] = ['stmt01']
    elif fault == 'partial_actors':
        binding['bindings'][1]['target']['instances'] = ['s1']
    else:
        binding['bindings'].append(copy.deepcopy(binding['bindings'][1]))
    with pytest.raises(ValueError):
        prepare(colreg, binding, SOURCE)


def test_pure_observer_patch_and_reject_behavior():
    request, model = prepare(*fixture(), SOURCE)
    result = response(request)
    section = request['sections'][0]
    patch = {'section_id': section['id'], 'section_sha256': section['sha256'], 'old': '}',
             'new': 'boolean observed() { return range >= 6; }\n}', 'reason': 'Test observation'}
    result['patches'] = [patch]
    validate_response(result, request, model)
    changed = apply_patches(SOURCE, digest(SOURCE), request['sections'], result['patches'])
    assert b'length = l; range = 2;' in changed
    patch['new'] = 'msgsrv cheat() { range = 6; }\n}'
    with pytest.raises(ValueError, match='pure observation'):
        validate_response(result, request, model)


def test_missing_disposition():
    request, model = prepare(*fixture(), SOURCE)
    result = response(request)
    result['requirements'].pop()
    with pytest.raises(ValueError, match='Incomplete'):
        validate_response(result, request, model)


def test_cli_external_response_and_preservation(tmp_path):
    colreg, binding = fixture()
    request, _ = prepare(colreg, binding, SOURCE)
    for name, value in [('colreg', colreg), ('binding', binding), ('response', response(request))]:
        (tmp_path / (name + '.json')).write_text(json.dumps(value))
    (tmp_path / 'model.rebeca').write_bytes(SOURCE)
    out = tmp_path / 'result'
    args = ['--colreg', str(tmp_path / 'colreg.json'), '--binding', str(tmp_path / 'binding.json'), '--model', str(tmp_path / 'model.rebeca'), '--response', str(tmp_path / 'response.json'), '--output-dir', str(out)]
    assert main(args) == 0
    assert (out / 'model.rebeca').read_bytes() == SOURCE
    assert (out / 'model.diff').read_bytes() == b''
    assert (out / 'model.property').read_text() == response(request)['property_content']
    assert main(args) == 1
    assert (tmp_path / 'model.rebeca').read_bytes() == SOURCE


def test_missing_binding_fails_before_provider_or_outputs(tmp_path, monkeypatch):
    monkeypatch.setattr('scripts.synthesis.synthesis.invoke_codex', lambda *a: pytest.fail('Provider must not run'))
    output = tmp_path / 'result'
    assert main(['--colreg', str(RULE22A_HANDOFF / 'colreg_extraction.json'), '--binding', str(tmp_path / 'missing.json'), '--model', str(ROOT / 'inputs/rebeca/original_model.rebeca'), '--output-dir', str(output), '--prepare-only']) == 1
    assert not output.exists()


@pytest.mark.parametrize('expression', ['range > 6', 'range >= -6', 'range >= 7', 'range >= 6 >= 6', 'range++', 'unknown >= 6', 'tick()', 'true'])
def test_rejects_unsupported_observer(expression):
    request, model = prepare(*fixture(), SOURCE)
    result = response(request)
    section = request['sections'][0]
    result['patches'] = [{'section_id': section['id'], 'section_sha256': section['sha256'], 'old': '}', 'new': f'boolean observe() {{ return {expression}; }}\n}}', 'reason': 'test'}]
    with pytest.raises(ValueError):
        validate_response(result, request, model)


def test_fully_blocked_run_has_no_property_file(tmp_path):
    colreg, binding = fixture()
    colreg['extraction']['statements'][1]['operator'] = None
    request, _ = prepare(colreg, binding, SOURCE)
    for name, value in [('colreg', colreg), ('binding', binding), ('response', response(request))]:
        (tmp_path / (name + '.json')).write_text(json.dumps(value))
    (tmp_path / 'model.rebeca').write_bytes(SOURCE)
    out = tmp_path / 'result'
    assert main(['--colreg', str(tmp_path / 'colreg.json'), '--binding', str(tmp_path / 'binding.json'), '--model', str(tmp_path / 'model.rebeca'), '--response', str(tmp_path / 'response.json'), '--output-dir', str(out)]) == 0
    assert not (out / 'model.property').exists()
    assert (out / 'model.rebeca').read_bytes() == SOURCE
    assert json.loads((out / 'report.json').read_text())['status'] == 'partial'


def test_provider_one_turn_usage_and_compact_input(monkeypatch):
    from types import SimpleNamespace
    from scripts.synthesis.synthesis import invoke_codex
    request, _ = prepare(*fixture(), SOURCE)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        assert 'self.tick' not in kwargs['input']
        assert kwargs['timeout'] == 10
        assert '--ephemeral' in command
        assert 'features.shell_tool=false' in command
        assert not list(Path(command[command.index('-C') + 1]).iterdir())
        Path(command[command.index('--output-last-message') + 1]).write_text(json.dumps(response(request)))
        return SimpleNamespace(returncode=0, stdout=json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 100, 'output_tokens': 50}}))
    monkeypatch.setattr('scripts.synthesis.synthesis.subprocess.run', run)
    result, usage = invoke_codex(request, 10)
    assert len(calls) == 1
    assert usage['invocations'] == 1
    assert usage['input_tokens'] == 100
    assert usage['output_tokens'] == 50
    assert result == response(request)


@pytest.mark.parametrize('tool_type', ['command_execution', 'mcp_tool_call', 'custom_tool_call', 'collab_tool_call'])
def test_provider_tool_output_rejected(monkeypatch, tool_type):
    from types import SimpleNamespace
    from scripts.synthesis.synthesis import invoke_codex
    monkeypatch.setattr('scripts.synthesis.synthesis.subprocess.run', lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps({'type': 'item.completed', 'item': {'type': tool_type}})))
    request, _ = prepare(*fixture(), SOURCE)
    with pytest.raises(ValueError, match='used tools'):
        invoke_codex(request, 10)


def test_portable_agent_copy_matches():
    assert (ROOT / 'agents/synthesis_agent.md').read_bytes() == (ROOT / '.opencode/agents/synthesis_agent.md').read_bytes()


def test_unmapped_intensity_does_not_block_scoped_ranges():
    colreg, binding = fixture()
    intensity = dict(colreg['extraction']['statements'][1], id='stmt03', concept='intensity', operator=None, value=None, applies_when=[])
    colreg['extraction']['statements'].append(intensity)
    binding['bindings'][0]['statement_ids'].append('stmt03')
    binding['status'] = 'partial'
    binding['unresolved_concepts'] = [{'kind': 'concept', 'entity': 'vessel', 'concept': 'intensity', 'statement_ids': ['stmt03'], 'reason': 'No model field or Annex I definition'}]
    binding['bindings'][0]['limitations'] = ['Participant correspondence does not establish compliance.']
    colreg['extraction']['statements'][0]['unit'] = 'metres'
    colreg['extraction']['statements'][1]['unit'] = 'miles'
    request, model = prepare(colreg, binding, SOURCE)
    assert set(request['blocked']) == {'stmt03'}
    assert request['eligible_statements'] == ['stmt02']
    assert 'stmt01' in request['semantic_uncertainties']
    assert 's1.length >= 50' in request['canonical_supported_property']
    assert 's2.range >= 6' in request['canonical_supported_property']
    assert 'intensity' not in request['canonical_supported_property']
    validate_response(response(request), request, model)


def test_missing_scope_blocks_dependents_but_not_independent_obligation():
    colreg, binding = fixture()
    colreg['extraction']['statements'][0]['operator'] = None
    independent = dict(colreg['extraction']['statements'][1], id='stmt03', applies_when=[])
    colreg['extraction']['statements'].append(independent)
    binding['bindings'][0]['statement_ids'].append('stmt03')
    binding['bindings'][2]['statement_ids'].append('stmt03')
    request, model = prepare(colreg, binding, SOURCE)
    assert set(request['blocked']) == {'stmt01', 'stmt02'}
    assert request['eligible_statements'] == ['stmt03']
    validate_response(response(request), request, model)


def test_generated_obligation_cannot_claim_its_guard_unresolved():
    request, model = prepare(*fixture(), SOURCE)
    result = response(request)
    result['requirements'][0]['disposition'] = 'unresolved'
    with pytest.raises(ValueError, match='guard'):
        validate_response(result, request, model)


@pytest.mark.parametrize('outcome', ['nonzero', 'timeout', 'launch_failed', 'missing_response'])
def test_cli_diagnostics_survive_failure(monkeypatch, tmp_path, outcome):
    import subprocess
    from types import SimpleNamespace
    from scripts.synthesis.synthesis import invoke_codex
    request, _ = prepare(*fixture(), SOURCE)
    def run(*args, **kwargs):
        if outcome == 'timeout':
            raise subprocess.TimeoutExpired('codex', 5, output=b'partial stdout', stderr=b'partial stderr')
        if outcome == 'launch_failed':
            raise FileNotFoundError('codex not found')
        return SimpleNamespace(returncode=1 if outcome == 'nonzero' else 0, stderr='underlying diagnostic', stdout=json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 42, 'output_tokens': 7}}))
    monkeypatch.setattr('scripts.synthesis.synthesis.subprocess.run', run)
    with pytest.raises((RuntimeError, OSError, subprocess.TimeoutExpired)) as error:
        invoke_codex(request, 5, tmp_path)
    assert (tmp_path / 'cli.stdout.jsonl').exists()
    stderr = (tmp_path / 'cli.stderr.log').read_text()
    if outcome in ('nonzero', 'missing_response'):
        assert 'underlying diagnostic' in str(error.value)
        assert stderr == 'underlying diagnostic'
        assert json.loads((tmp_path / 'usage.result.json').read_text())['input_tokens'] == 42
    if outcome == 'timeout':
        assert stderr == 'partial stderr'
    assert (tmp_path / 'cli.diagnostics.json').exists()


@pytest.mark.parametrize('outcome', ['success', 'timeout'])
def test_cli_uses_private_writable_state_and_preserves_parent(monkeypatch, tmp_path, outcome):
    import os
    import stat
    import subprocess
    from types import SimpleNamespace
    from scripts.synthesis.synthesis import invoke_codex
    source_home = tmp_path / 'readonly-source'
    source_home.mkdir()
    originals = {'auth.json': '{"test_credential":"synthetic"}', 'config.toml': '# test config\n'}
    for name, content in originals.items():
        (source_home / name).write_text(content)
        (source_home / name).chmod(0o400)
    monkeypatch.setenv('CODEX_HOME', str(source_home))
    monkeypatch.setenv('HTTPS_PROXY', 'http://synthetic-proxy.invalid')
    parent_home = os.environ.get('HOME')
    seen = []
    request, _ = prepare(*fixture(), SOURCE)
    def run(command, **kwargs):
        child = kwargs['env']
        state = Path(child['CODEX_HOME'])
        seen.append(state)
        assert state != source_home
        if os.name != 'nt':
            assert stat.S_IMODE(state.stat().st_mode) == 0o700
        assert child.get('HOME') == parent_home
        assert child['HTTPS_PROXY'] == os.environ['HTTPS_PROXY']
        assert os.environ['CODEX_HOME'] == str(source_home)
        assert not list(Path(command[command.index('-C') + 1]).iterdir())
        for name, content in originals.items():
            assert (state / name).read_text() == content
            if os.name != 'nt':
                assert stat.S_IMODE((state / name).stat().st_mode) == 0o600
            else:
                assert os.access(state / name, os.W_OK)
        (state / 'installation_id').write_text('writable')
        if outcome == 'timeout':
            raise subprocess.TimeoutExpired('codex', 5)
        Path(command[command.index('--output-last-message') + 1]).write_text(json.dumps(response(request)))
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr('scripts.synthesis.synthesis.subprocess.run', run)
    if outcome == 'timeout':
        with pytest.raises(subprocess.TimeoutExpired):
            invoke_codex(request, 5)
    else:
        invoke_codex(request, 5)
    assert len(seen) == 1 and not seen[0].exists()
    for name, content in originals.items():
        assert (source_home / name).read_text() == content
        if os.name != 'nt':
            assert stat.S_IMODE((source_home / name).stat().st_mode) == 0o400
        else:
            assert not (source_home / name).stat().st_mode & stat.S_IWRITE
    assert not (source_home / 'installation_id').exists()


def test_prepare_and_import_never_call_provider(monkeypatch, tmp_path):
    from scripts.extraction.rebeca_extractor import parse_model
    monkeypatch.setattr('scripts.synthesis.synthesis.invoke_codex', lambda *a: pytest.fail('No nested CLI'))
    monkeypatch.setattr('scripts.synthesis.synthesis.subprocess.run', lambda *a, **kw: pytest.fail('No child processes'))
    colreg, binding = fixture()
    for name, value in [('colreg', colreg), ('binding', binding), ('rebeca', parse_model(SOURCE.decode(), '<input>'))]:
        (tmp_path / (name + '.json')).write_text(json.dumps(value))
    model_path = tmp_path / 'model.rebeca'
    model_path.write_bytes(SOURCE)
    base = ['--colreg', str(tmp_path / 'colreg.json'), '--binding', str(tmp_path / 'binding.json'), '--rebeca', str(tmp_path / 'rebeca.json'), '--model', str(model_path)]
    prepared, final = tmp_path / 'prepared', tmp_path / 'final'
    assert main(base + ['--output-dir', str(prepared), '--prepare-only']) == 0
    request = json.loads((prepared / 'request.json').read_text())
    assert len(request['input_provenance']) == 4
    assert not (prepared / 'model.property').exists()
    response_path = tmp_path / 'hosted-response.json'
    response_path.write_text(json.dumps(response(request)))
    assert main(base + ['--output-dir', str(final), '--response', str(response_path)]) == 0
    assert json.loads((final / 'request.json').read_text()) == request
    assert (final / 'model.rebeca').read_bytes() == SOURCE
    assert json.loads((final / 'usage.json').read_text())['invocations'] == 0
    assert (final / 'model.property').read_text() == response(request)['property_content']
    assert json.loads(response_path.read_text()) == json.loads((final / 'response.json').read_text())
    # Tamper with a saved upstream inventory: fail before producing artifacts.
    saved = json.loads((tmp_path / 'rebeca.json').read_text())
    saved['reactive_classes'][0]['state_variables'][0]['name'] = 'stale_name'
    (tmp_path / 'rebeca.json').write_text(json.dumps(saved))
    stale_out = tmp_path / 'stale'
    assert main(base + ['--output-dir', str(stale_out), '--prepare-only']) == 1
    assert not stale_out.exists()


def test_synthesis_requires_explicit_prepare_or_import(monkeypatch, tmp_path):
    monkeypatch.setattr('scripts.synthesis.synthesis.invoke_codex', lambda *a: pytest.fail('No implicit CLI'))
    with pytest.raises(SystemExit) as exc:
        main(['--colreg', 'missing.json', '--binding', 'missing.json', '--model', 'missing.rebeca', '--output-dir', str(tmp_path / 'out')])
    assert exc.value.code == 2
