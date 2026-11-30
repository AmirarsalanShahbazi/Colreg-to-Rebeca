from fractions import Fraction
import operator

import pytest

from scripts.binding.units import assess
from scripts.extraction.rebeca_extractor import parse_model


def assessment(source, model_unit, value=1, op='>=', datatype='int', quantity=None):
    statement = {'id': 'stmt01', 'concept': 'vessel_length', 'unit': source,
                 'operator': op, 'value': value}
    field = {'type': datatype}
    if model_unit is not None:
        field['unit_evidence'] = {'line': 4, 'quote': '// fixture evidence',
                                  'unit': model_unit, 'quantity': quantity}
    return assess(statement, 'vessel', {'class': 'Ship', 'variable': 'length'}, field)


def test_explicit_model_unit_is_extracted_with_source_anchor():
    source = '''reactiveclass Ship(5) {
    statevars {
        int length; // @unit cm; quantity: vessel_length
        int height; // dimensions near 100 metres
        int beam, draft; // unit: metres
        int velocity; // unit: knots
    }
    Ship() { length = 60; }
}
main { Ship s():(); }
'''
    fields = {f['name']: f for f in parse_model(source, 'fixture')['reactive_classes'][0]['state_variables']}
    assert fields['length']['unit_evidence'] == {
        'line': 3, 'quote': '// @unit cm; quantity: vessel_length', 'unit': 'cm', 'quantity': 'vessel_length',
    }
    assert fields['velocity']['unit_evidence']['unit'] == 'knots'
    assert all('unit_evidence' not in fields[name] for name in ('height', 'beam', 'draft'))


def test_matching_units_keep_the_operator_and_value():
    record = assessment('metres', 'm', 50, '>')
    assert record['compatibility'] == 'matching'
    assert record['comparison'] == {'operator': '>', 'literal': '50'}
    assert record['conversion'] is None
    assert record['uncertainty'] == []


@pytest.mark.parametrize('symbol,implementation', [('>=', operator.ge), ('>', operator.gt),
                                                     ('<=', operator.le), ('<', operator.lt)])
@pytest.mark.parametrize('threshold', [1.5, -1.5, 2, -2])
def test_converted_thresholds_preserve_discrete_boundaries(symbol, implementation, threshold):
    record = assessment('cm', 'm', threshold, symbol)
    boundary = Fraction(str(threshold)) / 100
    assert record['compatibility'] == 'convertible'
    assert record['conversion']['factor'] == '1/100'
    assert Fraction(record['conversion']['exact_threshold']) == boundary
    assert record['comparison']['operator'] == symbol
    assert all(implementation(i, boundary) == implementation(i, int(record['comparison']['literal']))
               for i in range(-2, 3))


def test_exact_conversions_and_nonrepresentable_boundaries():
    assert assessment('nmi', 'm', 6)['comparison']['literal'] == '11112'
    assert assessment('m', 'km', 125, '==', 'double')['comparison']['literal'] == '0.125'
    for op in ('==', '!='):
        record = assessment('cm', 'm', 50, op)
        assert record['comparison'] is None
        assert 'Nonintegral' in record['uncertainty'][0]
    record = assessment('cm', 'm', 10, '>=', 'float')
    assert record['comparison'] is None
    assert 'cannot be represented exactly' in record['uncertainty'][0]


@pytest.mark.parametrize('source,model_unit', [('m', None), ('miles', 'nmi'), (None, 'm')])
def test_unsupported_unit_evidence_never_becomes_a_conversion(source, model_unit):
    record = assessment(source, model_unit, 50)
    assert record['compatibility'] == 'unknown'
    assert record['conversion'] is None
    assert record['comparison'] == {'operator': '>=', 'literal': '50'}
    assert 'symbolic interpretation' in record['uncertainty'][-1]


def test_incompatible_dimension_and_incompatible_explicit_quantity_are_rejected():
    for unit, quantity in [('knots', None), ('m', 'visibility_range')]:
        record = assessment('m', unit, quantity=quantity)
        assert record['compatibility'] == 'incompatible'
        assert record['comparison'] is None
        assert record['uncertainty']
