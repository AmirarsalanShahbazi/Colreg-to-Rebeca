"""Exercise shared definitions with authored fixtures and no specialist calls."""
from types import SimpleNamespace

import pytest

from scripts.binding.semantic_binding import definition_groundings, validate_result
from scripts.coordinator import pipeline
from scripts.extraction.colreg_contract import validate_extraction
from scripts.extraction.shared_definitions import COLREG_INPUTS, linked_definitions
from scripts.synthesis.synthesis import prepare, validate_response
from tests.synthesis.test_synthesis import SOURCE, expanded_assertions, fixture, response


RULE = COLREG_INPUTS / 'G1/Rule23/23_a_i.txt'
MODEL = SOURCE.replace(b'int length; int range;',
                       b'int length; int range; boolean free_of_anchor; boolean made_fast; boolean aground;')


@pytest.fixture
def underway():
    colreg, binding = fixture()
    extraction = colreg['extraction']
    extraction['definitions'] = linked_definitions(RULE)
    extraction['entities'][0]['source_text'] = 'power-driven vessel'
    scope, duty = extraction['statements']
    scope.update(source_text='underway', concept='underway', predicate='The vessel is underway.',
                 definition_id='rule_3_i', operator=None, value=None)
    duty['source_text'] = 'shall exhibit: a masthead light forward'
    # This numeric duty comes from the synthetic synthesis fixture. Replace it
    # with a synthetic direct exhibition predicate for the Rule 23(a)(i) tests.
    duty.update(concept='display_on', predicate='The forward masthead light is actively exhibited.',
                operator=None, value=None)
    binding['bindings'].pop(1)
    binding['bindings'][0]['match_type'] = 'semantic'
    concept = binding['bindings'][1]
    concept.update(concept='display_on', boolean_predicates=[{'statement_id': 'stmt02', 'value': True}],
                   evidence=[{'input': 'colreg', 'pointer': '/extraction/statements/1'},
                             {'input': 'rebeca', 'pointer': '/reactive_classes/0/state_variables/5'}])
    concept['target']['variable'] = 'display_on'
    binding['definition_bindings'] = [
        {'statement_id': 'stmt01', 'component_id': component, 'variable': field,
         'value_when_true': polarity, 'reason': 'Synthetic fixture supplies this state meaning.',
         'evidence': f'/reactive_classes/0/state_variables/{index}'}
        for index, component, field, polarity in (
            (2, 'at_anchor', 'free_of_anchor', False),
            (3, 'made_fast_to_shore', 'made_fast', True),
            (4, 'aground', 'aground', True),
        )
    ]
    source = MODEL.replace(b'boolean aground;', b'boolean aground; boolean display_on;')
    return colreg, binding, source


def test_rule23_definition_links_and_coordinator_packet(tmp_path, underway):
    for suffix in ('i', 'ii', 'iii', 'iv'):
        path = RULE.with_name(f'23_a_{suffix}.txt')
        definition, = linked_definitions(path)
        assert definition['source']['reference'] == 'COLREG Rule 3(i)'
        assert definition['text'] not in path.read_text()
    assert linked_definitions(RULE.with_name('23_b.txt')) == []
    assert linked_definitions(RULE.with_name('23_c.txt')) == []
    assert linked_definitions(COLREG_INPUTS / 'Rule23a.txt') == []
    rule29_ii, = linked_definitions(COLREG_INPUTS / 'G1/Rule29/29_a_ii.txt')
    assert rule29_ii['id'] == 'rule_3_i'
    assert definition['text'] == (COLREG_INPUTS / 'Rule23a.txt').read_text().splitlines()[0]

    args = SimpleNamespace(rule_id='Test', colreg=RULE, model=None, jar=None,
                           experiments_dir=tmp_path / 'experiments', full_rerun=False)
    coordinator = pipeline.Coordinator(args)
    coordinator.state = {'usage': pipeline.usage.start()}
    coordinator.work.mkdir(parents=True)
    handoff = coordinator.request('colreg_extraction')
    packet = pipeline.read(handoff['request'])
    assert packet['input']['colreg_input'] == str(RULE)
    assert packet['input']['referenced_definitions'] == [definition]
    assert {path.name for path in coordinator.stage_inputs('colreg_extraction')} == {
        RULE.name, 'links.json', 'rule_3_i.json',
    }
    colreg, _, _ = underway
    coordinator.validate_colreg(colreg)
    colreg['extraction']['definitions'][0]['source']['reference'] = 'Incorrect source'
    with pytest.raises(ValueError, match='differ from the supplied source records'):
        coordinator.validate_colreg(colreg)


