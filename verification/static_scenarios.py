"""Validated constructor-only scenario inputs and initial-state Property coverage."""
import ast
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
import math
import operator
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from jsonschema import validate

from scripts.binding.units import NUMERIC, _UNITS, normalized
from scripts.extraction.rebeca_extractor import HEADER, mask_source, matching, parse_model, split_top_level
from scripts.synthesis.refinement import actor_blocks
from verification.utils import EXTERNAL_STATE_MARKER

SCHEMA = Path(__file__).resolve().parents[1] / 'schemas/verification-scenarios.schema.json'
NAME = r'[A-Za-z_]\w*'
NUMBER = r'-?\d+(?:\.\d+)?'
COMPARE = {'==': operator.eq, '!=': operator.ne, '<': operator.lt, '<=': operator.le,
           '>': operator.gt, '>=': operator.ge}
DEFAULT_CHECKER_TIMEOUT = 120
DEFAULT_RETRY_TIMEOUT = 300
EXPECTED = {'applicable_compliant': 'satisfied', 'applicable_violating': 'violated'}


def property_structure(prop):
    source = re.sub(r'(?m)//[^\n]*', '', prop.decode())
    match = re.fullmatch(r'\s*property\s*\{\s*define\s*\{([^{}]*)\}\s*Assertion\s*\{([^{}]*)\}\s*\}\s*', source)
    if not match:
        raise ValueError('Static scenarios require canonical Property definitions and assertions')
    atoms, assertions = {}, {}
    for line in filter(str.strip, match[1].split(';')):
        atom = re.fullmatch(rf'\s*({NAME})\s*=\s*\(({NAME}\.{NAME})\s*(==|!=|<=|>=|<|>)\s*(true|false|{NUMBER})\)\s*', line)
        if not atom or atom[1] in atoms:
            raise ValueError(f'Unsupported atomic predicate: {line.strip()}')
        literal = {'true': True, 'false': False}.get(atom[4])
        atoms[atom[1]] = (atom[2], atom[3], Decimal(atom[4]) if literal is None else literal)
    for line in filter(str.strip, match[2].split(';')):
        name, expression = map(str.strip, line.split(':', 1))
        if not re.fullmatch(NAME, name) or name in assertions:
            raise ValueError('Unsupported or duplicate assertion name')
        if not re.fullmatch(r'[\w\s!&|()]+', expression, re.ASCII):
            raise ValueError(f'Unsupported assertion: {name}')
        guard, duty = None, expression
        if expression.startswith('!('):
            end = matching(expression, 1, '(', ')')
            tail = expression[end + 1:].lstrip()
            if tail.startswith('||'):
                guard, duty = expression[2:end], tail[2:]
        assertions[name] = (logic(guard) if guard is not None else None, logic(duty))
    if not atoms or not assertions:
        raise ValueError('Scenario planning needs a nonempty Property')
    for guard, duty in assertions.values():
        for tree in (guard, duty):
            if tree and any(isinstance(node, ast.Name) and node.id not in atoms for node in ast.walk(tree)):
                raise ValueError('Assertion references an unknown atomic predicate')
    return atoms, assertions


def logic(expression):
    translated = expression.replace('&&', ' and ').replace('||', ' or ').replace('!', ' not ')
    try:
        tree = ast.parse(translated.strip(), mode='eval').body
    except SyntaxError as exc:
        raise ValueError('Unsupported Boolean Property expression') from exc
    if any(type(node) not in {ast.Name, ast.Load, ast.UnaryOp, ast.Not, ast.BoolOp, ast.And, ast.Or}
           for node in ast.walk(tree)):
        raise ValueError('Unsupported Boolean Property expression')
    return tree


def evaluate(tree, atoms):
    if tree is None:
        return True
    if isinstance(tree, ast.Name):
        return atoms[tree.id]
    if isinstance(tree, ast.UnaryOp):
        value = evaluate(tree.operand, atoms)
        return None if value is None else not value
    values = [evaluate(child, atoms) for child in tree.values]
    deciding = isinstance(tree.op, ast.Or)
    return deciding if deciding in values else None if None in values else not deciding


