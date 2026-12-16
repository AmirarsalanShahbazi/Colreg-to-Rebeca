"""Exercise derived state without relying on any maritime interpretation."""
import json
from xml.etree import ElementTree

import jsonschema
import pytest

from scripts.binding.semantic_binding import transport_schema
from scripts.extraction.rebeca_extractor import parse_model
from scripts.synthesis import synthesis
from tests.synthesis.test_synthesis import fixture, response
from verification.run_rmc import run_rmc_detailed

SOURCE = b"""reactiveclass Ship(5) {
    statevars { int length; boolean left_ready; boolean right_ready; int lower; int upper; }
    Ship(int size, boolean left) {
        length = size;
        left_ready = left;
        right_ready = true;
        lower = 2;
        upper = 3;
        self.tick() after(1);
    }
    msgsrv tick() { self.tick() after(1); }
}
main { Ship s1():(60,true); Ship s2():(65,false); }
"""


def contracts():
    colreg, binding = fixture()
    scope, obligation = colreg['extraction']['statements']
    obligation.update(concept='combined_capacity', value=5, applies_when=['stmt01', 'stmt03'])
    colreg['extraction']['statements'].append({
        **scope, 'id': 'stmt03', 'concept': 'both_channels_ready', 'operator': None, 'value': None,
    })
    binding['status'] = 'partial'
    binding['bindings'][0]['statement_ids'].append('stmt03')
    binding['bindings'].pop()
    for index, (op, fields, field_indices, predicates) in enumerate([
        ('sum', ['lower', 'upper'], [3, 4], []),
        ('all', ['left_ready', 'right_ready'], [1, 2], [{'statement_id': 'stmt03', 'value': True}]),
    ], 1):
        row = colreg['extraction']['statements'][index]
        binding['unresolved_concepts'].append({
            'kind': 'concept', 'entity': 'vessel', 'concept': row['concept'],
            'statement_ids': [row['id']], 'reason': 'No direct declaration in fixture',
            'refinement': {
                'operation': op, 'operands': fields, 'boolean_predicates': predicates,
                'evidence': [{'input': 'colreg', 'pointer': f'/extraction/statements/{index}'}] + [
                    {'input': 'rebeca', 'pointer': f'/reactive_classes/0/state_variables/{i}'} for i in field_indices],
                'justification': 'Fixture defines this as the exact combination of the two fixed fields.',
            },
        })
    return colreg, binding


def test_refinements_are_runner_generated_from_used_obligation_and_guard(tmp_path):
    colreg, binding = contracts()
    request, model = synthesis.prepare(colreg, binding, SOURCE)
    reply = response(request)
    generated = synthesis.validate_response(reply, request, model)
    result, patches, introduced = synthesis.materialize_model(SOURCE, request, reply, generated)
    assert generated == {'stmt02'}
    assert len(patches) == 2  # grouped declaration and constructor patches
    assert [(r['type'], r['expression'], r['initial_values']) for r in introduced] == [
        ('int', '(lower + upper)', {'s1': 5, 's2': 5}),
        ('boolean', '(left_ready && right_ready)', {'s1': True, 's2': False}),
    ]
    assert result.count(b'self.tick() after(1)') == SOURCE.count(b'self.tick() after(1)')
    assert b'int refined_vessel_combined_capacity;' in result
    assert b'boolean refined_vessel_both_channels_ready;' in result
    assert b'refined_vessel_combined_capacity = (lower + upper);' in result
    assert b'refined_vessel_both_channels_ready = (left_ready && right_ready);' in result
    property_text = reply['property_content']
    assert 'define {' in property_text
    for actor in ('s1', 's2'):
        assert f'ap_{actor}_refined_vessel_combined_capacity = ({actor}.refined_vessel_combined_capacity >= 5);' in property_text
        assert (f'stmt02_vessel_{actor}: !(ap_{actor}_length && ap_{actor}_refined_vessel_both_channels_ready)'
                f' || ap_{actor}_refined_vessel_combined_capacity;') in property_text

    source = tmp_path / 'input.rebeca'
    source.write_bytes(SOURCE)
    output = tmp_path / 'result'

    def put(name, value):
        target = tmp_path / name
        target.write_text(json.dumps(value))
        return str(target)

    assert synthesis._main([
        '--colreg', put('colreg.json', colreg), '--binding', put('binding.json', binding),
        '--rebeca', put('rebeca.json', parse_model(SOURCE.decode(), str(source))), '--model', str(source),
        '--response', put('response.json', reply), '--output-dir', str(output),
    ]) == 0
    assert source.read_bytes() == SOURCE
    assert (output / 'model.rebeca').read_bytes() == result
    assert (output / 'model.property').read_text() == property_text
    assert synthesis.load(output / 'report.json')['introduced_variables'] == introduced
    assert request['refinement_guard_status'] == {'stmt02': {
        's1': 'reachability_unverified', 's2': 'fixed_derived_guard_false',
    }}
    assert '+        int refined_vessel_combined_capacity;' in (output / 'model.diff').read_text()


