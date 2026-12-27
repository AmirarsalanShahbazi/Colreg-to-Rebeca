"""Exemption contract and deterministic symbolic assertion regressions."""
from itertools import product

import pytest
from jsonschema import ValidationError

from scripts.binding.semantic_binding import expected_keys
from scripts.extraction.colreg_contract import validate_extraction
from scripts.synthesis.synthesis import prepare, validate_response
from tests.integration.test_compound_requirements import compound_fixture, unbind
from tests.synthesis.test_synthesis import expanded_assertions, response


def exemption_fixture():
    colreg, binding, source = compound_fixture()
    statements = colreg['extraction']['statements']
    scope, duty, exhibition, abaft, height, _ = statements
    statements.pop()
    binding['bindings'].pop()
    binding['bindings'][0]['statement_ids'].remove('stmt06')
    scope.update(concept='applicable', operator='==', value=True, source_text='A vessel in scope')
    binding['bindings'][1].update(concept='applicable')
    binding['bindings'][1]['target']['variable'] = 'in_scope'
    source = source.replace(b'boolean d;', b'boolean in_scope;')
    duty.update(source_text='shall exhibit a second light abaft of and higher than the forward light',
                expression={'op': 'all', 'children': ['stmt03', 'stmt04', 'stmt05']},
                objects={'second': 'second light', 'forward': 'forward light'})
    for index, (leaf, concept, quote, roles) in enumerate((
        (exhibition, 'exhibition', 'exhibit a second light', ['second']),
        (abaft, 'abaft', 'abaft of', ['second', 'forward']),
        (height, 'height', 'higher than the forward light', ['second', 'forward']),
    ), 2):
        leaf.update(concept=concept, source_text=quote, object_roles=roles)
        binding['bindings'][index].update(concept=concept, object_slots={role: role for role in roles})

    trigger = dict(scope, id='stmt07', role='condition', concept='vessel_length',
                   source_text='less than 50 meters in length', operator='<', value=50, unit='meters')
    exemption = dict(duty, id='stmt08', role='exemption', target_duty_id='stmt02',
                     source_text='A vessel less than 50 meters in length is exempt and may exhibit the light.',
                     permission_source_text='may exhibit the light', applies_when=['stmt01', 'stmt07'])
    del exemption['expression'], exemption['objects']
    statements.extend([trigger, exemption])
    binding['bindings'][0]['statement_ids'].extend(['stmt07', 'stmt08'])
    binding['bindings'].append(dict(
        binding['bindings'][1], concept='vessel_length', statement_ids=['stmt07'],
        target=dict(binding['bindings'][1]['target'], variable='length'),
        evidence=[
            {'input': 'colreg', 'pointer': '/extraction/statements/5'},
            {'input': 'rebeca', 'pointer': '/reactive_classes/0/state_variables/0'},
        ],
    ))
    return colreg, binding, source


def test_symbolic_exemption_boundaries_and_each_compound_requirement():
    colreg, binding, source = exemption_fixture()
    request, model = prepare(colreg, binding, source)
    assert request['eligible_statements'] == ['stmt02']
    assert request['obligation_exemptions'] == {'stmt02': ['stmt08']}
    assert request['exception_overrides'] == {}
    assert not request['refinement_candidates']
    assert all(unit['compatibility'] == 'unknown' and unit['model_unit'] is None
               for unit in request['unit_assessments'])
    assert len(request['unit_assessments']) == 1
    assert 'thresholds are symbolic only' in request['canonical_supported_property']
    assert all('stmt08' not in ids for key, ids in expected_keys(colreg).items() if key[0] == 'concept')

    text = request['canonical_supported_property']
    for actor, line in zip(('s1', 's2'), expanded_assertions(text), strict=True):
        assert line == (
            f'stmt02_vessel_{actor}: !(({actor}.in_scope == true) && !(({actor}.length < 50))) || '
            f'(({actor}.a == true) && ({actor}.b == true) && ({actor}.c == true));'
        )
        expression = line.split(': ', 1)[1].rstrip(';')
        expression = expression.replace('!=', '≠').replace('!', ' not ').replace('≠', '!=')
        expression = expression.replace('&&', 'and').replace('||', 'or').replace('true', 'True')
        for length, (in_scope, exhibit, abaft, higher) in product((49, 50, 51), product((False, True), repeat=4)):
            actual = expression
            for field, value in dict(length=length, in_scope=in_scope, a=exhibit, b=abaft, c=higher).items():
                actual = actual.replace(f'{actor}.{field}', str(value))
            assert eval(actual.strip(), {'__builtins__': {}}) == (
                not in_scope or length < 50 or (exhibit and abaft and higher))
    result = response(request)
    for row in result['requirements']:
        if row['statement_id'] != 'stmt02':
            row['disposition'] = 'context'
    assert validate_response(result, request, model) == {'stmt02'}
    result['requirements'][-1]['disposition'] = 'unresolved'
    with pytest.raises(ValueError, match='context disposition for its exemption'):
        validate_response(result, request, model)


def test_unresolved_trigger_blocks_target_without_requesting_waiver_field():
    colreg, binding, source = exemption_fixture()
    unbind(binding, -1)
    request, _ = prepare(colreg, binding, source)
    assert request['blocked']['stmt08'] == ['Unresolved prerequisite stmt07']
    assert request['blocked']['stmt02'] == ['Unresolved exemption trigger: stmt08']
    assert request['canonical_supported_property'] == ''


@pytest.mark.parametrize('changes,error', [
    ({'target_duty_id': ['stmt02', 'stmt03']}, ValidationError),
    ({'target_duty_id': 'stmt01'}, ValueError),
    ({'target_duty_id': 'stmt99'}, ValueError),
    ({'concept': 'other_duty'}, ValueError),
    ({'subjects': []}, ValueError),
    ({'applies_when': ['stmt07']}, ValueError),
    ({'applies_when': ['stmt01']}, ValueError),
    ({'source_text': 'The vessel may exhibit the light.'}, ValueError),
    ({'permission_source_text': 'may display other lamps'}, ValueError),
])
def test_rejects_ambiguous_or_ungrounded_exemption(changes, error):
    colreg, binding, source = exemption_fixture()
    colreg['extraction']['statements'][-1].update(changes)
    with pytest.raises(error):
        validate_extraction(colreg)
    with pytest.raises(error):
        prepare(colreg, binding, source)



def test_explicit_target_does_not_waive_another_duty_with_the_same_concept():
    from tests.synthesis.test_synthesis import SOURCE, fixture

    colreg, binding = fixture()
    scope, duty = colreg['extraction']['statements']
    scope.update(value=0)
    sibling = dict(duty, id='stmt03', value=8, source_text='Another range requirement')
    trigger = dict(scope, id='stmt04', role='condition', source_text='length below 50',
                   operator='<', value=50)
    exemption = dict(duty, id='stmt05', role='exemption', target_duty_id='stmt02',
                     source_text='The first duty is waived for length below 50.',
                     operator=None, value=None, applies_when=['stmt01', 'stmt04'])
    colreg['extraction']['statements'].extend([sibling, trigger, exemption])
    for row, ids in zip(binding['bindings'], (['stmt03', 'stmt04', 'stmt05'], ['stmt04'], ['stmt03'])):
        row['statement_ids'].extend(ids)

    request, _ = prepare(colreg, binding, SOURCE)
    assert request['obligation_exemptions'] == {'stmt02': ['stmt05']}
    lines = expanded_assertions(request['canonical_supported_property'])
    assert all('length < 50' in line for line in lines if line.startswith('stmt02'))
    assert all('length < 50' not in line for line in lines if line.startswith('stmt03'))