def literal(value, kind):
    if kind == 'boolean' and type(value) is bool:
        return str(value).lower()
    if kind in {'byte', 'short', 'int'} and type(value) is int:
        low, high = {'byte': (0, 255), 'short': (-32768, 32767), 'int': (-2147483648, 2147483647)}[kind]
        if low <= value <= high:
            return str(value)
    if kind == 'double' and type(value) in {float, int} and abs(value) <= 1.7976931348623157e308 and math.isfinite(value):
        rendered = format(Decimal(str(value)), 'f')
        return rendered if '.' in rendered else rendered + '.0'
    raise ValueError(f'Unsupported value {value!r} for {kind}')


def inventory(source):
    return index_inventory(parse_model(source.decode(), 'scenario.rebeca'))


def index_inventory(model):
    classes = {row['name']: row for row in model['reactive_classes']}
    actors = {row['name']: row for row in model['instances']}
    fields = {f'{actor}.{field["name"]}': field for actor, instance in actors.items()
              for field in classes[instance['class']]['state_variables']}
    return classes, actors, fields


def observations(report):
    return [*report.get('verification_inputs', []), *report.get('deferred_observations', [])]


def units_for(key, actors, report, external):
    actor, field = key.split('.')
    if key in external:
        return external[key]['requirement'].get('unit')
    assessments = [row for row in report.get('unit_assessments', [])
                   if (row['model_class'], row['model_field']) == (actors[actor]['class'], field)]
    units = {row['model_unit_normalized'] for row in assessments
             if row['compatibility'] in {'matching', 'convertible'}}
    return next(iter(units)) if len(units) == 1 and all(
        row['compatibility'] in {'matching', 'convertible'} for row in assessments) else None


def canonical_unit(text):
    entry = _UNITS.get(normalized(text)) if isinstance(text, str) else None
    return entry[1] if entry else None


def read_unit_assumptions(path):
    def unique_fields(pairs):
        result = {}
        for field, unit in pairs:
            if field in result:
                raise ValueError(f'Duplicate unit assumption: {field}')
            result[field] = unit
        return result

    data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_fields)
    if not isinstance(data, dict):
        raise ValueError('Unit assumptions must map Class.field to a unit')
    return data


def resolve_unit_assumptions(config, actors, fields, atoms, report, external):
    """Validate operator-supplied units against the existing Property and assessment."""
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ValueError('Unit assumptions must map Class.field to a unit')
    by_field = defaultdict(list)
    for target, op, cutoff in atoms.values():
        actor, field = target.split('.')
        by_field[f"{actors[actor]['class']}.{field}"].append((target, op, cutoff))

    resolved = {}
    for field, spelling in config.items():
        unit = canonical_unit(spelling)
        if not unit:
            raise ValueError(f'Unsupported assumed unit for {field}')
        predicates = by_field.get(field, [])
        if not predicates or any(target in external or fields[target]['type'] not in NUMERIC
                                 or fields[target].get('array_dimensions') or type(cutoff) is bool
                                 for target, _, cutoff in predicates):
            raise ValueError(f'Unit assumption requires an existing numeric Property field: {field}')
        owner, name = field.split('.')
        assessments = [row for row in report.get('unit_assessments', [])
                       if (row['model_class'], row['model_field']) == (owner, name)]
        declared = [fields[target].get('unit_evidence', {}).get('unit') for target, _, _ in predicates]
        declared.extend(row.get('model_unit_normalized') or row.get('model_unit') for row in assessments)
        if any(value is not None and canonical_unit(value) != unit for value in declared):
            raise ValueError(f'Unit assumption conflicts with existing evidence: {field}')
        if not assessments or any(
            row['compatibility'] != 'unknown' or row.get('conversion')
            or canonical_unit(row.get('regulatory_unit_normalized') or row.get('regulatory_unit')) != unit
            for row in assessments
        ):
            raise ValueError(f'Unit assumption requires unknown model units and a matching regulatory unit without conversion: {field}')
        for target, op, cutoff in predicates:
            if not any((comparison := row.get('comparison'))
                       and comparison.get('operator') == op and Decimal(comparison['literal']) == cutoff
                       for row in assessments):
                raise ValueError(f'Unit assumption cannot be applied to an unassessed Property comparison: {target}')
        resolved[field] = {'source': 'user_provided', 'assumed_unit': spelling, 'effective_unit': unit,
                           'original_unit_assessments': assessments}
    return resolved


def fresh_parameter(field, structure):
    parameter = f'colreg_scenario_{field}'
    if re.search(rf'\b{parameter}\b', structure):
        raise ValueError('Scenario constructor parameter collides with existing model code')
    return parameter


