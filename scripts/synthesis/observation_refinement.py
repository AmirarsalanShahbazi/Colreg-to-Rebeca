"""Plan actor-local observations and externally controlled state before rebinding."""
import json
from collections import Counter, defaultdict
from pathlib import Path
import re

from jsonschema import validate

from scripts.binding.semantic_binding import compact_inventory, definition_groundings, evaluate_reuse
from scripts.binding.units import numeric_statement
from scripts.extraction.colreg_contract import expression_leaves, validate_compounds
from scripts.extraction.rebeca_extractor import HEADER, ID, parse_model
from scripts.extraction.shared_definitions import definition_dependencies
from scripts.synthesis.apply_model_patches import apply_patches, digest
from scripts.synthesis.refinement import actor_blocks, plan_refinements
from verification.utils import EXTERNAL_STATE_MARKER, requires_verification_inputs

SCHEMA = Path(__file__).resolve().parents[2] / 'schemas/model-refinement.schema.json'


def explicit_boolean_statement(statement):
    """True for explicit Boolean equality/inequality conditions (e.g. `== false`)."""
    return (statement.get('operator') in ('==', '!=')
            and type(statement.get('value')) is bool
            and statement.get('unit') is None)


def prepare(colreg, binding, inventory, source):
    extraction = colreg['extraction']
    statements = {s['id']: (i, s) for i, s in enumerate(extraction['statements'])}
    definitions = definition_dependencies(extraction)
    index = {d['id']: i for i, d in enumerate(extraction.get('definitions', []))}
    owners = validate_compounds({sid: statement for sid, (_, statement) in statements.items()})
    slots = defaultdict(dict)
    for row in binding['bindings']:
        if row['kind'] == 'concept':
            for sid in row['statement_ids']:
                if sid in owners:
                    slots[owners[sid]].update(row.get('object_slots', {}))
    for sid in owners:
        known = slots[owners[sid]]
        for role in statements[sid][1].get('object_roles', []):
            if role not in known:
                slot = role
                while slot in known.values():
                    slot += '_external'
                known[role] = slot
    needed = set()

    def visit(sid):
        if sid not in needed:
            needed.add(sid)
            statement = statements[sid][1]
            if 'expression' in statement:
                for leaf in expression_leaves(statement['expression']):
                    visit(leaf)
            for parent in statement['applies_when']:
                visit(parent)

    duties = [s for _, s in statements.values() if s['role'] in ('obligation', 'prohibition')]
    for duty in duties:
        visit(duty['id'])
    # An unresolved exception can also block a duty.
    for _, statement in statements.values():
        if statement['role'] == 'exemption' or (
            statement['role'] == 'exception' and any(s['concept'] == statement['concept'] for s in duties)
        ):
            visit(statement['id'])

    _, missing = definition_groundings(binding, colreg, inventory)
    reviews, reuse_blockers = evaluate_reuse(binding, colreg, inventory)
    fixed, _ = plan_refinements(colreg, binding, inventory, source)
    fixed_ids = {sid for row in fixed for sid in row['statement_ids']}
    actors = {row['entity']: row['target'] for row in binding['bindings'] if row['kind'] == 'entity'}
    unresolved = {sid: row['reason'] for row in binding['unresolved_concepts']
                  if row['kind'] == 'concept' for sid in row['statement_ids']}
    targets = {}
    unavailable = {}
    concept_groups = defaultdict(list)
    for sid in sorted(needed):
        position, statement = statements[sid]
        if 'expression' in statement or statement['role'] == 'exemption':
            continue
        subject, = statement['subjects'] if len(statement['subjects']) == 1 else (None,)
        if sid in missing:
            definition = definitions[sid]
            choices = [(c['id'], f'/extraction/definitions/{index[definition["id"]]}/components/{i}',
                        c['source_text'])
                       for i, c in enumerate(definition['components']) if c['id'] in missing[sid]]
        elif sid in unresolved and sid not in fixed_ids:
            choices = [(None, f'/extraction/statements/{position}', unresolved[sid])]
        else:
            continue
        for component, pointer, reason in choices:
            key = f'{sid}.{component}' if component else sid
            qualitative = component or all(statement[k] is None for k in ('operator', 'value', 'unit'))
            explicit_bool = not component and explicit_boolean_statement(statement)
            is_boolean = qualitative or explicit_bool
            if subject not in actors or not (is_boolean or numeric_statement(statement)):
                unavailable[key] = 'Refinement requires one bound participant and a supported scalar target'
                continue
            entry = {'statement_id': sid, 'component_id': component, 'entity': subject,
                     'actor': actors[subject], 'source_pointer': pointer, 'reason': reason,
                     'value_kind': 'boolean' if is_boolean else 'numeric',
                     'unit': statement['unit'] if not is_boolean else None}
            if component is None:
                entry['qualitative_statement_ids'] = [sid] if qualitative else []
            review_key = sid, subject, component
            if review_key in reviews:
                entry['reuse_review'] = reviews[review_key]
            if review_key in reuse_blockers:
                entry['external_input_blocker'] = reuse_blockers[review_key]
            if sid in owners:
                entry['compound_statement_id'] = owners[sid]
                entry['object_slots'] = {role: slots[owners[sid]][role]
                                         for role in statement.get('object_roles', [])}
            if component is None and sid not in owners:
                concept_groups[(subject, statement['concept'])].append((key, entry))
            else:
                targets[key] = entry
    for (subject, concept), items in concept_groups.items():
        if len(items) == 1:
            key, entry = items[0]
            entry['statement_ids'] = [entry['statement_id']]
            targets[key] = entry
            continue
        kinds = {(entry['value_kind'], entry['unit']) for _, entry in items}
        if len(kinds) != 1:
            for key, _ in items:
                unavailable[key] = (
                    f'Conflicting value kinds or units share concept ({subject}, {concept})')
            continue
        primary_key, primary = items[0]
        all_sids = [entry['statement_id'] for _, entry in items]
        all_qual_sids = [sid for _, entry in items for sid in entry.get('qualitative_statement_ids', [])]
        all_pointers = [entry['source_pointer'] for _, entry in items]
        all_reasons = list(dict.fromkeys(entry['reason'] for _, entry in items))
        merged_entry = {
            **primary,
            'statement_ids': all_sids,
            'qualitative_statement_ids': all_qual_sids,
            'source_pointers': all_pointers,
            'reason': '; '.join(all_reasons),
        }
        if 'external_input_blocker' not in merged_entry:
            for _, entry in items[1:]:
                if 'external_input_blocker' in entry:
                    merged_entry['external_input_blocker'] = entry['external_input_blocker']
                    break
        targets[primary_key] = merged_entry

    projection = compact_inventory(inventory)
    names = {entry['actor']['class'] for entry in targets.values()}
    lines = source.decode('utf-8').splitlines()
    evidence = {}
    for ci, cls in enumerate(inventory['reactive_classes']):
        if cls['name'] not in names:
            continue
        runtime_writes = defaultdict(set)
        for method in cls['message_servers']:
            for write in method['state_writes']:
                runtime_writes[write['variable']].update(write['lines'])
        for vi, field in enumerate(cls['state_variables']):
            if field['type'] == 'boolean' and not field['array_dimensions']:
                line = field['line']
                context = set(runtime_writes[field['name']])
                if re.search(rf'\b{re.escape(field["name"])}\b\s*(?:=[^;]*)?;\s*(?://|/\*)',
                             lines[line - 1]):
                    context.add(line)
                evidence[f'/reactive_classes/{ci}/state_variables/{vi}'] = {
                    'class': cls['name'], 'field': field['name'], 'line': line, 'text': lines[line - 1],
                    'support': [lines[number - 1].strip() for number in sorted(context)],
                }
    return {'colreg': colreg, 'binding': binding, 'inventory': projection, 'targets': targets,
            'unavailable': unavailable, 'evidence': evidence, 'source_sha256': digest(source)}