@pytest.mark.parametrize(('old', 'new', 'reason'), [
    (b'msgsrv tick() {', b'msgsrv tick() { lower++;', 'fixed after'),
    (b'lower = 2;', b'lower = ?(1,2);', 'resolved constructor'),
    (b'left_ready = left;', b'left = false; left_ready = left;', 'reassigned constructor parameter'),
    (b'lower = 2;', b'lower = 2147483647;', 'signed int'),
    (b'lower = 2;', b'lower = 02;', 'unambiguous constructor literal'),
])
def test_refinement_rejects_unproved_configuration(old, new, reason):
    request, _ = synthesis.prepare(*contracts(), SOURCE.replace(old, new))
    assert request['canonical_supported_property'] == ''
    assert any(reason in row['reason'] for row in request['rejected_refinements'])


def test_refinement_rejects_wrong_operand_citation():
    colreg, binding = contracts()
    binding['unresolved_concepts'][0]['refinement']['evidence'][-1]['pointer'] = '/reactive_classes/0/state_variables/2'
    request, _ = synthesis.prepare(colreg, binding, SOURCE)
    assert not request['eligible_statements']
    assert 'cited declaration' in request['rejected_refinements'][0]['reason']


def test_optional_refinement_contract_is_valid_in_local_and_strict_transport_schemas():
    _, binding = contracts()
    schema = synthesis.load(synthesis.ROOT / 'schemas/semantic-binding.schema.json')
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(binding, schema)
    strict = transport_schema(schema)
    jsonschema.Draft202012Validator.check_schema(strict)
    for row in binding['bindings']:
        row['boolean_predicates'] = []
    binding['unresolved_concepts'][0]['refinement'] = None
    binding['definition_bindings'] = []
    jsonschema.validate(binding, strict)


def test_false_guard_and_unlinked_exception_prevent_refinement_from_being_used():
    source = SOURCE.replace(b':(60,true)', b':(60,false)')
    colreg, binding = contracts()
    request, model = synthesis.prepare(colreg, binding, source)
    assert request['blocked']['stmt02'] == ['A fixed derived guard is false on every applicable actor']
    reply = response(request)
    generated = synthesis.validate_response(reply, request, model)
    assert synthesis.materialize_model(source, request, reply, generated) == (source, [], [])

    exception = {**colreg['extraction']['statements'][0], 'id': 'stmt04', 'role': 'exception'}
    colreg['extraction']['statements'].append(exception)
    binding['bindings'][0]['statement_ids'].append('stmt04')
    binding['bindings'][1]['statement_ids'].append('stmt04')
    request, _ = synthesis.prepare(colreg, binding, SOURCE)
    assert request['blocked']['stmt02'] == ['Unresolved exception applicability: stmt04']


def test_llm_cannot_patch_constructor_or_override_a_derived_value():
    request, model = synthesis.prepare(*contracts(), SOURCE)
    reply = response(request)
    section = request['sections'][0]
    reply['patches'] = [{
        'section_id': section['id'], 'section_sha256': section['sha256'], 'old': '}',
        'new': 'msgsrv change() { refined_vessel_combined_capacity = 5; } }',
        'reason': 'Synthetic unauthorized runtime write',
    }]
    with pytest.raises(ValueError, match='Only pure observation helper'):
        synthesis.validate_response(reply, request, model)
    reply['patches'] = []
    reply['property_content'] = reply['property_content'].replace('ap_s1_length && ', '')
    with pytest.raises(ValueError, match='Property differs'):
        synthesis.validate_response(reply, request, model)


