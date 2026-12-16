"""Deterministic derived state over fixed, actor-local Rebeca configuration."""
import re
from collections import defaultdict

from scripts.binding.semantic_binding import compact_inventory, pointer_value
from scripts.extraction.rebeca_extractor import ASSIGN, HEADER, find_top_level_blocks, mask_source, matching
from scripts.synthesis.apply_model_patches import digest


# No literals, calls, cross-actor references or authored Rebeca enter this grammar.
OPERATIONS = {
    'all': ('boolean', '&&', lambda a, b: a and b),
    'any': ('boolean', '||', lambda a, b: a or b),
    'not': ('boolean', '!', lambda a: not a),
    'sum': ('int', '+', lambda a, b: a + b),
    'difference': ('int', '-', lambda a, b: a - b),
}


def actor_blocks(source):
    text = source.decode('utf-8')
    clean, structure = mask_source(text)
    actors = {}
    for match in re.finditer(r'\breactiveclass\s+(\w+)\s*\([^)]*\)\s*\{', structure):
        end = matching(structure, match.end() - 1, '{', '}')
        actors[match[1]] = find_top_level_blocks(clean, structure, match.end(), end)
    return structure, actors


def insertion_sites(source):
    structure, actors = actor_blocks(source)
    sites = {}
    for name, blocks in actors.items():
        state = next((b for b in blocks if b['header'].strip() == 'statevars'), None)
        constructor = next((b for b in blocks if (header := HEADER.fullmatch(b['header']))
                            and header['name'] == name and not header['msgsrv'] and not header['rtype']), None)
        if state and constructor and not re.search(r'\breturn\b', structure[constructor['begin']:constructor['end']]):
            sites[name] = (state['end'], constructor['begin'], constructor['end'])
    return structure, sites