def class_blocks(source):
    structure, actors = actor_blocks(source)
    classes = {}
    for name, blocks in actors.items():
        state = next((b for b in blocks if b['header'].strip() == 'statevars'), None)
        methods = [(h, b) for b in blocks if (h := HEADER.fullmatch(b['header']))]
        constructors = [b for h, b in methods if h['name'] == name and not h['rtype'] and not h['msgsrv']]
        entries = constructors + [b for h, b in methods if h['msgsrv']]
        classes[name] = state, entries, constructors, methods
    return structure, classes


def observation_sites(classname, classes, structure, fields, policy):
    state, entries, constructors, methods = classes[classname]
    if state is None or len(constructors) != 1:
        raise ValueError('Observation requires statevars and a single constructor')
    # Reject code shapes that can bypass an instrumented exit or mutate an
    # observed field through another actor. Delays can expose intermediate state.
    operands = '|'.join(map(re.escape, fields))
    if re.search(rf'\.\s*(?:{operands})\b', structure):
        raise ValueError('Qualified access to an observation operand is unsupported')
    if policy == 'constructor_only':
        if any(re.search(rf'\b(?:{operands})\b', structure[b['begin'] + 1:b['end']])
               for _, b in methods if b not in constructors):
            raise ValueError('Constructor-only observation operands must be unused by runtime code')
        entries = constructors
    for header, block in methods:
        body = structure[block['begin'] + 1:block['end']]
        if re.search(r'\bdelay\s*\(', body) or (block in entries and re.search(r'\breturn\b', body)):
            raise ValueError('A delay or early return prevents safe observation at message exit')
        if block not in entries:
            if re.search(rf'\b(?!self\b){ID}\s*\.\s*{re.escape(header["name"])}\s*\(', structure):
                raise ValueError('Qualified helper calls prevent safe observation at message exit')
            continue
        # Use the conservative scalar declaration grammar from the extractor.
        # Declared names are checked even in inner scopes.
        local = rf'\b(?:int|byte|double|boolean|float|long|short|char|String)\b[^;{{}}]*\b(?:{operands})\b'
        typed = rf'\b{ID}\s+\b(?:{operands})\b'
        if (re.search(rf'\b(?:{operands})\b', header['params'])
                or re.search(local, body) or re.search(typed, body)):
            raise ValueError('An observation operand may be shadowed at an update site')
    return state['end'], [b['end'] for b in entries]