def planning_input(clause, source, prop, report, binding, refinement=None, *, unit_assumptions=None):
    """Project the full evidence onto the fields the planner can act on."""
    atoms, _ = property_structure(prop.encode())
    model = parse_model(source, 'synthesis/model.rebeca')
    structure, blocks = actor_blocks(source.encode())
    _, instances, actor_fields = index_inventory(model)
    assumed_units = resolve_unit_assumptions(
        unit_assumptions, instances, actor_fields, atoms, report,
        external_map(instances, report) if unit_assumptions else {},
    )
    selected = defaultdict(set)
    for target, _, _ in atoms.values():
        actor, field = target.split('.')
        selected[instances[actor]['class']].add(field)
    for row in observations(report):
        selected[row['requirement']['actor']['class']].update(
            {row['variable'], *(operand['field'] for operand in row.get('operands', []))})

    # Use extracted initializers and writes, with short source anchors for inspection.
    lines = source.splitlines()
    classes = []
    environment = set()
    for cls in model['reactive_classes']:
        names = selected.get(cls['name'])
        if not names:
            continue
        fields = {field['name']: field for field in cls['state_variables']}
        identifiers = set()
        while True:
            for name in names:
                field = fields[name]
                expressions = [field.get('declaration_initializer', ''),
                               field.get('constructor_initialization', {}).get('expression', '')]
                identifiers.update(re.findall(NAME, ' '.join(expressions)))
            dependencies = identifiers & fields.keys()
            if dependencies <= names:
                break
            names.update(dependencies)
        environment.update(identifiers)
        constructor = cls['constructor']
        if constructor is not None:
            block = next(member for member in blocks[cls['name']]
                         if (header := HEADER.fullmatch(member['header']))
                         and header['name'] == cls['name'] and not header['msgsrv'] and not header['rtype'])
            uses = Counter(re.findall(NAME, structure[block['begin'] + 1:block['end']]))
            constructor = {**constructor, 'state_writes': [
                row for row in constructor['state_writes'] if row['variable'] in names],
                'parameter_mentions_in_body': {row['name']: uses[row['name']]
                                               for row in constructor['parameters']}}
        actors = [row for row in instances.values() if row['class'] == cls['name']]
        for row in actors:
            for arg in row['constructor_arguments'].values():
                environment.update(re.findall(NAME, arg))
        messages = [{'name': m['name'], 'line': m['line'], 'state_writes': writes}
                    for m in cls['message_servers']
                    if (writes := [row for row in m['state_writes'] if row['variable'] in names])]
        helpers = [{'name': m['name'], 'line': m['line'], 'state_writes': writes}
                   for m in cls['helper_methods'] if (writes := sorted(names.intersection(m['state_writes'])))]
        declarations = [field for name, field in fields.items() if name in names]
        anchors = {field['line'] for field in declarations}
        anchors.update(field['constructor_initialization']['line'] for field in declarations
                       if 'constructor_initialization' in field)
        anchors.update(line for member in [*messages, *([constructor] if constructor else [])]
                       for row in member['state_writes'] for line in row['lines'])
        classes.append({'name': cls['name'], 'fields': declarations, 'constructor': constructor,
                        'instances': actors, 'message_writes': messages, 'helper_writes': helpers,
                        'source_lines': {line: lines[line - 1] for line in sorted(anchors)
                                         if len(lines[line - 1]) <= 240}})
    constants = {item['name']: item for item in model['environment_constants']}
    pending = environment & constants.keys()
    included = {}
    while pending:
        name = min(pending)
        pending.remove(name)
        included[name] = constants[name]
        pending.update((set(re.findall(NAME, str(constants[name]['expression']))) & constants.keys()) - included.keys())

    def unique(rows):
        return list({json.dumps(row, sort_keys=True): row for row in rows}.values())

    evidence = {key: report[key] for key in (
        'interpretation', 'open_assumptions', 'references', 'shared_definitions',
        'definition_dependencies', 'requirements', 'unit_assessments', 'blocked',
        'semantic_uncertainties', 'unresolved') if report.get(key)}
    relevant_bindings = []
    for row in binding.get('bindings', []):
        target = row['target']
        if target.get('variable') in selected.get(target.get('class'), ()):
            relevant_bindings.append(row)
    return {
        'clause': clause, 'property': prop, 'max_scenarios': 24,
        'model_evidence': {'source': model['source'], 'sha256': sha256(source.encode()).hexdigest(),
                           'limitations': model['limitations'],
                           'classes': classes, 'environment_constants': list(included.values())},
        'observations': unique([*observations(report), *((refinement or {}).get('accepted', []))]),
        'definition_bindings': unique([*report.get('definition_bindings', []), *binding.get('definition_bindings', [])]),
        'bindings': relevant_bindings, 'synthesis_evidence': evidence,
        **({'unit_assumptions': assumed_units} if assumed_units else {}),
    }