def plan_refinements(colreg, binding, model, source):
    proposals = [r for r in binding['unresolved_concepts'] if r.get('refinement') is not None]
    if not proposals:
        return [], []
    structure, sites = insertion_sites(source)
    statements = {s['id']: (i, s) for i, s in enumerate(colreg['extraction']['statements'])}
    classes = {c['name']: (i, c) for i, c in enumerate(model['reactive_classes'])}
    instances = {i['name']: i for i in model['instances']}
    constants = {c['name']: c for c in model['environment_constants']}
    entity_targets = {b['entity']: b['target'] for b in binding['bindings'] if b['kind'] == 'entity'}
    existing = {(b['entity'], b['concept']) for b in binding['bindings'] if b['kind'] == 'concept'}
    inventory = compact_inventory(model)

    reserved = set()

    def candidate(record):
        proposal = record['refinement']
        entity, concept = record['entity'], record['concept']
        if record['kind'] != 'concept' or entity not in entity_targets:
            raise ValueError('Refinement requires an existing bound participant and an unresolved concept')
        if not proposal['justification'].strip():
            raise ValueError('Refinement needs a semantic justification')
        target = entity_targets[entity]
        classname, actors = target['class'], target['instances']
        if classname not in sites:
            raise ValueError('Refinement requires statevars and a constructor that reaches its end')
        ci, cls = classes[classname]
        fields = {v['name']: (i, v) for i, v in enumerate(cls['state_variables'])}
        variable = f'refined_{entity}_{concept}'
        if (not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', variable)
                or variable in reserved or re.search(rf'\b{variable}\b', structure)):
            raise ValueError('Refinement identifier is invalid or already present')
        if ((entity, concept) in existing
                or any(name.replace('_', '').casefold() == concept.replace('_', '').casefold() for name in fields)):
            raise ValueError('Review the existing variable instead of introducing a duplicate')
        datatype, operator, compute = OPERATIONS[proposal['operation']]
        operands = proposal['operands']
        if len(operands) != (1 if operator == '!' else 2):
            raise ValueError('Wrong number of refinement operands')

        evidence = proposal['evidence']
        for e in evidence:
            pointer_value(colreg if e['input'] == 'colreg' else inventory, e['pointer'])

        def cites(kind, pointer):
            return any(e['input'] == kind and (e['pointer'] == pointer or e['pointer'].startswith(pointer + '/'))
                       for e in evidence)

        ids = record['statement_ids']
        for sid in ids:
            i, s = statements[sid]
            if s['subjects'] != [entity] or not cites('colreg', f'/extraction/statements/{i}'):
                raise ValueError('Refinement requires a citation to each statement and exactly one participant')
        boolean_ids = set()
        for p in proposal['boolean_predicates']:
            sid = p['statement_id']
            if (datatype != 'boolean' or sid in boolean_ids or sid not in ids
                    or statements[sid][1]['role'] not in ('scope', 'condition', 'obligation', 'prohibition')
                    or any(statements[sid][1][k] is not None for k in ('operator', 'value', 'unit'))):
                raise ValueError('Refined Boolean predicates require distinct qualitative statements')
            boolean_ids.add(sid)

        _, begin, end = sites[classname]
        parameters = {p['name']: p for p in cls['constructor']['parameters']}
        constructor = structure[begin:end]
        initial = []
        for name in operands:
            if name not in fields:
                raise ValueError('Refinement operand is not an existing actor-local field')
            index, field = fields[name]
            if field['type'] != datatype or field['array_dimensions'] or not cites('rebeca', f'/reactive_classes/{ci}/state_variables/{index}'):
                raise ValueError('Refinement operand needs a cited declaration of the required scalar type')
            assignments = [m for m in ASSIGN.finditer(structure) if m['name'] == name]
            if (len(assignments) != 1 or not begin < assignments[0].start() < end
                    or re.search(rf'(?:\.|\+\+|--)\s*\b{name}\b|\b{name}\s*(?:[&|^]|[<>]{{2,3}})=', structure)):
                raise ValueError('Refinement operands must be fixed after their sole constructor assignment')
            initialization = field.get('constructor_initialization', {})
            values = initialization.get('per_instance', {})
            if not all(values.get(actor, {}).get('resolved') is True and
                       type(values[actor].get('value')) is (bool if datatype == 'boolean' else int) for actor in actors):
                raise ValueError('Refinement operands need resolved constructor values for each actor')
            expression = initialization['expression']
            arguments = [expression]
            if expression in parameters:
                parameter = parameters[expression]
                if parameter['type'] != datatype or parameter['array_dimensions']:
                    raise ValueError('Refinement cannot infer constructor argument conversions')
                if (any(m['name'] == expression for m in ASSIGN.finditer(constructor))
                        or re.search(rf'(?:\+\+|--)\s*\b{expression}\b|\b{expression}\s*(?:[&|^]|[<>]{{2,3}})=', constructor)):
                    raise ValueError('Refinement cannot resolve a reassigned constructor parameter')
                arguments = [instances[actor]['constructor_arguments'][expression] for actor in actors]
            literal = r'true|false' if datatype == 'boolean' else r'[+-]?(?:0|[1-9][0-9]*)'
            for argument in arguments:
                # Permit a typed literal or a single named environmental literal.
                constant = constants.get(argument.strip())
                if constant and constant['type'] != datatype:
                    raise ValueError('Refinement cannot infer environmental constant conversions')
                if not re.fullmatch(literal, (constant['expression'] if constant else argument).strip()):
                    raise ValueError('Refinement needs an unambiguous constructor literal')
            initial.append(values)
        values = {actor: compute(*(item[actor]['value'] for item in initial)) for actor in actors}
        if datatype == 'int':
            integers = [item[actor]['value'] for item in initial for actor in actors]
            if not all(-2**31 <= val < 2**31 for val in [*integers, *values.values()]):
                raise ValueError('Refined integer operands or result exceed the signed int range')
        expression = f'!{operands[0]}' if operator == '!' else f'{operands[0]} {operator} {operands[1]}'
        reserved.add(variable)
        return {'entity': entity, 'concept': concept, 'statement_ids': ids,
                'target': {**target, 'variable': variable}, 'type': datatype,
                'operation': proposal['operation'], 'operands': operands, 'expression': f'({expression})',
                'initial_values': values, 'update': 'fixed operands; no runtime writes',
                'justification': proposal['justification'], 'evidence': evidence,
                'boolean_predicates': proposal['boolean_predicates']}

    accepted, rejected = [], []
    for record in proposals:
        try:
            accepted.append(candidate(record))
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            rejected.append({'entity': record['entity'], 'concept': record['concept'], 'reason': str(exc)})
    return accepted, rejected


def refinement_patches(source, refinements):
    """Produce only additive declaration and constructor patches from validated plans."""
    if not refinements:
        return [], []
    _, sites = insertion_sites(source)
    text = source.decode('utf-8')
    newline = '\r\n' if '\r\n' in text else '\n'
    grouped = defaultdict(list)
    for row in refinements:
        grouped[row['target']['class']].append(row)
    sections, patches = [], []
    for cls, rows in grouped.items():
        defined = [f"{r['type']} {r['target']['variable']};" for r in rows]
        init = [f"{r['target']['variable']} = {r['expression']};" for r in rows]
        state, _, constructor = sites[cls]
        for kind, offset, lines in (('state', state, defined), ('constructor', constructor, init)):
            before = text[text.rfind('\n', 0, offset) + 1:offset]
            indent = before[:len(before) - len(before.lstrip(' \t'))]
            if before.strip():
                end_spaces = len(before) - len(before.rstrip(' \t'))
                old = text[offset - end_spaces:offset + 1]
                start = newline
            else:
                old = before + '}'
                start = ''
            pos = len(text[:offset + 1 - len(old)].encode('utf-8'))
            anchor = old.encode('utf-8')
            sha256 = digest(anchor)
            section_id = f'{cls}:refinement-{kind}'
            sections.append({'id': section_id, 'start': pos, 'end': pos + len(anchor), 'sha256': sha256})
            new = start + ''.join(indent + '    ' + line + newline for line in lines) + indent + '}'
            patches.append({'section_id': section_id, 'section_sha256': sha256, 'old': old, 'new': new,
                            'reason': 'Derived state from fixed actor-local configuration'})
    return sections, patches
