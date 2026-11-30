"""Assess scalar unit compatibility using source evidence and exact ratios."""
from decimal import Decimal
from fractions import Fraction
import math
import re
import struct


def normalized(text):
    return ' '.join(re.sub(r'[_-]', ' ', text.casefold()).split())


# Scale of each unit in its quantity's base unit. A bare "mile" is ambiguous.
_UNITS = {}


def _register(dimension, name, scale, *aliases):
    for unit in (name, *aliases):
        _UNITS[normalized(unit)] = (dimension, name, Fraction(scale))


_register('length', 'm', 1, 'metre', 'metres', 'meter', 'meters')
_register('length', 'cm', '1/100', 'centimetre', 'centimetres', 'centimeter', 'centimeters')
_register('length', 'mm', '1/1000', 'millimetre', 'millimetres', 'millimeter', 'millimeters')
_register('length', 'km', 1000, 'kilometre', 'kilometres', 'kilometer', 'kilometers')
_register('length', 'nmi', 1852, 'nautical mile', 'nautical miles')
_register('length', 'statute mile', '201168/125', 'statute miles')
_register('time', 's', 1, 'second', 'seconds')
_register('time', 'ms', '1/1000', 'millisecond', 'milliseconds')
_register('time', 'min', 60, 'minute', 'minutes')
_register('time', 'h', 3600, 'hour', 'hours')
_register('speed', 'm/s', 1, 'metres per second', 'meters per second')
_register('speed', 'km/h', '5/18', 'kilometres per hour', 'kilometers per hour')
_register('speed', 'kn', '463/900', 'kt', 'knot', 'knots')
_register('angle', 'deg', 1, 'degree', 'degrees', '°')
_register('dimensionless', '1', 1, 'unitless', 'dimensionless')

INTEGER = {'byte', 'short', 'int', 'long'}
NUMERIC = INTEGER | {'float', 'double'}
OPERATORS = {'>=', '>', '<=', '<', '==', '!='}


def evidence_from_line(line, number, field):
    """Recognize an explicit unit annotation on a single declarator."""
    declaration = re.fullmatch(
        r'\s*\w+\s+' + re.escape(field) + r'\s*(?:=\s*[^;,"]+)?;\s*'
        r'(?P<quote>//\s*(?:@unit\s+|unit:\s*)(?P<unit>[^;]+?)'
        r'(?:;\s*quantity:\s*(?P<quantity>[\w -]+?))?)\s*', line, re.I,
    )
    if declaration is not None:
        return {'line': number, 'quote': declaration['quote'], 'unit': declaration['unit'],
                'quantity': declaration['quantity']}
    return None


def numeric_statement(statement):
    return type(statement['value']) in (int, float) and statement['operator'] in OPERATORS


def literal(value):
    if type(value) is bool:
        return str(value).lower()
    if type(value) is int:
        return str(value)
    # RMC's grammar expects a decimal point, with no exponential notation.
    decimal = format(Decimal(str(value)), 'f')
    return decimal if '.' in decimal else decimal + '.0'


def _comparison(value, op, datatype):
    """Use the same operator on the target domain, with an exact cutoff."""
    if datatype in INTEGER:
        if value.denominator != 1 and op in {'==', '!='}:
            raise ValueError('Nonintegral threshold makes equality impossible or inequality tautological')
        integer = math.ceil(value) if op in {'>=', '<'} else math.floor(value)
        # Rebeca integer tokens must first fit the compiler's signed int parser.
        if not -2147483647 <= integer <= 2147483647:
            raise ValueError('Threshold is outside the supported Rebeca integer literal range')
        return str(integer), ('exact integer' if value.denominator == 1 else
                              'ceiling for >= or <; floor for > or <= on integer state')
    try:
        candidate = float(value)
        if datatype == 'float':
            candidate = struct.unpack('!f', struct.pack('!f', candidate))[0]
    except (OverflowError, struct.error) as exc:
        raise ValueError('Threshold exceeds the supported floating-point range') from exc
    if not math.isfinite(candidate) or Fraction(candidate) != value:
        raise ValueError('Threshold cannot be represented exactly in the model floating-point type')
    return literal(candidate), 'exactly representable in the model floating-point type'