def isolated_constructor_input(parameter, body, original_body, value, target):
    mentions = re.findall(rf'\b{parameter}\b', body)
    if len(mentions) == 1:
        return True

    # Recognize standalone built-in assertions with a literal diagnostic.
    pattern = rf'(?<![^;{{}}])\s*assertion\s*\(\s*{parameter}\s*(?P<test>>=\s*1|>\s*0)\s*,(?P<message>\s*)\)\s*;'
    clean_body, _ = mask_source(original_body)
    assertions = [match for match in re.finditer(pattern, body)
                  if re.fullmatch(r'"(?:[^"\\\r\n]|\\[^\r\n])*"', clean_body[slice(*match.span('message'))].strip())]
    if len(mentions) != 1 + len(assertions) or value in ('true', 'false'):
        return False
    if any(not (Decimal(value) >= 1 if '=' in match['test'] else Decimal(value) > 0)
           for match in assertions):
        raise ValueError(f'Assignment violates constructor positivity assertion: {target}')
    return True


def materialize(source, assignments, report, relevant, *, assumed_units=None):
    """Static values enter only through vetted main arguments and constructor parameters."""
    classes, actors, fields = inventory(source)
    structure, blocks = actor_blocks(source)
    original = source.decode()
    newline = '\r\n' if '\r\n' in original else '\n'
    edits = []
    extra_parameters, setup, derived_setup = defaultdict(list), defaultdict(list), defaultdict(list)
    arguments = {actor: dict(row['constructor_arguments']) for actor, row in actors.items()}
    rows = observations(report)
    external = {}
    derived = set()
    for row in rows:
        owner = row['requirement']['actor']['class']
        targets = {f'{actor}.{row["variable"]}' for actor, instance in actors.items() if instance['class'] == owner}
        if not targets or not targets <= fields.keys() or any(fields[key]['type'] != row['type'] or
               any(k in fields[key] for k in ('constructor_initialization', 'declaration_initializer'))
               for key in targets):
            raise ValueError('Deferred observation does not match an uninitialized model field')
        if row['kind'] == 'independent':
            if external.keys() & targets:
                raise ValueError('Duplicate external observation')
            external.update(dict.fromkeys(targets, row))
        else:
            derived.update(targets)
    if not external.keys() <= assignments.keys():
        raise ValueError('Missing external observations: ' + ', '.join(sorted(external.keys() - assignments.keys())))
    if set(assignments) - (relevant | external.keys()) or derived & assignments.keys():
        raise ValueError('Assignment targets an unrelated, unknown, or derived field')

    ctor_blocks, introduced = {}, {}
    for owner, members in blocks.items():
        for block in members:
            header = HEADER.fullmatch(block['header'])
            if header and header['name'] == owner and not header['msgsrv'] and not header['rtype']:
                ctor_blocks[owner] = block

    for target, spec in assignments.items():
        actor, name = target.split('.')
        owner = actors[actor]['class']
        field = fields[target]
        if field.get('array_dimensions'):
            raise ValueError(f'Array assignment unsupported: {target}')
        value = literal(spec['value'], field['type'])
        assumed = (assumed_units or {}).get(f'{owner}.{name}')
        unit = None if field['type'] == 'boolean' else units_for(target, actors, report, external)
        supplied = spec.get('unit')
        if assumed:
            unit = assumed['effective_unit']
            supplied = canonical_unit(supplied)
        if supplied != unit or (field['type'] != 'boolean' and not unit):
            raise ValueError(f'Assignment requires an established matching unit: {target}')
        if target in external:
            continue
        init = field.get('constructor_initialization', {})
        baseline = init.get('per_instance', {}).get(actor, {})
        if baseline.get('resolved') and baseline['value'] == spec['value']:
            continue
        block = ctor_blocks.get(owner)
        expression = init.get('expression') or ''
        body = structure[block['begin'] + 1:block['end']] if block else ''
        params = {p['name']: p['type'] for p in classes[owner]['constructor']['parameters']} if block else {}
        assignment = re.search(rf'\b{name}\s*=\s*({re.escape(expression)})\s*;', body)
        if (not expression or not assignment or field.get('declaration_initializer') is not None
                or len(re.findall(rf'\b{name}\s*(?:=(?!=)|[+*/%&|^-]=|\+\+|--)', body)) != 1
                or re.search(rf'(?:\+\+|--)\s*\b{name}\b', body)):
            raise ValueError(f'Existing field lacks an isolated constructor input: {target}')
        if re.fullmatch(rf'true|false|{NUMBER}', expression):
            key = owner, name
            if key not in introduced:
                parameter = fresh_parameter(name, structure)
                introduced[key] = parameter
                extra_parameters[owner].append(f'{field["type"]} {parameter}')
                start, end = assignment.span(1)
                edits.append((block['begin'] + 1 + start, block['begin'] + 1 + end, parameter))
                for other, instance in actors.items():
                    if instance['class'] == owner:
                        arguments[other][parameter] = expression
            parameter = introduced[key]
        elif (params.get(expression) == field['type']
              and re.fullmatch(rf'true|false|{NUMBER}', arguments[actor][expression])
              and isolated_constructor_input(expression, body, original[block['begin'] + 1:block['end']],
                                             value, target)):
            parameter = expression
        else:
            raise ValueError(f'Existing field lacks an isolated literal constructor input: {target}')
        arguments[actor][parameter] = value

    seen = set()
    for row in rows:
        owner, name = row['requirement']['actor']['class'], row['variable']
        if (owner, name) in seen or owner not in ctor_blocks:
            raise ValueError('Deferred fields require unique declarations and an explicit constructor')
        seen.add((owner, name))
        declaration = next(b for b in blocks[owner] if b['header'] == 'statevars')
        if row['kind'] != 'independent':
            continue
        markers = list(re.finditer(rf'\b{row["type"]}\s+{name}\s*;[^\S\r\n]*({re.escape(EXTERNAL_STATE_MARKER)})',
                                  original[declaration['begin']:declaration['end']]))
        if len(markers) != 1:
            raise ValueError(f'Expected a unique external marker for {owner}.{name}')
        start, end = markers[0].span(1)
        edits.append((declaration['begin'] + start, declaration['begin'] + end, ''))
        if row['kind'] == 'independent':
            param = fresh_parameter(name, structure)
            extra_parameters[owner].append(f'{row["type"]} {param}')
            setup[owner].append(f'{name} = {param};')
            for actor, instance in actors.items():
                if instance['class'] == owner:
                    arguments[actor][param] = literal(assignments[f'{actor}.{name}']['value'], row['type'])
    for row in rows:
        if row['kind'] == 'independent':
            continue
        owner, name = row['requirement']['actor']['class'], row['variable']
        if row['combine'] not in {'all', 'any'} or not row['operands']:
            raise ValueError('Unsupported deferred relationship')
        pieces = []
        for item in row['operands']:
            field = item['field']
            if not re.fullmatch(NAME, field) or field == name or type(item['value']) is not bool:
                raise ValueError('Invalid deferred Boolean operand')
            operands = [key for key in fields if key.split('.')[1] == field
                        and actors[key.split('.')[0]]['class'] == owner]
            if not operands or any(fields[key]['type'] != 'boolean' or
                                   key not in external and not fields[key].get('constructor_initialization')
                                   for key in operands) or derived.intersection(operands):
                raise ValueError('Deferred relationships require initialized Boolean operands')
            writers = {write['variable'] for member in classes[owner]['message_servers']
                       for write in member['state_writes']}
            writers.update(write for member in classes[owner]['helper_methods']
                           for write in member['state_writes'])
            if field in writers:
                raise ValueError('Deferred relationships over runtime writes are outside static scenario support')
            pieces.append(field if item['value'] else '!' + field)
        join = ' && ' if row['combine'] == 'all' else ' || '
        block = ctor_blocks[owner]
        if re.search(r'\breturn\b', structure[block['begin']:block['end']]):
            raise ValueError('Deferred initialization needs a constructor that reaches its end')
        derived_setup[block['end']].append(f'{name} = {join.join(pieces)};')
    for owner, parameters in extra_parameters.items():
        block = ctor_blocks[owner]
        end = structure.rfind(')', block['header_start'], block['begin'])
        prefix = ', ' if classes[owner]['constructor']['parameters'] else ''
        edits.append((end, end, prefix + ', '.join(parameters)))
    for owner, statements in setup.items():
        block = ctor_blocks[owner]
        offset = block['begin'] + 1
        statements = statements + derived_setup.pop(offset, [])
        edits.append((offset, offset, newline + '    ' + (newline + '    ').join(statements) + newline))
    for offset, statements in derived_setup.items():
        edits.append((offset, offset, newline + '    ' + (newline + '    ').join(statements) + newline))
    main = re.search(r'\bmain\s*\{', structure)
    end = matching(structure, main.end() - 1, '{', '}')
    for actor, instance in actors.items():
        current = instance['constructor_arguments']
        updated = arguments[actor]
        if current == updated:
            continue
        owner = instance['class']
        match = re.search(rf'\b{owner}\s+{actor}\s*\([^)]*\)\s*:\s*\(', structure[main.end():end])
        if not match:
            raise ValueError(f'Cannot locate constructor arguments for {actor}')
        start = main.end() + match.end()
        close = matching(structure, start - 1, '(', ')')
        raw = original[start:close]
        if split_top_level(raw) != list(current.values()):
            raise ValueError(f'Constructor argument layout cannot be rewritten safely for {actor}')
        edits.append((start, close, ', '.join(updated.values())))
    for start, end, value in sorted(edits, reverse=True):
        original = original[:start] + value + original[end:]
    if EXTERNAL_STATE_MARKER in original:
        raise ValueError('Model contains an unaccounted external state marker')
    refined = original.encode()
    _, _, patched_fields = inventory(refined)
    for target, spec in assignments.items():
        actor = target.split('.')[0]
        initialized = patched_fields[target].get('constructor_initialization', {}).get('per_instance', {}).get(actor, {})
        actual = initialized.get('value')
        if not initialized.get('resolved') or actual != spec['value'] or (type(actual) is bool) != (type(spec['value']) is bool):
            raise ValueError(f'Patched constructor does not resolve the requested value: {target}')
    return refined


