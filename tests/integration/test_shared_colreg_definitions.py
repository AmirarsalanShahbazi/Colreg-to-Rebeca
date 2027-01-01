"""Exercise shared definitions with authored fixtures and no specialist calls."""
import csv
import json
import string
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from scripts.binding.semantic_binding import definition_groundings, validate_result
from scripts.coordinator import pipeline
from scripts.extraction.colreg_contract import validate_extraction
from scripts.extraction import shared_definitions
from scripts.extraction.shared_definitions import COLREG_INPUTS, DIRECTORY, LINKS, linked_definitions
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
        RULE.name, 'links.json', 'rule_3_b.json', 'rule_3_i.json', 'rule_21_a.json',
    }
    colreg, _, _ = underway
    coordinator.validate_colreg(colreg)
    colreg['extraction']['definitions'][0]['source']['reference'] = 'Incorrect source'
    with pytest.raises(ValueError, match='differ from the supplied source records'):
        coordinator.validate_colreg(colreg)


def test_definition_catalog_and_benchmark_links():
    schema = pipeline.schema('colreg-extractor.schema.json')
    validators = {
        name: Draft202012Validator({'$defs': schema['$defs'], '$ref': f'#/$defs/{name}'})
        for name in ('legalDefinition', 'sharedDefinition')
    }
    expected = {
        f'rule_{rule}_{letter}': (f'COLREG 1972, Rule {rule}({letter})', scope)
        for rule, count, scope in ((3, 13, 'general'), (21, 6, 'part_c'), (32, 3, 'part_d'))
        for letter in string.ascii_lowercase[:count]
    }
    expected['annex_i_section_1'] = ('COLREG 1972, Annex I, Section 1', 'annex_i')
    expected['rule_3_i'] = ('COLREG Rule 3(i)', 'general')
    records = {path.stem: json.loads(path.read_text(encoding='utf-8'))
               for path in DIRECTORY.glob('*.json') if path != LINKS}
    assert records.keys() == expected.keys()
    for key, record in records.items():
        assert record['id'] == key
        validators['sharedDefinition' if key == 'rule_3_i' else 'legalDefinition'].validate(record)
        assert (record['source']['reference'], record.get('scope', 'general')) == expected[key]
    subparagraphs = records['rule_3_g']['text'].split('\n\n')[2:]
    assert [part.split()[0] for part in subparagraphs] == [
        '(i)', '(ii)', '(iii)', '(iv)', '(v)', '(vi)',
    ]

    benchmark_paths = set()
    for manifest in COLREG_INPUTS.glob('G*/manifest.csv'):
        with manifest.open(encoding='utf-8', newline='') as stream:
            benchmark_paths.update(f"{manifest.parent.name}/{row['Relative File Path']}"
                                   for row in csv.DictReader(stream))
    links = json.loads(LINKS.read_text(encoding='utf-8'))
    assert links.keys() <= benchmark_paths
    assert {key for values in links.values() for key in values} == expected.keys()
    for clause, values in links.items():
        path = COLREG_INPUTS / clause
        assert path.is_file()
        assert len(values) == len(set(values))
        assert linked_definitions(path, include_text_only=True) == [records[key] for key in values]
        assert linked_definitions(path) == [records[key] for key in values if key == 'rule_3_i']


@pytest.mark.parametrize(('clause', 'expected'), [
    ('G3/Rule13/13_b.txt', {'rule_3_a'}),
    ('G1/Rule23/23_a_i.txt', {'rule_3_a', 'rule_21_a'}),
    ('G1/Rule33/33_a.txt', {'rule_3_a', 'rule_32_a'}),
    ('G2/Rule20/20_e.txt', {'rule_3_a', 'rule_21_a', 'annex_i_section_1'}),
    ('G1/Rule22/22_a.txt', {'rule_3_a', 'rule_21_a'}),
])
def test_scope_filters_even_incorrect_catalog_links(tmp_path, monkeypatch, clause, expected):
    links = tmp_path / 'links.json'
    links.write_text(json.dumps({
        clause: ['rule_3_a', 'rule_21_a', 'rule_32_a', 'annex_i_section_1'],
    }), encoding='utf-8')
    monkeypatch.setattr(shared_definitions, 'LINKS', links)
    result = linked_definitions(COLREG_INPUTS / clause, include_text_only=True)
    assert {record['id'] for record in result} == expected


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