def assess(statement, entity, target, field):
    """Return an auditable decision. Unknown units permit a symbolic check only."""
    regulatory = statement['unit']
    evidence = field.get('unit_evidence')
    declared = evidence['unit'] if evidence else None
    source_unit = _UNITS.get(normalized(regulatory)) if regulatory else None
    model_unit = _UNITS.get(normalized(declared)) if declared else None
    comparison = {'operator': statement['operator'], 'literal': literal(statement['value'])}
    result = {
        'statement_id': statement['id'], 'entity': entity,
        'regulatory_quantity': statement['concept'], 'regulatory_unit': regulatory,
        'regulatory_unit_normalized': source_unit[1] if source_unit else None,
        'regulatory_value': statement['value'],
        'model_class': target['class'], 'model_field': target['variable'],
        'model_quantity': (evidence and evidence['quantity']) or target['variable'],
        'model_unit': declared, 'model_unit_normalized': model_unit[1] if model_unit else None,
        'model_unit_evidence': evidence, 'model_type': field['type'],
        'compatibility': 'unknown', 'conversion': None, 'uncertainty': [],
        'comparison': comparison,
    }
    if (evidence and evidence['quantity'] and
            normalized(evidence['quantity']) != normalized(statement['concept'])):
        result.update(compatibility='incompatible', comparison=None,
                      uncertainty=['Explicit model quantity differs from the regulatory concept'])
    elif source_unit and model_unit and source_unit[0] != model_unit[0]:
        result.update(compatibility='incompatible', comparison=None,
                      uncertainty=['Regulatory and model units measure different dimensions'])
    elif not (source_unit and model_unit):
        if not source_unit:
            result['uncertainty'].append('Regulatory unit is unspecified or not unambiguously recognized')
        if not model_unit:
            result['uncertainty'].append('Model unit is not established by supported source evidence')
        if regulatory is not None or declared is not None:
            result['uncertainty'].append('Unconverted source threshold is used for symbolic interpretation only')
        # Even the symbolic proposition must have a well-defined cutoff on the model domain.
        try:
            comparison['literal'], result['discretization'] = _comparison(
                Fraction(str(statement['value'])), comparison['operator'], field['type'])
        except ValueError as exc:
            result.update(comparison=None, uncertainty=[*result['uncertainty'], str(exc)])
    else:
        ratio = source_unit[2] / model_unit[2]
        exact = Fraction(str(statement['value'])) * ratio
        result['compatibility'] = 'matching' if ratio == 1 else 'convertible'
        if ratio != 1:
            result['conversion'] = {'formula': 'model threshold = regulatory threshold × factor',
                                    'factor': str(ratio), 'exact_threshold': str(exact),
                                    'basis': f'Exact definitions of {source_unit[1]} and {model_unit[1]}'}
        try:
            comparison['literal'], discretization = _comparison(exact, comparison['operator'], field['type'])
        except ValueError as exc:
            result.update(comparison=None, uncertainty=[str(exc)])
        else:
            result['discretization'] = discretization
    return result


def binding_assessments(bindings, colreg, model):
    """Recompute decisions from the exact extraction and field inventory."""
    statements = {s['id']: s for s in colreg['extraction']['statements'] if numeric_statement(s)}
    fields = {(c['name'], f['name']): f for c in model['reactive_classes'] for f in c['state_variables']}
    assessments = []
    for binding in bindings:
        if binding['kind'] != 'concept':
            continue
        target = binding['target']
        field = fields[target['class'], target['variable']]
        for sid in binding['statement_ids']:
            if sid in statements:
                assessments.append(assess(statements[sid], binding['entity'], target, field))
    return sorted(assessments, key=lambda row: (row['statement_id'], row['entity']))
