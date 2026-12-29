"""Deterministic checks for the enrichment-only contract."""
from copy import deepcopy
import json

import pytest
from jsonschema import ValidationError

from scripts.extraction.rebeca_extractor import parse_model
from scripts.extraction.rebeca_enrichment_merge import ANNOTATIONS, merge
from scripts.extraction import rebeca_understanding as agent

SOURCE = b"""env int MAX_SPEED = 20; // Maximum speed in knots
reactiveclass Ship(10) {
    knownrebecs { MapServer theMap; }
    statevars {
        int speed; // Current speed in knots
    }
    Ship(int initial) {
        // Initialize speed from the constructor argument
        speed = initial;
    }
    msgsrv step(int nextSpeed) {
        if (nextSpeed <= MAX_SPEED) {
            speed = nextSpeed;
        }
        theMap.report(speed) after(1) deadline(5);
    }
}
reactiveclass MapServer(5) {
    statevars { int seen; }
    MapServer() { seen = 0; }
    msgsrv report(int v) { seen = v; }
}
main {
    Ship s1(theMap):(10);
    MapServer theMap():();
}
"""


def cite(snippet):
    lines = SOURCE.decode().splitlines()
    return {'line': next(i for i, line in enumerate(lines, 1) if snippet in line), 'quote': snippet}


@pytest.fixture
def request_and_patch():
    skeleton = parse_model(SOURCE.decode(), 'fixture.rebeca')
    req = agent.prepare(SOURCE, skeleton)
    patch = {
        'schema_version': '1.0',
        'source_sha256': req['source']['sha256'],
        'skeleton_sha256': req['deterministic_extraction']['sha256'],
        'annotations': {
            'state_variables': [{
                'class': 'Ship', 'name': 'speed', 'description': 'Current speed',
                'basis': 'documented', 'role': 'operational_state',
                'evidence': [cite('// Current speed in knots')],
                'unit': {'unit': 'knots', 'basis': 'comment', 'evidence': cite('// Current speed in knots')},
                'updates': [
                    {'kind': 'constructor', 'method': 'Ship', 'evidence': cite('speed = initial;'),
                     'assignment': 'speed = initial', 'depends_on': ['initial'],
                     'effect': 'Copies constructor argument', 'control': 'unconditional'},
                    {'kind': 'message_server', 'method': 'step', 'evidence': cite('speed = nextSpeed;'),
                     'assignment': 'speed = nextSpeed', 'depends_on': ['nextSpeed'],
                     'effect': 'Sets speed', 'control': 'conditional', 'guard': cite('if (nextSpeed <= MAX_SPEED)')},
                ],
            }],
            'environment_constants': [{
                'name': 'MAX_SPEED', 'description': 'Model speed cap', 'basis': 'documented',
                'role': 'configuration', 'evidence': [cite('// Maximum speed in knots')],
            }],
            'methods': [{
                'class': 'Ship', 'method': 'step', 'kind': 'message_server',
                'description': 'Conditionally sets speed and sends it to the map',
                'basis': 'inferred', 'evidence': [cite('msgsrv step(int nextSpeed) {')],
            }],
            'actor_interactions': [{
                'class': 'Ship', 'method': 'step', 'kind': 'message_server',
                'target': 'theMap', 'server': 'report', 'after': '1', 'deadline': '5',
                'evidence': cite('theMap.report(speed) after(1) deadline(5);'), 'control': 'unconditional',
            }],
        },
    }
    return req, patch


def test_complete_input_and_deterministic_merge(request_and_patch):
    req, patch = request_and_patch
    skeleton = req['deterministic_extraction']['inventory']
    original = deepcopy(skeleton)
    assert set(req) == {'source', 'deterministic_extraction'}
    assert req['source']['text'].encode() == SOURCE
    result, diagnostics = merge(SOURCE, skeleton, patch)
    assert {k: v for k, v in result.items() if k != ANNOTATIONS} == original == skeleton
    assert result[ANNOTATIONS] == patch
    assert merge(SOURCE, skeleton, patch) == (result, diagnostics)
    assert diagnostics['rejected_annotations'] == []
    assert diagnostics['assignment_dependencies'][0]['dependencies'] == [
        {'name': 'initial', 'kind': 'direct_value', 'via': []}]
    result[ANNOTATIONS]['annotations'].clear()
    assert patch['annotations']['actor_interactions']
    assert 'unit_evidence' not in skeleton['reactive_classes'][0]['state_variables'][0]