@pytest.fixture
def timing_corrected_jar():
    config = synthesis.load(synthesis.ROOT / 'verification/rmc/configs/rmc_timing_fixed.json')
    jar = synthesis.ROOT / config['jar']
    if not jar.is_file():
        pytest.skip('Pinned timing-corrected RMC JAR is unavailable')
    assert synthesis.digest(jar.read_bytes()) == config['sha256']
    return str(jar)


@pytest.mark.requires_rmc
def test_refined_property_compiles_and_has_a_reachable_guard(tmp_path, timing_corrected_jar):
    request, model = synthesis.prepare(*contracts(), SOURCE)
    reply = response(request)
    generated = synthesis.validate_response(reply, request, model)
    result, _, _ = synthesis.materialize_model(SOURCE, request, reply, generated)
    rebeca, property_path = tmp_path / 'fixture.rebeca', tmp_path / 'fixture.property'
    rebeca.write_bytes(result)
    property_path.write_text(reply['property_content'])
    output = tmp_path / 'rmc'
    outcome = run_rmc_detailed(timing_corrected_jar, str(rebeca), str(property_path), str(output),
                               run_model_outcome=True, model_out_export_statespace='statespace.xml')
    assert outcome['cpp_compile_ok']
    assert outcome['verification_outcome'] == 'satisfied'
    analyzer = (output / 'TimedModelChecker.cpp').read_text()
    assert '_propAssert_stmt02_vessel_s1 ();' in analyzer
    assert '_propAssert_stmt02_vessel_s2 ();' in analyzer
    system = ElementTree.parse(output / 'statespace.xml')
    assert any(
        int(values['Ship.length']) >= 50 and values['Ship.refined_vessel_both_channels_ready'] == 'true'
        and values['Ship.refined_vessel_combined_capacity'] == '5'
        for rebec in system.findall("./state/rebec[@name='s1']")
        if (values := {v.attrib['name']: v.text for v in rebec.findall('./statevariables/variable')})
    )


@pytest.mark.requires_rmc
def test_rmc_choice_supported_in_message_server_only(tmp_path, timing_corrected_jar):
    choices = 'flag = ?(true, false); count = ?(1, 2);'
    model = tmp_path / 'choice.rebeca'
    prop = tmp_path / 'choice.property'
    prop.write_text('property { Assertion { bounded: (p.count >= 0) && (p.count <= 2); } }')
    template = '''reactiveclass Probe(4) {{
        statevars {{ boolean flag; int count; }}
        Probe() {{ {init} self.choose() after(1); }}
        msgsrv choose() {{ {assignment} self.tick() after(1); }}
        msgsrv tick() {{ self.tick() after(1); }}
    }}
    main {{ Probe p():(); }}
    '''
    model.write_text(template.format(init=choices, assignment=''))
    rejected = tmp_path / 'constructor'
    result = run_rmc_detailed(timing_corrected_jar, str(model), str(prop), str(rejected))
    assert not result['cpp_generated']
    assert (rejected / 'rmc_stdout.log').read_text().count(
        'Only message servers are allowed to have non-deterministic expression') == 2

    model.write_text(template.format(init='flag = false; count = 0;', assignment=choices))
    explored = tmp_path / 'handler'
    result = run_rmc_detailed(timing_corrected_jar, str(model), str(prop), str(explored),
                              run_model_outcome=True, model_out_export_statespace='statespace.xml')
    assert result['cpp_compile_ok'] and result['verification_outcome'] == 'satisfied'
    system = ElementTree.parse(explored / 'statespace.xml')
    states = {state.attrib['id']: tuple(v.text for v in state.findall('.//variable'))
              for state in system.findall('./state')}
    assert {states[t.attrib['destination']] for t in system.findall('./transition')
            if t.find('messageserver').attrib['title'] == 'CHOOSE'} == {
                ('false', '1'), ('false', '2'), ('true', '1'), ('true', '2'),
            }