def inconclusive_candidates(target):
    return {row['field']: row['evidence'] for row in target.get('reuse_review', {}).get('candidates', [])
            if row['disposition'] == 'inconclusive'}


def validate_semantic_review(plan, target):
    """Require a distinct, traceable observation before allowing an inconclusive match."""
    expected = inconclusive_candidates(target)
    review = plan.get('semantic_review')
    if not expected:
        if review is not None:
            raise ValueError('Semantic review does not correspond to an inconclusive candidate')
        return
    if review is None:
        raise ValueError('Semantic reuse remains unresolved for ' + ', '.join(sorted(expected))
                         + '; a distinct observation and Verification requirement need evidence')
    rows = review['candidates']
    if len(rows) != len(expected) or {r['field']: r['evidence'] for r in rows} != expected:
        raise ValueError('Semantic review must cite every inconclusive field and its reviewed evidence')
    required = review['verification_requirement'].strip()
    if not required:
        raise ValueError('Semantic review requires a Verification requirement')
    existing_reasons = {row['field']: row['reason'].strip().casefold()
                        for row in target['reuse_review']['candidates']}
    for row in rows:
        fact = row['model_fact'].strip().casefold()
        gap = row['observation_gap'].strip().casefold()
        if not fact or not gap or gap in (fact, existing_reasons[row['field']]):
            raise ValueError('Semantic review must explain what the evidence establishes and the distinct observation missing')