@pytest.mark.parametrize('section,field,value,error', [
    ('state_variables', 'name', 'missing', 'Unknown state variable'),
    ('state_variables', 'class', 'missing', 'Unknown class'),
    ('methods', 'method', 'missing', 'Unknown caller method'),
    ('actor_interactions', 'target', 'missing', 'Unknown message destination'),
    ('actor_interactions', 'server', 'missing', 'Unknown target message server'),
    ('actor_interactions', 'evidence', [None], 'not of type'),
    ('state_variables', 'unit_evidence', {}, 'Additional properties'),
    ('state_variables', 'type', 'double', 'Additional properties'),
])
def test_invalid_grounding_does_not_modify_skeleton(request_and_patch, section, field, value, error):
    req, patch = request_and_patch
    skeleton = req['deterministic_extraction']['inventory']
    original = deepcopy(skeleton)
    patch['annotations'][section][0][field] = value
    with pytest.raises((ValueError, ValidationError), match=error):
        merge(SOURCE, skeleton, patch)
    assert skeleton == original


@pytest.mark.parametrize('section,field,value,error', [
    ('methods', 'evidence', [{'line': 999, 'quote': 'step'}], 'out of range'),
    ('methods', 'evidence', [{'line': 11, 'quote': 'invented'}], 'does not appear'),
    ('actor_interactions', 'after', '2', 'Timing annotations'),
])
def test_bad_optional_evidence_is_diagnostic(request_and_patch, section, field, value, error):
    req, patch = request_and_patch
    skeleton = req['deterministic_extraction']['inventory']
    patch['annotations'][section][0][field] = value
    inventory, diagnostics = merge(SOURCE, skeleton, patch)
    assert inventory[ANNOTATIONS]['annotations'][section] == []
    assert inventory[ANNOTATIONS]['annotations']['state_variables'] == patch['annotations']['state_variables']
    assert diagnostics['rejected_annotations'][0]['pointer'] == f'/annotations/{section}/0'
    assert error in diagnostics['rejected_annotations'][0]['reason']


def test_hashes_guards_and_assignments_are_checked(request_and_patch):
    req, patch = request_and_patch
    skeleton = req['deterministic_extraction']['inventory']
    with pytest.raises(ValueError, match='source hash'):
        merge(SOURCE + b'\n', skeleton, patch)
    with pytest.raises(ValueError, match='skeleton hash'):
        merge(SOURCE, {**skeleton, 'limitations': []}, patch)
    tampered = {**skeleton, 'limitations': []}
    with pytest.raises(ValueError, match='inventory does not match'):
        merge(SOURCE, tampered, {**patch, 'skeleton_sha256': agent.skeleton_hash(tampered)})
    with pytest.raises(ValidationError):
        merge(SOURCE, skeleton, None)
    update = patch['annotations']['state_variables'][0]['updates'][1]
    update['assignment'] = 'speed = MAX_SPEED'
    _, diagnostics = merge(SOURCE, skeleton, patch)
    assert 'Assignment text' in diagnostics['rejected_annotations'][0]['reason']
    update['assignment'] = 'speed = nextSpeed'
    update['guard'] = cite('msgsrv step(int nextSpeed) {')
    _, diagnostics = merge(SOURCE, skeleton, patch)
    assert 'Guard' in diagnostics['rejected_annotations'][0]['reason']


def merge_annotations(source, annotations):
    skeleton = parse_model(source.decode(), 'fixture.rebeca')
    patch = {'schema_version': '1.0', 'source_sha256': agent.sha256(source).hexdigest(),
             'skeleton_sha256': agent.skeleton_hash(skeleton), 'annotations': annotations}
    return merge(source, skeleton, patch)


def source_quote(source, quote):
    line = next(i for i, line in enumerate(source.decode().splitlines(), 1) if quote in line)
    return {'line': line, 'quote': quote}


