"""Structured requirements through the ordinary artifact contracts, without specialists."""
import copy
from itertools import product

import pytest

from scripts.binding import semantic_binding as binding
from scripts.extraction.colreg_contract import validate_extraction
from scripts.synthesis import observation_refinement as refinement
from scripts.synthesis.synthesis import prepare, validate_response
from tests.fixtures import mock_reuse_reviews
from tests.synthesis.test_synthesis import SOURCE, expanded_assertions, fixture, response


def compound_fixture():
    colreg, result = fixture()
    scope, parent = colreg['extraction']['statements']
    parent.update(
        source_text='a and b for pair, or c and d for shape',
        concept='display', operator=None, value=None,
        expression={'op': 'any', 'children': [
            {'op': 'all', 'children': ['stmt03', 'stmt04']},
            {'op': 'all', 'children': ['stmt05', 'stmt06']},
        ]},
        objects={'pair': 'pair', 'shape': 'shape'},
    )
    template = result['bindings'].pop()
    result['bindings'][0]['match_type'] = 'semantic'
    result['bindings'][0]['statement_ids'].extend(f'stmt0{i}' for i in range(3, 7))
    source = SOURCE.replace(b'int range;', b'int range; boolean a; boolean b; boolean c; boolean d;')
    for index, variable in enumerate('abcd'):
        sid = f'stmt0{index + 3}'
        role = 'pair' if index < 2 else 'shape'
        colreg['extraction']['statements'].append(dict(
            scope, id=sid, role='condition', concept=variable, source_text=variable,
            predicate=f'Observe {variable} on {role}', operator=None, value=None,
            object_roles=[role],
        ))
        result['bindings'].append(dict(
            template, concept=variable, statement_ids=[sid],
            target=dict(template['target'], variable=variable),
            object_slots={role: role},
            boolean_predicates=[{'statement_id': sid, 'value': True}],
            evidence=[
                {'input': 'colreg', 'pointer': f'/extraction/statements/{index + 2}'},
                {'input': 'rebeca', 'pointer': f'/reactive_classes/0/state_variables/{index + 2}'},
            ],
        ))
    result['bindings'][1]['evidence'][0]['pointer'] = '/extraction/statements/0'
    result["bindings"][1]["evidence"][1]["pointer"] = "/reactive_classes/0/state_variables/0"
    return colreg, result, source


def test_conjunctions_and_alternatives_are_rendered_and_validated():
    request, model = prepare(*compound_fixture())
    assert request['eligible_statements'] == ['stmt02']
    assertions = expanded_assertions(request['canonical_supported_property'])
    for actor, line in zip(('s1', 's2'), assertions, strict=True):
        assert line == (
            f'stmt02_vessel_{actor}: !(({actor}.length >= 50)) || '
            f'((({actor}.a == true) && ({actor}.b == true)) || '
            f'(({actor}.c == true) && ({actor}.d == true)));'
        )
    expr = assertions[0].split(' || ', 1)[1].rstrip(';')
    for values in product((False, True), repeat=4):
        a, b, c, d = values
        rendered = expr.replace('&&', 'and').replace('||', 'or').replace('true', 'True')
        for field, value in zip('abcd', values, strict=True):
            rendered = rendered.replace(f's1.{field}', str(value))
        assert eval(rendered, {'__builtins__': {}}) == ((a and b) or (c and d))
    result = response(request)
    for row in result['requirements'][2:]:
        row['disposition'] = 'context'
    assert validate_response(result, request, model) == {'stmt02'}
    result['requirements'][2]['disposition'] = 'unresolved'
    with pytest.raises(ValueError, match='every leaf'):
        validate_response(result, request, model)


def unbind(mapping, index):
    row = mapping['bindings'].pop(index)
    mapping['status'] = 'partial'
    mapping['unresolved_concepts'].append({
        k: row[k] for k in ('kind', 'entity', 'concept', 'statement_ids', 'reason')
    })
    return row


def test_unresolved_branch_blocks_even_when_other_branch_is_complete():
    colreg, mapping, source = compound_fixture()
    unbind(mapping, -1)
    request, _ = prepare(colreg, mapping, source)
    assert request['eligible_statements'] == []
    assert request['canonical_supported_property'] == ''
    assert 'Unresolved compound leaf stmt06' in request['blocked']['stmt02'][0]


@pytest.mark.parametrize('slots', [{}, {'pair': 'different'}, {'pair': 'shape'}])
def test_object_roles_cannot_be_omitted_changed_or_aliased(slots):
    colreg, mapping, source = compound_fixture()
    if slots:
        mapping['bindings'][3]['object_slots'] = slots
    else:
        del mapping['bindings'][3]['object_slots']
    with pytest.raises(ValueError, match='slot'):
        prepare(colreg, mapping, source)


def test_boolean_cannot_replace_multiple_leaves():
    colreg, mapping, source = compound_fixture()
    rows = mapping['bindings']
    rows[3]['target']['variable'] = 'a'
    rows[3]['match_type'] = 'semantic'
    rows[3]['evidence'][1] = rows[2]['evidence'][1]
    with pytest.raises(ValueError, match='multiple leaves'):
        prepare(colreg, mapping, source)


