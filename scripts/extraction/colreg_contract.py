"""Shared validation for COLREG extraction artifacts and their statement graph."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from scripts.extraction.shared_definitions import linked_definitions, mentions_term, validate_definition_links

SCHEMA = Path(__file__).resolve().parents[2] / 'schemas/colreg-extractor.schema.json'


def expression_leaves(expression):
    if isinstance(expression, str):
        yield expression
    else:
        for child in expression['children']:
            yield from expression_leaves(child)


def validate_compounds(statements):
    owners = {}
    for sid, statement in statements.items():
        if 'expression' not in statement:
            if 'objects' in statement:
                raise ValueError('Object declarations require a compound expression')
            continue
        if (statement['role'] not in ('obligation', 'prohibition', 'scope', 'condition')
                or len(statement['subjects']) != 1 or 'definition_id' in statement
                or 'object_roles' in statement
                or any(statement[key] is not None for key in ('operator', 'value', 'unit'))):
            raise ValueError('Invalid compound statement scope or scalar comparison')
        used = set()
        leaves = set(expression_leaves(statement['expression']))
        if len(leaves) < 2:
            raise ValueError('Compound expression requires distinct leaves')
        for leaf_id in leaves:
            leaf = statements.get(leaf_id)
            if (leaf is None or leaf['role'] != 'condition' or leaf['applies_when']
                    or leaf['subjects'] != statement['subjects'] or 'expression' in leaf
                    or 'definition_id' in leaf or leaf['source_text'] not in statement['source_text']):
                raise ValueError('Compound leaf must be a source-grounded, unguarded scalar condition')
            if leaf_id in owners:
                raise ValueError('Compound leaf cannot belong to multiple expressions')
            owners[leaf_id] = sid
            used.update(leaf.get('object_roles', []))
        objects = statement.get('objects', {})
        if used != set(objects) or any(quote not in statement['source_text'] for quote in objects.values()):
            raise ValueError('Compound object roles must resolve to source-grounded declarations')

    concepts = {}
    for sid, statement in statements.items():
        concepts.setdefault(statement['concept'], set()).add(sid)
        if ('object_roles' in statement and sid not in owners
                or any(parent in owners for parent in statement['applies_when'])):
            raise ValueError('Compound leaves may only be used through their expression')
    if any(len(concepts[statements[sid]['concept']]) != 1 for sid in owners):
        raise ValueError('Each compound leaf requires a distinct concept')
    return owners


def scope_dependencies(statements, sid):
    parents = set(statements[sid]['applies_when'])
    return parents.union(*(scope_dependencies(statements, parent) for parent in parents))


def validate_exemptions(statements, regulation=None):
    """An explicit waiver narrows one duty through grounded scope dependencies."""
    for sid, exemption in statements.items():
        if exemption['role'] != 'exemption':
            continue
        duty = statements.get(exemption['target_duty_id'])
        if duty is None or duty['role'] != 'obligation' or duty['concept'] != exemption['concept']:
            raise ValueError('Exemption must identify one existing target obligation')
        if not exemption['subjects'] or set(exemption['subjects']) != set(duty['subjects']):
            raise ValueError('Exemption participants must match the target obligation')
        inherited = scope_dependencies(statements, duty['id'])
        exemption_scope = scope_dependencies(statements, sid)
        if not inherited < exemption_scope:
            raise ValueError('Exemption scope must include and narrow the target obligation scope')
        triggers = set(exemption['applies_when']) - inherited
        if (not triggers or any(statements[tid]['role'] != 'condition' for tid in triggers) or any(
            set(statements[tid]['subjects']) != set(duty['subjects'])
            or not statements[tid]['source_text'].strip()
            or statements[tid]['source_text'] not in exemption['source_text']
            for tid in exemption_scope - inherited
        )):
            raise ValueError('Exemption requires a source-grounded trigger condition on the target participants')
        permission = exemption.get('permission_source_text')
        if permission is not None and (not permission.strip() or permission not in exemption['source_text']):
            raise ValueError('Express permission must quote the exemption source')
        if regulation is not None and exemption['source_text'] not in Path(regulation).read_text(encoding='utf-8-sig'):
            raise ValueError('Exemption quotation is absent from the selected COLREG input')


def validate_extraction(value, *, regulation=None):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(value)
    if value['status'] != 'ok':
        raise ValueError(value['message'])
    extraction = value['extraction']
    if regulation is not None and extraction.get('definitions', []) != linked_definitions(regulation):
        raise ValueError('Extraction shared definitions differ from the supplied source records')
    entities = {e['id'] for e in extraction['entities']}
    statements = {s['id']: s for s in extraction['statements']}
    if len(entities) != len(extraction['entities']) or len(statements) != len(extraction['statements']):
        raise ValueError('Duplicate COLREG identifiers')
    validate_compounds(statements)
    used = set()
    for statement in statements.values():
        used.update(statement['subjects'])
        for parent in statement['applies_when']:
            if parent not in statements:
                raise ValueError('Dangling COLREG statement dependency')
            if statements[parent]['role'] not in ('scope', 'condition'):
                raise ValueError('Dependency must be scope or condition')
    if used - entities:
        raise ValueError('Unknown statement subjects')
    if entities - used:
        raise ValueError('Entity has no statement evidence')

    visited = set()

    def visit(sid, active):
        if sid in active:
            raise ValueError('Cyclic statement scope')
        if sid not in visited:
            for parent in statements[sid]['applies_when']:
                visit(parent, active | {sid})
            visited.add(sid)

    for sid in statements:
        visit(sid, set())
    validate_exemptions(statements, regulation)
    validate_definition_links(extraction)
    if extraction.get('definitions'):
        dependencies = {}

        def definition_ids(sid):
            if sid not in dependencies:
                statement = statements[sid]
                own = {statement['definition_id']} if 'definition_id' in statement else set()
                dependencies[sid] = own.union(*(definition_ids(p) for p in statement['applies_when']))
            return dependencies[sid]

        used_definitions = set()
        for sid, statement in statements.items():
            if statement['role'] not in ('obligation', 'prohibition', 'exception', 'exemption'):
                continue
            links = definition_ids(sid)
            used_definitions.update(links)
            if any(mentions_term(statement['source_text'], d['term']) and d['id'] not in links
                   for d in extraction['definitions']):
                raise ValueError('Operative statement omits its shared definition prerequisite')
        if used_definitions != {d['id'] for d in extraction['definitions']}:
            raise ValueError('Shared definition does not govern an operative statement')
    for assumption in value['open_assumptions']:
        sid = assumption.get('scope_statement_id')
        if sid is not None and (sid not in statements or statements[sid]['role'] != 'scope'
                                or 'definition_id' in statements[sid] or 'expression' in statements[sid]
                                or assumption['source_text'] != statements[sid]['source_text']):
            raise ValueError('Applicability assumption must cite its exact scope statement')