@pytest.mark.parametrize(('definition', 'after_use', 'expected'), [
    ('int offset = (initial-1)*4;', '', 'indirect_index'),
    ('int offset = (initial-1)*4;', 'for(offset=0;offset<4;offset++) {}', 'indirect_index'),
    ('int offset; offset = (initial-1)*4;', '', 'indirect_index'),
    ('int stepIndex = initial-1; int offset = stepIndex*4;', '', 'indirect_index'),
    ('int offset = 0; if (initial > 0) offset = initial;', '', None),
    ('int offset = initial; offset = 0;', '', None),
    ('int offset = initial; ++offset;', '', None),
    ('int offset = MAX_SPEED;', '', None),
])
def test_indirect_array_index_grounding(definition, after_use, expected):
    source = SOURCE.replace(b'int speed;', b'int speed; int[4] samples;').replace(
        b'        speed = initial;', f'        {definition}\n        samples[offset] = MAX_SPEED;\n{after_use}'.encode())
    update = {'method': 'Ship', 'kind': 'constructor', 'assignment': 'samples[offset] = MAX_SPEED',
              'evidence': source_quote(source, 'samples[offset] = MAX_SPEED;'),
              'depends_on': ['initial', 'MAX_SPEED'], 'control': 'unconditional', 'effect': 'Stores a sample'}
    variable = {'class': 'Ship', 'name': 'samples', 'description': 'Stores samples', 'basis': 'inferred',
                'role': 'configuration', 'evidence': [source_quote(source, 'int[4] samples;')], 'updates': [update]}
    merged, diagnostics = merge_annotations(source, {'state_variables': [variable]})
    accepted = merged[ANNOTATIONS]['annotations']['state_variables'][0]['updates']
    if expected:
        assert accepted == [update]
        first, second = diagnostics['assignment_dependencies'][0]['dependencies']
        assert first['name'] == 'initial' and first['kind'] == expected
        assert first['via'][0]['local'] == 'offset'
        if 'stepIndex' in definition:
            assert first['via'][1]['assignment'] == 'stepIndex = initial-1'
        assert second == {'name': 'MAX_SPEED', 'kind': 'direct_value', 'via': []}
    else:
        assert accepted == []
        assert diagnostics['rejected_annotations'][0]['reason'] == 'Unsupported assignment dependency: initial'


@pytest.mark.parametrize('method,kind,timing', [('Ship', 'constructor', {}),
                                               ('step', 'message_server', {'after': '1', 'deadline': '5'})])
def test_implicit_self_send(method, kind, timing):
    source = SOURCE.replace(b'speed = initial;', b'speed = initial;\n        step(initial);').replace(
        b'theMap.report(speed) after(1) deadline(5);', b'step(speed) after(1) deadline(5);')
    quoted = 'step(initial);' if kind == 'constructor' else 'step(speed) after(1) deadline(5);'
    send = {'class': 'Ship', 'method': method, 'kind': kind, 'target': 'self', 'server': 'step',
            'evidence': source_quote(source, quoted), 'control': 'unconditional', **timing}
    result, diagnostics = merge_annotations(source, {'actor_interactions': [send]})
    assert result[ANNOTATIONS]['annotations']['actor_interactions'] == [send]
    assert not diagnostics['rejected_annotations']
    with pytest.raises(ValueError, match='Unknown target message server: Ship.report'):
        merge_annotations(source, {'actor_interactions': [{**send, 'server': 'report'}]})


def test_guard_only_evidence_cannot_establish_ownership():
    source = SOURCE.replace(b'if (nextSpeed <= MAX_SPEED)', b'if (speed < nextSpeed)')
    item = {'class': 'Ship', 'name': 'speed', 'description': 'Current speed', 'basis': 'inferred',
            'role': 'operational_state', 'evidence': [source_quote(source, 'if (speed < nextSpeed)')]}
    result, diagnostics = merge_annotations(source, {'state_variables': [item]})
    assert result[ANNOTATIONS]['annotations']['state_variables'] == []
    assert diagnostics['rejected_annotations'][0]['reason'] == 'Unassociated inferred evidence for speed'
    item['evidence'].append(source_quote(source, 'speed = nextSpeed;'))
    result, diagnostics = merge_annotations(source, {'state_variables': [item]})
    assert result[ANNOTATIONS]['annotations']['state_variables'] == [item]
    assert not diagnostics['rejected_annotations']