def apply_response(request, response, source, inventory):
    validate(response, json.loads(SCHEMA.read_text()))
    targets = request['targets']
    independent = response.get('independent', [])
    dispositions = Counter(row['target'] for row in independent + response['proposals'] + response['unresolved'])
    if dispositions != Counter(targets.keys()):
        raise ValueError('Refinement response must address each requested target exactly once')
    text = source.decode('utf-8')
    structure, classes = class_blocks(source)
    index = {c['name']: c for c in inventory['reactive_classes']}
    accepted = []
    unresolved = {**request['unavailable'], **{r['target']: r['reason'] for r in response['unresolved']}}
    for row in response['unresolved']:
        target = targets[row['target']]
        if 'reuse_review' in target and 'external_input_blocker' in target:
            unresolved[row['target']] += ' Reuse review: ' + target['external_input_blocker']
        if candidates := inconclusive_candidates(target):
            unresolved[row['target']] += ' Inconclusive candidates: ' + ', '.join(sorted(candidates))
    additions = defaultdict(list)
    reserved = set()
    external_targets = {}

    def validate_identity(plan, target, prefix):
        variable = plan['variable']
        if plan['source_pointer'] != target['source_pointer'] or not plan['justification'].strip():
            raise ValueError('Refinement needs a justification and the exact target citation')
        if (variable in reserved or not variable.startswith(prefix)
                or re.search(rf'\b{re.escape(variable)}\b', structure)):
            raise ValueError(f'Refinement name must be fresh and start with {prefix}')

    for plan in independent:
        key = plan['target']
        target = targets[key]
        try:
            if 'external_input_blocker' in target or 'reuse_review' not in target:
                raise ValueError(target.get('external_input_blocker', 'External input requires a validated reuse review'))
            validate_identity(plan, target, 'input_')
            validate_semantic_review(plan, target)
            if (plan['type'] == 'boolean') != (target['value_kind'] == 'boolean'):
                raise ValueError('Independent field type must match the regulatory target')
            state = classes[target['actor']['class']][0]
            if state is None:
                raise ValueError('An independent field requires a statevars block')
        except (KeyError, ValueError) as exc:
            unresolved[key] = str(exc)
            continue
        variable = plan['variable']
        additions[state['end']].append(f"{plan['type']} {variable}; {EXTERNAL_STATE_MARKER}")
        reserved.add(variable)
        external_targets[key] = {**plan, 'kind': 'independent', 'requirement': target,
                                 'initialization': 'verification', 'updates': 'verification'}
        accepted.append(external_targets[key])

    for plan in response['proposals']:
        key = plan['target']
        target = targets[key]
        variable = plan['variable']
        actor_class = target['actor']['class']
        try:
            if 'compound_statement_id' in target:
                raise ValueError('Compound leaves require independent observations')
            if plan['assumptions']:
                raise ValueError('Unreviewed assumptions are not executable refinement evidence')
            validate_identity(plan, target, 'obs_')
            if target['value_kind'] != 'boolean':
                raise ValueError('Observation expressions support Boolean targets')
            fields = {f['name']: f for f in index[actor_class]['state_variables']}
            operands = [operand['field'] for operand in plan['operands']]
            if len(operands) != len(set(operands)):
                raise ValueError('Duplicate observation operand')
            deferred = any('external_target' in operand for operand in plan['operands'])
            if deferred != (plan['initialization'] == 'verification') or deferred != (plan['updates'] == 'verification'):
                raise ValueError('An observation over external fields must defer initialization and updates')
            operand_evidence = []
            for operand in plan['operands']:
                if 'external_target' in operand:
                    external = external_targets.get(operand['external_target'])
                    if (not external or external['type'] != 'boolean' or external['variable'] != operand['field']
                            or external['requirement']['actor'] != target['actor']
                            or external['requirement']['entity'] != target['entity'] or not operand['reason'].strip()):
                        raise ValueError('Deferred operand must cite an accepted Boolean input for the same participant')
                    operand_evidence.append({'external_target': operand['external_target'],
                                             'source_pointer': external['source_pointer']})
                    continue
                evidence = request['evidence'].get(operand['evidence'])
                field = fields.get(operand['field'], {})
                if (not evidence or (evidence['class'], evidence['field']) != (actor_class, operand['field'])
                        or not operand['reason'].strip() or field.get('type') != 'boolean'
                        or not field.get('constructor_initialization')):
                    raise ValueError('Each operand needs a cited, initialized Boolean field on the bound actor')
                if operand['support_quote'] not in evidence['support']:
                    raise ValueError('Each operand needs an exact supporting model comment or runtime write')
                operand_evidence.append(evidence)
            if deferred:
                declaration, updates = classes[actor_class][0]['end'], []
            else:
                declaration, updates = observation_sites(actor_class, classes, structure, operands, plan['updates'])
        except (KeyError, ValueError) as exc:
            unresolved[key] = str(exc)
            continue
        connective = ' && ' if plan['combine'] == 'all' else ' || '
        expression = connective.join(f"({op['field']} == {str(op['value']).lower()})" for op in plan['operands'])
        additions[declaration].append(f'boolean {variable};')
        for offset in updates:
            additions[offset].append(f'{variable} = {expression};')
        reserved.add(variable)
        accepted.append({**plan, 'kind': 'derived', 'type': 'boolean', 'requirement': target,
                         'expression': expression, 'operand_evidence': operand_evidence})

    sections, patches = [], []
    newline = '\r\n' if '\r\n' in text else '\n'
    for offset, lines in sorted(additions.items()):
        byte = len(text[:offset].encode('utf-8'))
        section_id = f'observation-{byte}'
        anchor = digest(b'}')
        sections.append({'id': section_id, 'start': byte, 'end': byte + 1, 'sha256': anchor})
        patches.append({'section_id': section_id, 'section_sha256': anchor, 'old': '}',
                        'new': newline + ''.join('    ' + line + newline for line in lines) + '}'})
    refined = apply_patches(source, request['source_sha256'], sections, patches)
    return refined, {'accepted': accepted, 'unresolved': unresolved, 'patches': patches,
                     'verification_inputs': list(external_targets.values()),
                     'source_sha256': digest(source), 'refined_sha256': digest(refined)}


