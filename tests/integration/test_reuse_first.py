"""Reuse decisions at the binding, refinement, and synthesis boundaries."""
from copy import deepcopy

import pytest

from scripts.binding import semantic_binding as binding
from scripts.synthesis import observation_refinement as observations
from scripts.synthesis.synthesis import prepare
from tests.synthesis.test_synthesis import SOURCE, fixture


def inputs(*, field='length', annotated=False):
    colreg, result = fixture()
    colreg['extraction']['statements'][0].update(unit='metres', concept='vessel_length')
    record = result['bindings'][1]
    record.update(concept='vessel_length', match_type='semantic')
    record['target']['variable'] = field
    record['evidence'] = [
        {'input': 'colreg', 'pointer': '/extraction/statements/0'},
        {'input': 'rebeca', 'pointer': '/reactive_classes/0/state_variables/0'},
    ]
    result['bindings'][0]['match_type'] = 'semantic'
    result['bindings'][2]['evidence'] = [
        {'input': 'colreg', 'pointer': '/extraction/statements/1'},
        {'input': 'rebeca', 'pointer': '/reactive_classes/0/state_variables/1'},
    ]
    source = SOURCE.replace(b'int length;', f'\nint {field};\n'.encode())
    source = source.replace(b'length = l;', f'{field} = l;'.encode())
    if annotated:
        source = source.replace(f'int {field};'.encode(), f'int {field}; // @unit cm; quantity: vessel_length\n'.encode())
    return colreg, result, source


def validate(result, colreg, source):
    binding.validate_result(result, colreg, observations.refined_inventory(source),
                            binding.read_json(binding.ROOT / 'schemas/semantic-binding.schema.json'),
                            require_reuse_review=True)


def unbind(result, *, field=None, disposition='same_quantity'):
    row = result['bindings'].pop(1)
    result.update(status='partial', unresolved_concepts=[
        {k: row[k] for k in ('kind', 'entity', 'concept', 'statement_ids', 'reason')}
    ])
    candidates = [] if field is None else [{
        'field': field, 'disposition': disposition,
        'evidence': '/reactive_classes/0/state_variables/0',
        'reason': 'The existing declaration and constructor supply a geometry measurement.',
    }]
    result['reuse_reviews'] = [dict(statement_id='stmt01', entity='vessel',
                                    summary='Reviewed the vessel geometry fields.', candidates=candidates)]


def try_input(colreg, result, source):
    inventory = observations.refined_inventory(source)
    request = observations.prepare(colreg, result, inventory, source)
    proposal = dict(target='stmt01', variable='input_length', type='double',
                    source_pointer=request['targets']['stmt01']['source_pointer'],
                    justification='Collect the external length observation.')
    return observations.apply_response(request, dict(independent=[proposal], proposals=[], unresolved=[]),
                                       source, inventory)


@pytest.mark.parametrize('field', ['length', 'hull_extent'])
def test_reuse_and_supported_conversion_without_refinement(field):
    colreg, result, source = inputs(field=field, annotated=True)
    validate(result, colreg, source)
    request, _ = prepare(colreg, result, source)
    assert f's1.{field} >= 5000' in request['canonical_supported_property']
    assert observations.prepare(colreg, result, observations.refined_inventory(source), source)['targets'] == {}
    unbind(result, field=field)
    with pytest.raises(ValueError, match='Reuse supported quantity'):
        validate(result, colreg, source)


def test_unknown_units_block_new_measurement_but_allow_labeled_symbolic_binding():
    colreg, result, source = inputs()
    validate(result, colreg, source)
    request, _ = prepare(colreg, result, source)
    assert request['unit_assessments'][0]['compatibility'] == 'unknown'
    assert request['unit_assessments'][0]['conversion'] is None
    unbind(result, field='length')
    with pytest.raises(ValueError, match='record its unknown-unit limitation'):
        validate(result, colreg, source)
    # A legacy review is readable, but even a supplemental review cannot
    # approve a duplicate of a known quantity.
    refined, report = try_input(colreg, result, source)
    assert refined == source and not report['accepted']
    assert 'Model unit is not established' in report['unresolved']['stmt01']


def test_missing_review_and_omitted_candidate_are_rejected():
    colreg, result, source = inputs()
    unbind(result)
    legacy = deepcopy(result)
    del legacy['reuse_reviews']
    with pytest.raises(ValueError, match='Missing reuse review'):
        validate(legacy, colreg, source)
    assert not try_input(colreg, legacy, source)[1]['accepted']
    with pytest.raises(ValueError, match='omits plausible fields: length'):
        validate(result, colreg, source)


def test_audited_different_quantity_allows_independent_observation():
    colreg, result, source = inputs()
    # Synthetic existing field measures another object, despite lexical overlap.
    source = source.replace(b'int length;', b'int length; // @unit cm; quantity: cargo_length\n')
    unbind(result, field='length', disposition='different_semantics')
    candidate = result['reuse_reviews'][0]['candidates'][0]
    candidate.update(evidence='/reactive_classes/0/state_variables/0/unit_evidence',
                     reason='The declaration explicitly identifies the length as cargo length.')
    validate(result, colreg, source)
    refined, report = try_input(colreg, result, source)
    assert b'double input_length;' in refined
    assert report['accepted'][0]['requirement']['reuse_review'] == result['reuse_reviews'][0]
    candidate['evidence'] = '/reactive_classes/0/state_variables/1'
    with pytest.raises(ValueError, match='cite its field'):
        validate(result, colreg, source)


def test_uncertain_semantic_equivalence_blocks_external_observation():
    colreg, result, source = inputs(field='hull_extent')
    unbind(result, field='hull_extent', disposition='inconclusive')
    validate(result, colreg, source)
    assert 'Semantic reuse remains unresolved for hull_extent' in try_input(
        colreg, result, source)[1]['unresolved']['stmt01']



def test_confirmed_equivalent_cannot_be_sent_to_refinement():
    colreg, result, source = inputs(field='hull_extent')
    unbind(result, field='hull_extent', disposition='confirmed_equivalent')
    with pytest.raises(ValueError, match='Reuse confirmed equivalent field hull_extent'):
        validate(result, colreg, source)
    with pytest.raises(ValueError, match='Reuse confirmed equivalent field hull_extent'):
        try_input(colreg, result, source)


def test_declared_quantity_cannot_be_reclassified_as_inconclusive():
    colreg, result, source = inputs(annotated=True)
    unbind(result, field='length', disposition='inconclusive')
    with pytest.raises(ValueError, match='declares the required quantity'):
        validate(result, colreg, source)