def test_only_bulk_local_literals_are_elided_and_hidden_quotes_are_rejected():
    table = ''.join(f'local[{i}] = {i}.0000;' for i in range(64))
    writes = table.replace('local', 'stored')
    source = SOURCE.replace(b'int speed;', b'double[64] stored; int speed;').replace(
        b'        speed = initial;',
        f'        speed = initial;\n        double[64] local;\n        {table}\n        {writes}'.encode(),
    )
    skeleton = parse_model(source.decode(), 'fixture.rebeca')
    req = agent.prepare(source, skeleton)
    original = source.decode().splitlines()
    context = req['source']['text'].splitlines()
    assert len(context) == len(original)
    elided, = [index for index, (a, b) in enumerate(zip(original, context)) if a != b]
    assert table in original[elided] and 'local literal table entries omitted' in context[elided]
    assert writes in context[elided + 1]
    assert 'local[0] = 0.0000;' in context[elided]
    assert 'local[63] = 63.0000;' in context[elided]
    patch = {'schema_version': '1.0', 'source_sha256': req['source']['sha256'],
             'skeleton_sha256': req['deterministic_extraction']['sha256'], 'annotations': {},
             'behavioral_assumptions': [{'description': 'Lookup table initialization',
                                         'evidence': [{'line': elided + 1, 'quote': 'local[4] = 4.0000;'}]}]}
    result, diagnostics = merge(source, skeleton, patch)
    assert result[ANNOTATIONS]['behavioral_assumptions'] == []
    assert 'elided from the agent context' in diagnostics['rejected_annotations'][0]['reason']


def test_standalone_roundtrip_and_budgets(request_and_patch, tmp_path):
    req, patch = request_and_patch
    source = tmp_path / 'fixture.rebeca'
    source.write_bytes(SOURCE)
    skeleton = tmp_path / 'inventory.json'
    skeleton.write_text(json.dumps(req['deterministic_extraction']['inventory']))
    before = skeleton.read_bytes()
    patch_path = tmp_path / 'patch.json'
    patch_path.write_text(json.dumps(patch))
    request, result = tmp_path / 'request.json', tmp_path / 'enriched.json'
    opts = ['--model', str(source), '--skeleton', str(skeleton)]
    try:
        agent.token_usage.get_tokenizer()
    except (ImportError, ValueError, OSError) as exc:
        pytest.skip(str(exc))
    assert agent.main(['prepare', *opts, '--input-budget', '1', '--output', str(request)]) == 1
    assert not request.exists()
    assert agent.main(['prepare', *opts, '--output', str(request)]) == 0
    assert json.loads(request.read_bytes()) == req
    assert agent.main(['merge', *opts, '--output-budget', '1', '--output', str(result),
                       '--patch', str(patch_path)]) == 1
    assert not result.exists()
    assert agent.main(['merge', *opts, '--output', str(result), '--patch', str(patch_path)]) == 0
    assert json.loads(result.read_bytes())[ANNOTATIONS] == patch
    assert json.loads(result.with_suffix('.diagnostics.json').read_bytes())['rejected_annotations'] == []
    assert skeleton.read_bytes() == before


def test_constant_to_parameter_unit_evidence_flow():
    model = (
        b'env int FIELD_OF_VIEW = 180;\n'
        b'env int ALT_FOV = 90;\n'
        b'reactiveclass Radar(2) {\n'
        b'  knownrebecs {}\n'
        b'  statevars {}\n'
        b'  Radar() { scan(FIELD_OF_VIEW, ALT_FOV); }\n'
        b'  msgsrv scan(int fov, int other) {\n'
        b'    int half_fov = round((double)fov/2.0);\n'
        b'    scan(fov, FIELD_OF_VIEW);\n'
        b'  }\n'
        b'}\n'
        b'main { Radar r():(); }\n'
    )
    fov_item = {
        'name': 'FIELD_OF_VIEW', 'description': 'Sensor field of view',
        'basis': 'inferred', 'role': 'configuration',
        'evidence': [source_quote(model, 'env int FIELD_OF_VIEW = 180;')],
        'unit': {'unit': 'degrees', 'basis': 'inferred_from_operations',
                 'evidence': source_quote(model, 'int half_fov = round((double)fov/2.0);')},
    }
    merged, diagnostics = merge_annotations(model, {'environment_constants': [fov_item]})
    assert len(merged[ANNOTATIONS]['annotations']['environment_constants']) == 1
    assert not diagnostics['rejected_annotations']
    # Ambiguous second parameter receives ALT_FOV in constructor and FIELD_OF_VIEW in self-send.
    ambiguous = {
        'name': 'ALT_FOV', 'description': 'Ambiguous second param',
        'basis': 'inferred', 'role': 'configuration',
        'evidence': [source_quote(model, 'env int ALT_FOV = 90;')],
        'unit': {'unit': 'degrees', 'basis': 'inferred_from_operations',
                 'evidence': source_quote(model, 'int half_fov = round((double)fov/2.0);')},
    }
    merged2, diagnostics2 = merge_annotations(model, {'environment_constants': [ambiguous]})
    assert merged2[ANNOTATIONS]['annotations']['environment_constants'] == []
    assert diagnostics2['rejected_annotations']
