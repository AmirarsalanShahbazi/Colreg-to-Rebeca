import re

import pytest

from scripts.synthesis.atomic_property import AtomicPredicates
from scripts.synthesis.synthesis import prepare, validate_response
from tests.synthesis.test_refinement import timing_corrected_jar
from tests.synthesis.test_synthesis import SOURCE, expanded_assertions, fixture, response
from verification.run_rmc import run_rmc_detailed


def test_atomic_reuse_expression_completeness_and_logical_equivalence():
    colreg, binding = fixture()
    scope, obligation = colreg['extraction']['statements']
    colreg['extraction']['statements'] += [
        {**scope, 'id': 'stmt03'}, {**obligation, 'id': 'stmt04', 'applies_when': ['stmt01', 'stmt03']},
        {**obligation, 'id': 'stmt05', 'role': 'prohibition', 'operator': '<', 'value': 2},
    ]
    binding['bindings'][0]['statement_ids'] += ['stmt03', 'stmt04', 'stmt05']
    binding['bindings'][1]['statement_ids'] += ['stmt03']
    binding['bindings'][2]['statement_ids'] += ['stmt04', 'stmt05']
    request, model = prepare(colreg, binding, SOURCE)
    result = response(request)
    assert validate_response(result, request, model) == {'stmt02', 'stmt04', 'stmt05'}
    prop = result['property_content']
    definitions = dict(re.findall(r'^    (ap_\w+) = (\(.+\));$', prop, re.M))
    assert len(definitions) == 6
    assert len(set(definitions.values())) == len(definitions)
    assert all('&&' not in definition and '||' not in definition for definition in definitions.values())
    assert set(definitions) == set(re.findall(r'\bap_\w+\b', prop.split('Assertion {')[1]))
    assert expanded_assertions(prop) == [
        f'stmt{number}_vessel_{actor}: !(({actor}.length >= 50)) || {negation}({actor}.range {comparison});'
        for number, negation, comparison in [('02', '', '>= 6'), ('04', '', '>= 6'), ('05', '!', '< 2')]
        for actor in ['s1', 's2']
    ]


def test_atom_names_are_collision_free_even_for_overlapping_identifiers():
    atoms = AtomicPredicates()
    name = atoms.name('s', 'ship_length', '>=', '3')
    assert atoms.name('s', 'ship_length', '>=', '3.0') == name
    distinct = [name, atoms.name('s_ship', 'length', '>=', '3'),
                atoms.name('s', 'ship_length', '<', '3'), atoms.name('s', 'ship_length', '<', '4')]
    assert len(set(distinct)) == 4
    assert all(re.fullmatch(r'[a-zA-Z_]\w*', value) for value in distinct)


ANNOTATED = SOURCE.replace(b'int length; int range;', b'\nint length; // unit: cm\nint range; // unit: metres\n')


def test_conversion_reaches_the_planner_and_incompatible_guard_blocks_dependents():
    colreg, binding = fixture()
    scope, obligation = colreg['extraction']['statements']
    scope.update(value=0.5, unit='metres')
    obligation.update(value=1, unit='m')
    request, model = prepare(colreg, binding, ANNOTATED)
    assert request['semantic_uncertainties'] == {}
    assert expanded_assertions(request['canonical_supported_property']) == [
        f'stmt02_vessel_{actor}: !(({actor}.length >= 50)) || ({actor}.range >= 1);'
        for actor in ('s1', 's2')
    ]
    assert validate_response(response(request), request, model) == {'stmt02'}
    request, _ = prepare(colreg, binding, ANNOTATED.replace(b'unit: cm', b'unit: knots'))
    assert 'Regulatory and model units measure different dimensions' in request['blocked']['stmt01']
    assert request['blocked']['stmt02'] == ['Unresolved prerequisite stmt01']
    assert not request['canonical_supported_property']


@pytest.mark.requires_rmc
def test_rmc_checks_atomic_property_with_converted_guard(tmp_path, timing_corrected_jar):
    colreg, binding = fixture()
    colreg['extraction']['statements'][0].update(value=0.5, unit='metres')
    colreg['extraction']['statements'][1].update(value=1, unit='m')
    source = ANNOTATED.replace(b'Ship(int l) {', b'Ship(int l) { self.tick() after(1);')
    source = source.replace(b'Ship s1():(12)', b'Ship s1():(50)')
    request, model = prepare(colreg, binding, source)
    result = response(request)
    validate_response(result, request, model)
    model_path, prop = tmp_path / 'fixture.rebeca', tmp_path / 'fixture.property'
    model_path.write_bytes(source)
    prop.write_text(result['property_content'])
    build = tmp_path / 'rmc'
    outcome = run_rmc_detailed(timing_corrected_jar, str(model_path), str(prop), str(build),
                               run_model_outcome=True)
    assert outcome['cpp_compile_ok']
    assert outcome['verification_outcome'] == 'satisfied'
    analyzer = (build / 'TimedModelChecker.cpp').read_text()
    assert '_propAssert_stmt02_vessel_s1 ();' in analyzer
    assert '_propAssert_stmt02_vessel_s2 ();' in analyzer
