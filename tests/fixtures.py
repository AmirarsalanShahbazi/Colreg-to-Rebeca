"""
Shared sample content for verification tests.
"""
from pathlib import Path

RULE22A_HANDOFF = Path(__file__).parent / 'data/rule22a'


def rule22a_synthesis_response(request):
    """Mock specialist response for deterministic runner tests."""
    eligible = request['eligible_statements']
    return {
        'property_content': request['canonical_supported_property'],
        'patches': [],
        'requirements': [
            {'statement_id': statement['id'], 'reason': 'Test disposition',
             'disposition': ('generated' if statement['id'] in eligible else
                             'unresolved' if statement['id'] in request['blocked'] else 'context')}
            for statement in request['colreg']['extraction']['statements']
        ],
        'unresolved': list(dict.fromkeys(
            caveat for notes in request['semantic_uncertainties'].values() for caveat in notes
        )),
    }

RULE_ID = "Rule-22"

SAMPLE_MODEL = """\
reactiveclass Ship(5) {
    statevars {
        boolean hasLight;
        int lightRange;
        int speed;
    }
    msgsrv initial() {
        hasLight = false;
        lightRange = 0;
        speed = 10;
    }
    msgsrv updateLight(boolean on, int range) {
        if (on) {
            hasLight = true;
            lightRange = range;
        }
    }
    msgsrv updateSpeed(int v) {
        speed = v + 1;
    }
}
main {
    Ship ship(5, 5);
}
"""

SAMPLE_PROPERTY = """\
property {
    define {
        hasLightOn = (ship.hasLight == true);
        rangeOk    = (ship.lightRange >= 6);
    }
    Assertion {
        Rule22: !hasLightOn || rangeOk;
    }
}
"""

SAMPLE_PROPERTY_AND = """\
property {
    define {
        cond1 = (ship.speed > 5);
        cond2 = (ship.lightRange < 100);
    }
    Assertion {
        Rule22: cond1 && cond2;
    }
}
"""

SAMPLE_PROPERTY_VARS = """\
property {
    Assertion {
        Rule22: ship.speed > ship.lightRange;
    }
}
"""


def mock_reuse_reviews(result, colreg, inventory):
    """Attach synthetic review evidence to old checkpoint fixtures.

    Callers use this only to exercise orchestration with authored responses.
    Reuse policy tests provide explicit dispositions instead.
    """
    from scripts.binding.semantic_binding import _looks_related
    from scripts.binding.units import numeric_statement
    from scripts.extraction.shared_definitions import definition_dependencies

    extraction = colreg['extraction']
    statements = {s['id']: s for s in extraction['statements']}
    keys = [(sid, row['entity'], None) for row in result['unresolved_concepts']
            if row['kind'] == 'concept' for sid in row['statement_ids']]
    mapped = {(r['statement_id'], r['component_id']) for r in result.get('definition_bindings', [])}
    for sid, definition in definition_dependencies(extraction).items():
        keys.extend((sid, entity, component['id'])
                    for component in definition['components'] if (sid, component['id']) not in mapped
                    for entity in statements[sid]['subjects'])
    actors = {b['entity']: b['target']['class'] for b in result['bindings'] if b['kind'] == 'entity'}
    reviews = []
    for sid, entity, component in keys:
        statement = statements[sid]
        row = {'statement_id': sid, 'entity': entity, 'summary': 'Reviewed synthetic fixture inventory.',
               'candidates': []}
        if component:
            row['component_id'] = component
        for ci, cls in enumerate(inventory['reactive_classes']):
            if cls['name'] != actors.get(entity):
                continue
            for fi, field in enumerate(cls['state_variables']):
                if (not field['array_dimensions']
                        and (field['type'] != 'boolean') == numeric_statement(statement)
                        and _looks_related(field, component or statement['concept'])):
                    row['candidates'].append({
                        'field': field['name'], 'disposition': 'different_semantics',
                        'evidence': f'/reactive_classes/{ci}/state_variables/{fi}',
                        'reason': 'The fixture defines this field as a separate observation, not the full target.',
                    })
        reviews.append(row)
    return {**result, 'reuse_reviews': reviews} if reviews else {
        k: v for k, v in result.items() if k != 'reuse_reviews'
    }
