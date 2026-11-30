"""Compile a reviewed, source-bound scenario into a one-shot state extension."""
from itertools import product
import json
import math
import operator
from pathlib import Path
import re

from jsonschema import validate

from scripts.extraction.rebeca_extractor import ASSIGN, matching
from scripts.synthesis.apply_model_patches import digest
from scripts.synthesis.refinement import insertion_sites
from scripts.synthesis.atomic_property import AtomicPredicates

SCHEMA = Path(__file__).resolve().parents[2] / 'schemas/scenario-refinement.schema.json'
COMPARE = {'==': operator.eq, '!=': operator.ne, '>': operator.gt, '>=': operator.ge,
           '<': operator.lt, '<=': operator.le}


def literal(value):
    return json.dumps(value)


def valid_value(value, datatype):
    return type(value) is bool if datatype == 'boolean' else type(value) is int and -(2**31) <= value < 2**31


def descendants(statement, statements):
    visited = set()
    pending = list(statement['applies_when'])
    while pending:
        sid = pending.pop()
        if sid not in visited:
            visited.add(sid)
            pending.extend(statements[sid]['applies_when'])
    return visited


def load_plan(spec, regulation, extraction, binding, model, source):
    validate(spec, json.loads(SCHEMA.read_text()))
    if (spec['rule_id'] != extraction['rule_id'] or spec['colreg_sha256'] != digest(regulation)
            or spec['model_sha256'] != digest(source)):
        raise ValueError('Scenario does not match the selected rule or source hashes')
    regulation = regulation.decode('utf-8-sig')
    target = spec['target']
    cls = next((c for c in model['reactive_classes'] if c['name'] == target['class']), None)
    if not cls:
        raise ValueError('Scenario target class does not exist')
    fields = {v['name']: v for v in cls['state_variables']}
    selector = fields.get(target['selector'], {})
    values = selector.get('constructor_initialization', {}).get('per_instance', {})
    if (selector.get('type') not in ('byte', 'int') or selector.get('array_dimensions')
            or not values.get(target['actor'], {}).get('resolved')
            or not all(v['resolved'] and type(v['value']) is int and -128 <= v['value'] <= 127 for v in values.values())):
        raise ValueError('Scenario actor needs a resolved small integer constructor selector')
    selector_value = values[target['actor']]['value']
    if sum(v['value'] == selector_value for v in values.values()) != 1:
        raise ValueError('Scenario selector does not uniquely select an actor')
    structure, sites = insertion_sites(source)
    if target['class'] not in sites:
        raise ValueError('Scenario target needs a state block and a constructor')
    _, begin, end = sites[target['class']]
    ctor = structure[begin:end]
    if re.search(r'\bself\s*\.', ctor):
        raise ValueError('Scenario requires a constructor with no existing self sends')
    selector_name = target['selector']
    if (sum(m['name'] == selector_name for m in ASSIGN.finditer(ctor)) != 1
            or re.search(rf'(?:\.|\+\+|--)\s*\b{selector_name}\b|\b{selector_name}\s*(?:[&|^]|[<>]{{2,3}})=', ctor)):
        raise ValueError('Scenario selector must have a single simple constructor assignment')
    parameter = selector['constructor_initialization']['expression']
    if any(m['name'] == parameter for m in ASSIGN.finditer(ctor)) or (
        re.fullmatch(r'\w+', parameter) and re.search(rf'(?:\+\+|--)\s*\b{parameter}\b', ctor)
    ):
        raise ValueError('Scenario selector may not depend on a reassigned constructor parameter')
    # Main passes direct typed decimal literals for selectors used by this template.
    if re.fullmatch(r'[A-Za-z_]\w*', parameter):
        parameters = {p['name']: p for p in cls['constructor']['parameters']}
        if parameter not in parameters or parameters[parameter]['type'] != selector['type']:
            raise ValueError('Scenario selector parameter must have the selector type')
        for actor in model['instances']:
            if actor['class'] == target['class'] and not re.fullmatch(
                r'-?(?:0|[1-9][0-9]*)', actor['constructor_arguments'][parameter]
            ):
                raise ValueError('Scenario selector requires literal constructor arguments')
    else:
        raise ValueError('Scenario selector requires a constructor argument')

    variables = {v['name']: v for v in spec['variables']}
    ready, handler = f"sc_{spec['id']}_ready", f"sc_{spec['id']}_sample"
    names = {'sc_' + name for name in variables} | {ready, handler}
    if (len(variables) != len(spec['variables']) or len(names) != len(variables) + 2
            or variables.keys() & fields.keys()
            or any(re.search(rf'\b{name}\b', structure) for name in names)):
        raise ValueError('Scenario identifier collision')
    for v in variables.values():
        if v['source'] not in regulation:
            raise ValueError('Scenario variable citation is not in the selected regulation')
        if (not all(valid_value(x, v['type']) for x in [*v['domain'], *v['choices'], v['initial']])
                or set(v['choices']) | {v['initial']} != set(v['domain'])):
            raise ValueError('Scenario values must exactly describe the typed initial and sampled domain')
    if math.prod(len(v['choices']) for v in variables.values()) > 16:
        raise ValueError('Scenario exceeds sixteen sampled combinations')

    def datatype(predicate):
        name = predicate['field']
        var = variables.get(name)
        if var:
            result = var['type']
            if predicate['value'] not in var['domain']:
                raise ValueError('Scenario comparison is outside its reviewed domain')
        elif name in fields and not fields[name]['array_dimensions']:
            result = fields[name]['type']
        else:
            raise ValueError('Scenario predicate refers to an unknown scalar field')
        if (result not in ('boolean', 'byte', 'int') or not valid_value(predicate['value'], result)
                or (result == 'boolean' and predicate['operator'] not in ('==', '!='))):
            raise ValueError('Ill-typed scenario predicate')
        return result

    for note in spec['assumptions']:
        if note['source'] not in regulation:
            raise ValueError('Scenario assumption citation is not in the selected regulation')

    statements = {s['id']: s for s in extraction['extraction']['statements']}
    exceptions = [s for s in statements.values() if s['role'] == 'exception']
    entity_targets = {b['entity']: b['target'] for b in binding['bindings'] if b['kind'] == 'entity'}
    checks, rejected = {}, []
    for check in spec['checks']:
        for note in [*check['dependencies'], *check['exceptions'], check]:
            if note['source'] not in regulation:
                raise ValueError('Scenario check citation is not in the selected regulation')
        obligation = check['obligation']
        if obligation['field'] not in variables or obligation in check['guards']:
            raise ValueError('Scenario obligation must constrain a new field independently of its guard')
        datatype(obligation)
        for guard in check['guards']:
            datatype(guard)
        combinations = (dict(zip(variables, values)) for values in product(*(v['choices'] for v in variables.values())))

        def holds(predicate, assignment):
            return COMPARE[predicate['operator']](assignment[predicate['field']], predicate['value'])

        if not any(all(holds(g, assignment) for g in check['guards'] if g['field'] in variables)
                   and not holds(obligation, assignment) for assignment in combinations):
            raise ValueError('Scenario makes its guard impossible or forces its obligation by construction')

        def covered(statement, notes):
            return any(note['source'] in statement['source_text'] for note in notes)

        matches = [s for s in statements.values() if s['role'] == 'obligation'
                   and check['source'] in s['source_text']]
        if len(matches) != 1:
            rejected.append({'source': check['source'], 'reason': 'No unique extracted obligation for this citation'})
            continue
        statement = matches[0]
        sid = statement['id']
        if sid in checks:
            raise ValueError('Duplicate scenario check')
        parents = descendants(statement, statements)
        if any(len(statements[parent]['subjects']) > 1 for parent in parents):
            rejected.append({'source': check['source'], 'reason': 'Scenario applicability requires an explicit participant relation'})
            continue
        if any(s['source_text'] not in regulation for s in
               [statement, *(statements[p] for p in parents), *exceptions]):
            raise ValueError('Scenario extraction citations must match the original regulation')
        missing = [p for p in sorted(parents) if not covered(statements[p], check['dependencies'])]
        missing.extend(s['id'] for s in exceptions if not covered(s, check['exceptions']))
        if missing:
            rejected.append({'source': check['source'], 'reason': 'Unreviewed dependency or exception', 'statements': missing})
            continue
        owners = [entity_targets.get(s, {}) for s in statement['subjects']]
        if len(owners) != 1 or owners[0].get('class') != target['class'] or target['actor'] not in owners[0]['instances']:
            rejected.append({'source': check['source'], 'reason': 'Scenario actor lacks a matching participant binding'})
            continue
        v = variables[obligation['field']]
        if statement['operator'] is not None:
            if (type(obligation['value']) is not type(statement['value'])
                    or (obligation['operator'], obligation['value'], v['unit'])
                       != (statement['operator'], statement['value'], statement['unit'])):
                raise ValueError('Scenario must preserve the extracted comparison and unit')
        elif v['type'] != 'boolean' or v['unit'] is not None:
            raise ValueError('A qualitative obligation requires a Boolean interpretation')
        checks[sid] = {**check, 'statement': sid, 'statement_source': statement['source_text'],
                       'context': sorted(parents), 'exception_statements': [s['id'] for s in exceptions]}
    used = {p['field'] for c in spec['checks'] for p in [*c['guards'], c['obligation']] if p['field'] in variables}
    if used != variables.keys():
        raise ValueError('Every scenario variable must be used by a supported check')
    return {'spec': spec, 'selector_value': selector_value, 'checks': checks, 'rejected': rejected,
            'ready': ready, 'handler': handler}


