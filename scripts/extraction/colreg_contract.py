"""Shared validation for COLREG extraction artifacts and their statement graph."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from scripts.extraction.shared_definitions import linked_definitions, mentions_term, validate_definition_links

SCHEMA = Path(__file__).resolve().parents[2] / 'schemas/colreg-extractor.schema.json'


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
            if statement['role'] not in ('obligation', 'prohibition', 'exception'):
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
                                or 'definition_id' in statements[sid]
                                or assumption['source_text'] != statements[sid]['source_text']):
            raise ValueError('Applicability assumption must cite its exact scope statement')