def test_complete_definition_is_rendered_as_guard_with_existing_fields(underway):
    colreg, binding, source = underway
    request, model = prepare(colreg, binding, source)
    validate_result(binding, colreg, model, pipeline.schema('semantic-binding.schema.json'))
    result = response(request)
    assert validate_response(result, request, model) == {'stmt02'}
    assert expanded_assertions(result['property_content']) == [
        f'stmt02_vessel_{actor}: !((({actor}.free_of_anchor == true) && '
        f'({actor}.made_fast == false) && ({actor}.aground == false))) || ({actor}.display_on == true);'
        for actor in ('s1', 's2')
    ]
    assert request['refinement_candidates'] == []
    assert result['patches'] == []


def test_missing_definition_component_blocks_the_guard_and_dependent_duty(underway):
    colreg, binding, source = underway
    binding['definition_bindings'].pop()
    binding['status'] = 'partial'
    request, model = prepare(colreg, binding, source)
    validate_result(binding, colreg, model, pipeline.schema('semantic-binding.schema.json'))
    assert request['blocked'] == {
        'stmt01': ['Unresolved shared definition COLREG Rule 3(i): missing grounded components aground'],
        'stmt02': ['Unresolved prerequisite stmt01'],
    }
    assert request['eligible_statements'] == []
    assert request['canonical_supported_property'] == ''
    assert validate_response(response(request), request, model) == set()


def test_another_definition_can_use_a_disjunction(underway):
    colreg, binding, source = underway
    extraction = colreg['extraction']
    extraction['definitions'] = [{
        'id': 'fixture_secured', 'term': 'secured',
        'source': {'reference': 'Synthetic test glossary', 'url': 'https://example.invalid/glossary'},
        'text': 'A vessel is secured if at anchor or made fast to the shore.',
        'combine': 'any',
        'components': [
            {'id': 'at_anchor', 'source_text': 'at anchor', 'required_value': True},
            {'id': 'made_fast_to_shore', 'source_text': 'made fast to the shore', 'required_value': True},
        ],
    }]
    extraction['statements'][0].update(source_text='secured', definition_id='fixture_secured')
    binding['definition_bindings'].pop()
    request, model = prepare(colreg, binding, source)
    assert validate_response(response(request), request, model) == {'stmt02'}
    assert expanded_assertions(request['canonical_supported_property'])[0] == (
        'stmt02_vessel_s1: !(((s1.free_of_anchor == false) || (s1.made_fast == true))) || (s1.display_on == true);'
    )


def test_unresolved_definition_cannot_be_bypassed_with_assumed_scope(underway):
    colreg, binding, source = underway
    binding['definition_bindings'] = []
    binding['status'] = 'partial'
    request, _ = prepare(colreg, binding, source)
    assert 'at_anchor, made_fast_to_shore, aground' in request['blocked']['stmt01'][0]
    colreg['open_assumptions'] = [{'scope_statement_id': 'stmt01', 'source_text': 'underway',
                                  'reason': 'Assume it applies'}]
    with pytest.raises(ValueError, match='Applicability assumption'):
        prepare(colreg, binding, source)


@pytest.mark.parametrize('change, message', [
    ({'variable': 'invented'}, 'Unknown shared definition model field'),
    ({'variable': 'length'}, 'requires a scalar Boolean field'),
    ({'component_id': 'engine_running'}, 'Unknown shared definition component binding'),
    ({'evidence': '/reactive_classes/0/state_variables/3'}, 'evidence for the selected field'),
])
def test_invalid_definition_component_evidence_is_rejected(underway, change, message):
    colreg, binding, source = underway
    _, model = prepare(colreg, binding, source)
    binding['definition_bindings'][0].update(change)
    with pytest.raises(ValueError, match=message):
        definition_groundings(binding, colreg, model)


def test_extraction_requires_linked_definition_context(underway):
    colreg, _, _ = underway
    scope, duty = colreg['extraction']['statements']
    duty['applies_when'] = []
    with pytest.raises(ValueError, match='does not govern an operative statement'):
        validate_extraction(colreg)
    duty['applies_when'] = ['stmt01']
    scope['definition_id'] = 'unknown'
    with pytest.raises(ValueError, match='Unknown shared definition dependency'):
        validate_extraction(colreg)
    scope.update(definition_id='rule_3_i', role='obligation')
    with pytest.raises(ValueError, match='Dependency must be scope or condition'):
        validate_extraction(colreg)