def property_parts(plan, generated):
    actor = plan['spec']['target']['actor']
    new = {v['name'] for v in plan['spec']['variables']}
    atoms = AtomicPredicates()
    labels = {}
    for sid in sorted(generated):
        check = plan['checks'][sid]
        def atom(predicate):
            name = predicate['field']
            field = 'sc_' + name if name in new else name
            return atoms.name(actor, field, predicate['operator'], literal(predicate['value']))
        ready = atoms.name(actor, plan['ready'], '==', 'true')
        guards = [ready, *(atom(g) for g in check['guards'])]
        rhs = atom(check['obligation'])
        label = f'scenario_{sid}_{actor}'
        labels[label] = {'statement': sid, 'source': check['statement_source'], 'actor': actor,
                         'guard': ' && '.join(guards), 'obligation': rhs,
                         'dependencies': check['dependencies'], 'exceptions': check['exceptions'],
                         'limitation': check['limitation']}
    return atoms.definitions, labels


def render(plan, generated):
    if not generated:
        return ''
    atoms, labels = property_parts(plan, generated)
    definitions = ''.join(f'    {name} = ({expr});\n' for name, expr in atoms.items())
    assertions = ''.join(f"    {name}: !({c['guard']}) || {c['obligation']};\n" for name, c in labels.items())
    scope = ''.join('// ' + ' '.join(a['reason'].split()) + '\n' for a in plan['spec']['assumptions'])
    return ('// Reviewed scenario abstraction; see report.json for scope and evidence.\n' + scope
            + 'property {\n  define {\n' + definitions + '  }\n  Assertion {\n' + assertions + '  }\n}\n')