def refined_inventory(source):
    return parse_model(source.decode('utf-8'), '<observation refinement>')


def verification_state(source, model, report):
    """Recover validated deferred relationships without giving them default values."""
    pending = requires_verification_inputs(source)
    if pending and report is None:
        raise ValueError('External model state requires its refinement report for Synthesis')
    if report is None:
        return [], {}
    if report['refined_sha256'] != digest(source):
        raise ValueError('Refinement report does not match the Synthesis model')
    accepted = report['accepted']
    inputs = [row for row in accepted if row.get('kind') == 'independent']
    if inputs != report.get('verification_inputs', []) or bool(inputs) != pending:
        raise ValueError('Refinement report disagrees with pending external state')
    by_target = {row['target']: row for row in inputs}
    fields = {(c['name'], v['name']): v for c in model['reactive_classes'] for v in c['state_variables']}
    deferred = {}
    for row in accepted:
        if row.get('initialization') != 'verification':
            continue
        actor = row['requirement']['actor']
        owner = actor['class']
        field = fields.get((owner, row['variable']), {})
        if (field.get('type') != row['type'] or field.get('array_dimensions')
                or 'constructor_initialization' in field or 'declaration_initializer' in field):
            raise ValueError('Deferred field must be an uninitialized scalar of the declared type')
        if row['kind'] == 'independent':
            validate_semantic_review(row, row['requirement'])
            continue
        for operand in row['operands']:
            base = fields.get((owner, operand['field']), {})
            if base.get('type') != 'boolean' or base.get('array_dimensions') or type(operand['value']) is not bool:
                raise ValueError('Deferred observer has an invalid Boolean operand')
            if 'external_target' in operand:
                external = by_target.get(operand['external_target'])
                if (not external or external['variable'] != operand['field']
                        or external['requirement']['actor'] != actor):
                    raise ValueError('Deferred observer refers to an unrelated external field')
        if (row['combine'] not in ('all', 'any')
                or not any('external_target' in op for op in row['operands'])):
            raise ValueError('Deferred observer requires a supported external relationship')
        deferred[row['variable']] = row
    return inputs, deferred


def validate_rebinding(result, report):
    # New fields may ground only the exact statements/components they were
    # accepted for. Independent Boolean inputs support explicit true/false
    # statement polarity (e.g. negated conditions or exceptions).
    additions = {row['variable']: row for row in report['accepted']}
    for row in result['bindings']:
        accepted = additions.get(row['target']['variable'])
        if not accepted:
            continue
        target = accepted['requirement']
        expected_sids = target.get('statement_ids') or [target['statement_id']]
        qualitative_sids = target.get('qualitative_statement_ids')
        if qualitative_sids is None:
            qualitative_sids = expected_sids
        preds = row.get('boolean_predicates', [])
        if target.get('value_kind', 'boolean') == 'boolean':
            allow_negative = accepted.get('kind') == 'independent'
            valid_preds = (
                len(preds) == len(qualitative_sids)
                and {p['statement_id'] for p in preds} == set(qualitative_sids)
                and all(type(p['value']) is bool and (allow_negative or p['value'] is True) for p in preds)
            )
        else:
            valid_preds = preds == []
        if (target['component_id'] is not None or row['entity'] != target['entity']
                or row['target']['class'] != target['actor']['class']
                or set(row['target']['instances']) != set(target['actor']['instances'])
                or set(row['statement_ids']) != set(expected_sids)
                or row.get('object_slots', {}) != target.get('object_slots', {})
                or not valid_preds):
            raise ValueError('Rebinding used an observation outside its validated meaning')
    for row in result.get('definition_bindings', []):
        accepted = additions.get(row['variable'])
        target = accepted['requirement'] if accepted else None
        if target and (row['statement_id'] != target['statement_id']
                       or row['component_id'] != target['component_id'] or not row['value_when_true']):
            raise ValueError('Rebinding used an observation outside its validated definition component')
    for row in result['unresolved_concepts']:
        if row.get('refinement') and additions.keys() & set(row['refinement']['operands']):
            raise ValueError('Rebinding cannot repurpose a validated observation in another refinement')