def initial_coverage(atoms, assertions, model, thresholds):
    classes, actors, fields = inventory(model)
    values = {}
    for target, field in fields.items():
        actor, name = target.split('.')
        ctor = classes[actors[actor]['class']]['constructor'] or {}
        writes = sum(row['count'] for row in ctor.get('state_writes', []) if row['variable'] == name)
        entry = field.get('constructor_initialization', {}).get('per_instance', {}).get(actor, {})
        if writes == 1 and entry.get('resolved'):
            value = entry['value']
            values[target] = value if type(value) is bool else Fraction(str(value))
        elif writes == 0 and type(field.get('declaration_initializer')) is str:
            raw = field['declaration_initializer']
            if raw in {'true', 'false'}:
                values[target] = raw == 'true'
            elif re.fullmatch(NUMBER, raw):
                values[target] = Fraction(raw)
    observed = set()
    atom_values = {}
    for name, (target, op, threshold) in atoms.items():
        value = values.get(target)
        if target not in fields:
            raise ValueError(f'Property references an unknown field: {target}')
        if value is None or isinstance(value, bool) != isinstance(threshold, bool):
            atom_values[name] = None
        else:
            atom_values[name] = COMPARE[op](value, threshold)
            if type(value) is bool:
                observed.add(f'{target}:{str(value).lower()}')
            else:
                observed.update(f'{name}@{boundary}:{relation(value, boundary)}'
                                for boundary in thresholds[name])
    for name, (guard, duty) in assertions.items():
        applicable = evaluate(guard, atom_values)
        if guard is not None and applicable is not None:
            observed.add(f'{name}:guard_{str(applicable).lower()}')
        outcome = evaluate(duty, atom_values)
        if applicable is True and outcome is not None:
            observed.add(f'{name}:' + ('compliant' if outcome else 'violating'))
        if applicable is True and outcome is True:
            observed.update(f'{name}:{label}:{i}' for label, branches in alternatives(duty, atom_values)
                            for i, branch in enumerate(branches, 1) if branch is True
                            and branches.count(False) == len(branches) - 1)
    return observed