def test_refinement_targets_leaves_and_retains_slot_on_rebinding():
    colreg, mapping, source = compound_fixture()
    row = unbind(mapping, 3)
    inventory = refinement.refined_inventory(source)
    reviewed = mock_reuse_reviews(mapping, colreg, inventory)
    candidate = reviewed['reuse_reviews'][0]['candidates'][0]
    candidate.update(disposition='inconclusive', reason='The declaration names b but does not specify its meaning.')
    request = refinement.prepare(colreg, reviewed, inventory, source)
    assert list(request['targets']) == ['stmt04']
    target = request['targets']['stmt04']
    assert target['object_slots'] == {'pair': 'pair'}
    observation = {
        'target': 'stmt04', 'variable': 'input_b', 'type': 'boolean',
        'source_pointer': target['source_pointer'], 'justification': 'Observe b on the same pair as a.',
    }
    answer = {'independent': [observation], 'proposals': [], 'unresolved': []}
    _, rejected = refinement.apply_response(request, answer, source, inventory)
    assert 'Semantic reuse remains unresolved for b' in rejected['unresolved']['stmt04']
    assert not rejected['accepted']
    semantic = {
        'candidates': [{'field': 'b', 'evidence': candidate['evidence'],
                        'model_fact': 'An actor-local Boolean records b without identifying the observed object.',
                        'observation_gap': 'No code establishes whether b observes the same pair as a.'}],
        'verification_requirement': 'Observe b directly on the same displayed pair as a in each sampled state.',
    }
    observation['semantic_review'] = semantic
    for change, error in [
        ({'evidence': '/reactive_classes/0/state_variables/0'}, 'must cite every'),
        ({'observation_gap': candidate['reason']}, 'distinct observation missing'),
    ]:
        invalid = copy.deepcopy(answer)
        invalid['independent'][0]['semantic_review']['candidates'][0].update(change)
        _, report = refinement.apply_response(request, invalid, source, inventory)
        assert error in report['unresolved']['stmt04']
    invalid = copy.deepcopy(answer)
    invalid['independent'][0]['semantic_review']['verification_requirement'] = ' '
    _, report = refinement.apply_response(request, invalid, source, inventory)
    assert 'requires a Verification requirement' in report['unresolved']['stmt04']

    aggregate = copy.deepcopy(answer)
    aggregate['independent'][0]['target'] = 'stmt02'
    with pytest.raises(ValueError, match='each requested target'):
        refinement.apply_response(request, aggregate, source, inventory)

    refined, report = refinement.apply_response(request, answer, source, inventory)
    model = refinement.refined_inventory(refined)
    fields = model['reactive_classes'][0]['state_variables']
    index = next(i for i, field in enumerate(fields) if field['name'] == 'input_b')
    row['target']['variable'] = 'input_b'
    row['match_type'] = 'semantic'
    row['evidence'][1]['pointer'] = f'/reactive_classes/0/state_variables/{index}'
    mapping.update(status='ok', unresolved_concepts=[])
    mapping['bindings'].append(row)
    binding.validate_result(mapping, colreg, model, binding.read_json(
        binding.ROOT / 'schemas/semantic-binding.schema.json'))
    synthesis, _ = prepare(colreg, mapping, refined, observation_report=report)
    assert synthesis['eligible_statements'] == ['stmt02']
    assert 's1.input_b == true' in synthesis['canonical_supported_property']
    assert report['verification_inputs'][0]['semantic_review'] == semantic
    assert any('Equivalence to b remains unresolved' in note
               for note in synthesis['semantic_uncertainties']['stmt02'])
    row['object_slots'] = {'pair': 'different'}
    with pytest.raises(ValueError, match='outside its validated meaning'):
        refinement.validate_rebinding(mapping, report)


def test_leaf_needs_exact_parent_quote_and_matching_actor():
    colreg, _, _ = compound_fixture()
    validate_extraction(colreg)
    colreg['extraction']['statements'][2]['source_text'] = 'invented evidence'
    with pytest.raises(ValueError, match='source-grounded'):
        validate_extraction(colreg)


def test_compound_condition_remains_an_alternative_guard():
    colreg, mapping, source = compound_fixture()
    scope, condition, *_ = colreg['extraction']['statements']
    condition.update(role='condition', applies_when=[])
    scope.update(role='obligation', applies_when=['stmt02'])
    request, model = prepare(colreg, mapping, source)
    assert request['eligible_statements'] == ['stmt01']
    assert ') || ((' in expanded_assertions(request['canonical_supported_property'])[0]
    result = response(request)
    for row in result['requirements'][1:]:
        row['disposition'] = 'context'
    assert validate_response(result, request, model) == {'stmt01'}
    unbind(mapping, -1)
    blocked, _ = prepare(colreg, mapping, source)
    assert blocked['blocked']['stmt01'] == ['Unresolved prerequisite stmt02']


def test_prohibition_negates_the_whole_expression():
    colreg, mapping, source = compound_fixture()
    colreg['extraction']['statements'][1]['role'] = 'prohibition'
    request, _ = prepare(colreg, mapping, source)
    line = expanded_assertions(request['canonical_supported_property'])[0]
    assert line.endswith('|| !(((s1.a == true) && (s1.b == true)) || ((s1.c == true) && (s1.d == true)));')