def used_variables(plan, generated):
    checks = (plan['checks'][sid] for sid in generated)
    fields = {p['field'] for c in checks for p in [*c['guards'], c['obligation']]}
    return [v for v in plan['spec']['variables'] if v['name'] in fields]


def patches(source, plan, generated):
    target = plan['spec']['target']
    classname = target['class']
    variables = used_variables(plan, generated)
    ready, handler = plan['ready'], plan['handler']
    structure, sites = insertion_sites(source)
    state, _, constructor = sites[classname]
    class_open = re.search(rf'\breactiveclass\s+{classname}\s*\([^)]*\)\s*\{{', structure).end() - 1
    class_end = matching(structure, class_open, '{', '}')
    decl = [f"{v['type']} sc_{v['name']};" for v in variables] + [f'boolean {ready};']
    init = [f"sc_{v['name']} = {literal(v['initial'])};" for v in variables]
    init += [f'{ready} = false;',
             f"if ({target['selector']} == {plan['selector_value']}) {{",
             f'    self.{handler}() after(1);', '}']
    body = []
    for v in variables:
        alternatives = ', '.join(map(literal, v['choices']))
        choice = f'?({alternatives})' if len(v['choices']) > 1 else alternatives
        body.append(f"    sc_{v['name']} = {choice};")
    body += [f'    {ready} = true;']
    text = source.decode()
    newline = '\r\n' if '\r\n' in text else '\n'
    sections, changes = [], []
    for name, end, lines in [('state', state, decl), ('constructor', constructor, init),
                             ('handler', class_end, [f'msgsrv {handler}() {{', *body, '}'])]:
        line_start = text.rfind('\n', 0, end) + 1
        prefix = text[line_start:end]
        indent = re.match(r'[ \t]*', prefix)[0]
        start = end - (len(prefix) - len(prefix.rstrip(' \t')))
        old = text[start:end + 1]
        beginning = newline if prefix.strip() else ''
        new = beginning + ''.join(indent + '    ' + line + newline for line in lines) + indent + '}'
        sha = digest(old.encode())
        section_id = f'{classname}:scenario-{name}'
        offset = len(text[:start].encode())
        sections.append({'id': section_id, 'start': offset, 'end': offset + len(old.encode()), 'sha256': sha})
        changes.append({'section_id': section_id, 'section_sha256': sha, 'old': old, 'new': new,
                        'reason': f"Reviewed scenario {plan['spec']['id']}: {name}"})
    return sections, changes