def external_map(actors, report):
    return {f'{actor}.{row["variable"]}': row for row in report.get('verification_inputs', [])
            for actor, instance in actors.items() if instance['class'] == row['requirement']['actor']['class']}


def relation(value, threshold):
    return 'below' if value < threshold else 'above' if value > threshold else 'equal'


def alternatives(duty, values=None):
    """Enumerate ORs and optionally keep only branches relevant to a true duty."""
    disjunctions = [node for node in ast.walk(duty) if isinstance(node, ast.BoolOp)
                    and isinstance(node.op, ast.Or)]
    if values is None:
        return [(f'alternative_{i}', node.values) for i, node in enumerate(disjunctions, 1)]
    active = {duty}
    covered = []
    for node in ast.walk(duty):
        if node not in active or not isinstance(node, ast.BoolOp):
            continue
        outcomes = [evaluate(child, values) for child in node.values]
        if isinstance(node.op, ast.Or):
            if outcomes.count(False) != len(outcomes) - 1:
                continue
            covered.append((f'alternative_{disjunctions.index(node) + 1}', outcomes))
        active.update(child for child, outcome in zip(node.values, outcomes) if outcome is True)
    return covered


def prepare(plan, clause, source, prop, report, *, unit_assumptions=None):
    validate(plan, json.loads(SCHEMA.read_text()))
    if report.get('model_sha256') != sha256(source).hexdigest():
        raise ValueError('Synthesis report does not match the scenario baseline model')
    _, actors, fields = inventory(source)
    external = external_map(actors, report)
    atoms, assertions = property_structure(prop)
    for target, _, _ in atoms.values():
        if target not in fields:
            raise ValueError(f'Property references an unknown field: {target}')
    assumed_units = resolve_unit_assumptions(unit_assumptions, actors, fields, atoms, report, external)
    thresholds = {}
    for name, (target, op, cutoff) in atoms.items():
        if type(cutoff) is bool:
            continue
        actor, field = target.split('.')
        assumed = assumed_units.get(f"{actors[actor]['class']}.{field}")
        matches = set()
        for assessment in report.get('unit_assessments', []):
            comparison = assessment.get('comparison') or {}
            if ((assessment['model_class'], assessment['model_field']) != (actors[actor]['class'], field)
                    or 'literal' not in comparison or Decimal(comparison['literal']) != cutoff):
                continue
            if assumed and comparison.get('operator') == op:
                matches.add(Fraction(str(assessment['regulatory_value'])))
            elif assessment['compatibility'] in {'matching', 'convertible'}:
                conversion = assessment.get('conversion') or {}
                matches.add(Fraction(conversion.get('exact_threshold', str(assessment['regulatory_value']))))
        if target in external and units_for(target, actors, report, external) and not matches:
            matches.add(Fraction(cutoff))
        thresholds[name] = matches if assumed or units_for(target, actors, report, external) else set()
    wanted = set()
    unresolved = list(plan['unresolved'])
    for key in ('unresolved', 'semantic_uncertainties', 'open_assumptions'):
        if report.get(key):
            unresolved.append(f'Baseline Synthesis records {key}; see synthesis/report.json')
    if any(row.get('semantic_review') for row in report.get('verification_inputs', [])):
        unresolved.append('External observations retain their recorded semantic Verification requirements')
    for name, (target, _, cutoff) in atoms.items():
        if type(cutoff) is bool:
            wanted.update({f'{target}:true', f'{target}:false'})
        elif thresholds[name]:
            wanted.update(f'{name}@{threshold}:{side}' for threshold in thresholds[name]
                          for side in ('below', 'equal', 'above'))
        else:
            unresolved.append(f'{name}: numeric boundary coverage requires a grounded unit and exact regulatory threshold')
    for name, (guard, duty) in assertions.items():
        wanted.update({f'{name}:compliant', f'{name}:violating'})
        if guard is not None:
            wanted.update({f'{name}:guard_true', f'{name}:guard_false'})
        for label, branches in alternatives(duty):
            wanted.update(f'{name}:{label}:{i}' for i in range(1, len(branches) + 1))
    seen_ids, seen_models, covered, cases = set(), set(), set(), []
    for case in plan['scenarios']:
        name = case['id']
        if name in seen_ids or not case['reason'].strip() or not case['source_quote'].strip() or case['source_quote'] not in clause:
            raise ValueError(f'{name}: duplicate ID or missing exact source evidence/rationale')
        seen_ids.add(name)
        try:
            model = materialize(source, case['assignments'], report, {atom[0] for atom in atoms.values()},
                                assumed_units=assumed_units)
        except ValueError as exc:
            raise ValueError(f'{name}: {exc}') from exc
        if model in seen_models:
            raise ValueError(f'{name}: scenario duplicates another materialized model')
        seen_models.add(model)
        goals = initial_coverage(atoms, assertions, model, thresholds) & wanted
        covered.update(goals)
        cases.append((case, model, sorted(goals)))
    return cases, {'scope': 'initial_constructor_values_only', 'covered': sorted(covered),
                   'missing': sorted(wanted - covered), 'unresolved': unresolved,
                   'runtime_guard_reachability': 'not_measured',
                   **({'unit_assumptions': assumed_units} if assumed_units else {})}


