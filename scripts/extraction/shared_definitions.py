"""Load explicitly linked COLREG definitions and validate their use in extraction."""
import json
from pathlib import Path
import re


COLREG_INPUTS = Path(__file__).resolve().parents[2] / 'inputs/colreg'
DIRECTORY = COLREG_INPUTS / 'definitions'
LINKS = DIRECTORY / 'links.json'


def definition_paths(regulation):
    """Return the catalog and records that participate in extraction provenance."""
    relative = Path(regulation).resolve()
    if not relative.is_relative_to(COLREG_INPUTS):
        return ()
    links = json.loads(LINKS.read_text(encoding='utf-8'))
    ids = links.get(relative.relative_to(COLREG_INPUTS).as_posix(), [])
    if (not isinstance(ids, list) or any(not isinstance(item, str)
                                       or not re.fullmatch(r'[a-z][a-z0-9_]*', item) for item in ids)
            or len(ids) != len(set(ids))):
        raise ValueError('Invalid shared definition IDs in COLREG links')
    return (LINKS, *(DIRECTORY / f'{item}.json' for item in ids))


def _in_definition_scope(regulation, scope):
    if scope == 'general':
        return True
    relative = Path(regulation).resolve().relative_to(COLREG_INPUTS)
    if scope == 'annex_i' and relative.parts[0] == 'AnnexI':
        return True
    rule = re.fullmatch(r'Rule([0-9]+)', relative.parent.name)
    if rule is None:
        return False
    number = int(rule[1])
    if scope == 'part_d':
        return 32 <= number <= 37
    if not 20 <= number <= 31:
        return False
    if scope == 'part_c':
        return True
    if scope == 'annex_i':
        # A clause incorporating Annex I in full also incorporates its datum.
        return bool(re.search(r'\bcomply with the provisions of Annex I\b',
                              Path(regulation).read_text(encoding='utf-8'), re.IGNORECASE))
    return False


def linked_definitions(regulation, *, include_text_only=False):
    """Load linked records, keeping the extraction handoff limited to reviewed decompositions."""
    definitions = []
    for path in definition_paths(regulation)[1:]:
        definition = json.loads(path.read_text(encoding='utf-8'))
        if definition['id'] != path.stem:
            raise ValueError(f'Shared definition ID disagrees with its filename: {path.name}')
        if (include_text_only or 'components' in definition) and _in_definition_scope(
                regulation, definition.get('scope', 'general')):
            definitions.append(definition)
    return definitions


def mentions_term(text, term):
    return re.search(r'(?<!\w)' + re.escape(term) + r'(?!\w)', text, re.IGNORECASE)


def definition_dependencies(extraction):
    """Resolve validated links to their records, keyed by scope statement ID."""
    definitions = {item['id']: item for item in extraction.get('definitions', [])}
    return {s['id']: definitions[s['definition_id']] for s in extraction['statements']
            if 'definition_id' in s}


def validate_definition_links(extraction):
    records = extraction.get('definitions', [])
    definitions = {item['id']: item for item in records}
    if len(records) != len(definitions):
        raise ValueError('Duplicate shared definition ID')
    for definition in records:
        components = definition['components']
        if len({item['id'] for item in components}) != len(components):
            raise ValueError('Duplicate shared definition component')
        if any(item['source_text'] not in definition['text'] for item in components):
            raise ValueError('Shared definition component quotation is absent from the definition')
    linked = set()
    for statement in extraction['statements']:
        if 'definition_id' not in statement:
            continue
        definition = definitions.get(statement['definition_id'])
        if definition is None:
            raise ValueError('Unknown shared definition dependency')
        if (statement['role'] not in ('scope', 'condition')
                or statement['source_text'].casefold() != definition['term'].casefold()
                or any(statement[key] is not None for key in ('operator', 'value', 'unit'))):
            raise ValueError('A shared definition must govern a separate qualitative scope or condition quoting its term')
        linked.add(definition['id'])
    if linked != set(definitions):
        raise ValueError('Supplied shared definition has no statement dependency')