def validate_materialized(plan, generated, inventory):
    target = plan['spec']['target']
    cls = next(c for c in inventory['reactive_classes'] if c['name'] == target['class'])
    fields = {v['name']: v for v in cls['state_variables']}
    handler = next((m for m in cls['message_servers'] if m['name'] == plan['handler']), None)
    variables = [(f"sc_{v['name']}", v) for v in used_variables(plan, generated)]
    ready = {'type': 'boolean', 'initial': False, 'choices': [True], 'domain': [False, True],
             'concept': 'Scenario sample readiness', 'meaning': 'True after the one-shot transition',
             'assumption': 'Pre-sampling placeholder values are outside the assertion scope.', 'unit': None}
    variables.append((plan['ready'], ready))
    expected = {name for name, _ in variables}
    if (handler is None or handler['parameters']
            or {w['variable'] for w in handler['state_writes']} != expected
            or any(w['count'] != 1 or w['operators'] != ['='] for w in handler['state_writes'])):
        raise ValueError('Scenario handler failed structural validation')
    for name, v in variables:
        field = fields[name]
        if (field['type'] != v['type'] or field['array_dimensions']
                or field.get('constructor_initialization', {}).get('expression') != literal(v['initial'])):
            raise ValueError('Scenario declaration or initialization failed structural validation')
    return [{**v, 'target': {**target, 'variable': name}, 'origin': 'scenario_assumption',
             'update': f"One {plan['handler']} message after 1 model time unit on {target['actor']}; then held",
             'property_effect': ('Gates assertions until sampling' if name == plan['ready'] else
                                 'Contributes to a reviewed assertion antecedent or consequent')}
            for name, v in variables]