def execute(cases, coverage, prop, jar, rule, output, gate, *,
            checker_timeout=DEFAULT_CHECKER_TIMEOUT, retry_timeout=DEFAULT_RETRY_TIMEOUT):
    """Save normal gate results per case and keep checker work in a separate directory."""
    initial_coverage = dict(coverage)
    runtime_reachability = initial_coverage.pop('runtime_guard_reachability')
    summary = {'property_sha256': sha256(prop.read_bytes()).hexdigest(),
               'coverage': {'metric': 'initial_state_coverage', **initial_coverage},
               'runtime_guard_reachability': runtime_reachability,
               'checker_timeouts': {'baseline_seconds': checker_timeout, 'retry_seconds': retry_timeout},
               'optional_checks': {'vacuity': 'disabled', 'mutation': 'disabled'}, 'scenarios': []}
    work = output / 'scenario_verification'
    work.mkdir()
    for case, model, goals in cases:
        name = case['id']
        folder = work / name
        folder.mkdir()
        target = folder / 'model.rebeca'
        target.write_bytes(model)
        model_hash = sha256(model).hexdigest()
        with TemporaryDirectory(prefix='checker-', dir=output) as scratch:
            result = gate(jar=str(jar), model=str(target), property_file=str(prop),
                          rule_id=rule, output_dir=scratch, skip_vacuity=True, skip_mutation=True,
                          model_out_timeout_seconds=checker_timeout,
                          model_out_retry_timeout_seconds=retry_timeout)
            artifacts = Path(scratch) / 'rmc'
            for filename in ('model_result.xml', 'model_result.retry.xml', 'rmc_stderr.log', 'compile_stderr.log'):
                path = artifacts / filename
                if path.is_file():
                    (folder / filename).write_bytes(path.read_bytes())
            details = result.get('rmc_details', {})
            retry = details.get('checker_retry')
            for attempt, filename in ((details, 'model_result.xml'), (retry or {}, 'model_result.retry.xml')):
                artifact = attempt.get('result_artifact', {})
                if 'path' in artifact:
                    artifact['path'] = (f'scenario_verification/{name}/{filename}'
                                        if (folder / filename).is_file() else None)
        if sha256(prop.read_bytes()).hexdigest() != summary['property_sha256']:
            raise ValueError('Property changed during scenario verification')
        status = result['verification_status']
        expected = EXPECTED.get(case['expected'])
        summary['scenarios'].append({'id': name, 'source_expectation': case['expected'], 'checker_status': status,
                                     'matches_expectation': status == expected if expected and status in
                                     {'satisfied', 'violated'} else None, 'initial_coverage': goals,
                                     'baseline_checker_status': details.get('baseline_verification_status', status),
                                     'retry_checker_status': retry['verification_status'] if retry else None,
                                     'effective_checker_status': status, 'model_sha256': model_hash,
                                     'phase_seconds': details.get('phase_seconds', {}),
                                     'retry_checker_seconds': retry.get('checker_seconds') if retry else None,
                                     'result': f'scenario_verification/{name}/result.json'})
        (folder / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    counts = Counter(row['checker_status'] for row in summary['scenarios'])
    summary['checker_status_counts'] = dict(counts)
    summary['baseline_checker_status_counts'] = dict(Counter(
        row['baseline_checker_status'] for row in summary['scenarios']))
    complete = (counts and counts.keys() <= {'satisfied', 'violated'} and not coverage['missing']
                and not coverage['unresolved'] and not any(row['matches_expectation'] is False
                                                         for row in summary['scenarios']))
    summary['status'] = 'completed' if complete else 'partial'
    (work / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8', newline='\n')
    return {path.relative_to(output).as_posix(): path for path in work.rglob('*') if path.is_file()}
