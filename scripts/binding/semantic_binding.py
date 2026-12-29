#!/usr/bin/env python3
"""One-turn semantic binding over existing extraction JSONs (Codex CLI + jsonschema)."""
from __future__ import annotations

# Permit both python -m and direct script invocation from any working directory.
import sys
from pathlib import Path
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from time import perf_counter

from jsonschema import Draft202012Validator

from scripts.binding.units import assess, binding_assessments, numeric_statement
from scripts.extraction.colreg_contract import validate_compounds, validate_extraction
from scripts.extraction.rebeca_enrichment_merge import ANNOTATIONS, validate_inventory
from scripts.extraction.shared_definitions import definition_dependencies
from scripts.utilities import token_usage

ROOT = Path(__file__).resolve().parents[2]


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def validate_inputs(colreg, rebeca):
    validate_extraction(colreg)
    validate_inventory(rebeca)
    classes = [c['name'] for c in rebeca['reactive_classes']]
    instances = [i['name'] for i in rebeca['instances']]
    if len(set(classes)) != len(classes) or len(set(instances)) != len(instances):
        raise ValueError('Duplicate model class or instance')
    if any(i['class'] not in classes for i in rebeca['instances']):
        raise ValueError('Instance references missing class')
    for c in rebeca['reactive_classes']:
        names = [v['name'] for v in c['state_variables']]
        if len(names) != len(set(names)):
            raise ValueError('Duplicate state variable')


def compact_inventory(rebeca):
    # Preserve array indexes for JSON-pointer evidence; omit redundant method,
    # environment, source-path, line-count, and summary data, not candidate fields.
    result = {
        'reactive_classes': [
            {'name': c['name'], 'state_variables': [
                {k: v[k] for k in ('name', 'type', 'array_dimensions',
                                   'constructor_initialization', 'unit_evidence') if k in v}
                for v in c['state_variables']]}
            for c in rebeca['reactive_classes']],
        'instances': [{k: i[k] for k in ('name', 'class', 'known_rebec_bindings',
                                        'constructor_arguments')} for i in rebeca['instances']],
        'limitations': rebeca['limitations'],
    }
    if ANNOTATIONS in rebeca:
        # Keep evidence paths stable while excluding repeated provenance fields.
        result[ANNOTATIONS] = {key: value for key, value in rebeca[ANNOTATIONS].items()
                               if key in {'annotations', 'behavioral_assumptions', 'limitations'}}
    return result


def expected_keys(colreg):
    expected = {}
    for entity in colreg['extraction']['entities']:
        name = entity['id']
        expected[('entity', name, None)] = {
            s['id'] for s in colreg['extraction']['statements'] if name in s['subjects']}
    for s in colreg['extraction']['statements']:
        if 'definition_id' in s or 'expression' in s or s['role'] == 'exemption':
            continue
        for entity in s['subjects']:
            expected.setdefault(('concept', entity, s['concept']), set()).add(s['id'])
    return expected


def pointer_value(value, pointer):
    if not pointer.startswith('/'):
        raise ValueError('Evidence requires a non-root JSON pointer')
    for token in pointer[1:].split('/'):
        if re.search(r'~(?![01])', token):
            raise ValueError('Invalid JSON-pointer escape')
        token = token.replace('~1', '/').replace('~0', '~')
        if isinstance(value, list):
            if not re.fullmatch(r'0|[1-9][0-9]*', token):
                raise ValueError('Invalid JSON-pointer array index')
            value = value[int(token)]
        else:
            value = value[token]
    return value


def normalized(value):
    return value.replace('_', '').casefold()


def definition_groundings(result, colreg, rebeca):
    """Validate component evidence and return actor-scoped predicates or missing components."""
    extraction = colreg['extraction']
    dependencies = definition_dependencies(extraction)
    scopes = {s['id']: s['subjects'] for s in extraction['statements']}
    targets = {r['entity']: r['target'] for r in result['bindings'] if r['kind'] == 'entity'}
    inventories = {c['name']: (i, c) for i, c in enumerate(rebeca['reactive_classes'])}
    compact = compact_inventory(rebeca) if result.get('definition_bindings') else None
    groundings = {sid: {} for sid in dependencies}
    for record in result.get('definition_bindings', []):
        sid, component = record['statement_id'], record['component_id']
        if sid not in dependencies or component not in {c['id'] for c in dependencies[sid]['components']}:
            raise ValueError('Unknown shared definition component binding')
        if len(scopes[sid]) != 1 or scopes[sid][0] not in targets:
            raise ValueError('Shared definition component requires one grounded participant')
        target = targets[scopes[sid][0]]
        ci, cls = inventories[target['class']]
        variable = record['variable']
        if component in groundings[sid] or any(r['variable'] == variable for r in groundings[sid].values()):
            raise ValueError('Duplicate shared definition component or model field')
        fields = {v['name']: (i, v) for i, v in enumerate(cls['state_variables'])}
        if variable not in fields:
            raise ValueError('Unknown shared definition model field')
        vi, field = fields[variable]
        if field['type'] != 'boolean' or field['array_dimensions']:
            raise ValueError('Shared definition component requires a scalar Boolean field')
        base = f'/reactive_classes/{ci}/state_variables/{vi}'
        pointer = record['evidence']
        if pointer != base and not pointer.startswith(base + '/'):
            raise ValueError('Shared definition component requires evidence for the selected field')
        try:
            pointer_value(compact, pointer)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError('Invalid shared definition evidence pointer') from exc
        groundings[sid][component] = record

    resolved, missing = {}, {}
    for sid, definition in dependencies.items():
        absent = [c['id'] for c in definition['components'] if c['id'] not in groundings[sid]]
        if absent:
            missing[sid] = absent
            continue
        resolved[sid] = {
            'target': targets[scopes[sid][0]],
            'combine': definition['combine'],
            'atoms': [(groundings[sid][c['id']]['variable'],
                       groundings[sid][c['id']]['value_when_true'] == c['required_value'])
                      for c in definition['components']],
        }
    return resolved, missing


def is_external_input_field(field):
    """True for uninitialized external verification inputs created by observation refinement."""
    return (field['name'].startswith('input_')
            and 'constructor_initialization' not in field
            and 'declaration_initializer' not in field)


def validate_boolean_predicates(record, colreg, rebeca):
    """Check explicit, statement-specific Boolean groundings in either runner."""
    predicates = record.get('boolean_predicates', [])
    if not isinstance(predicates, list):
        raise ValueError('Boolean predicates must be an array')
    if not predicates:
        return
    if record['kind'] != 'concept':
        raise ValueError('Boolean predicates require a concept binding without semantic limitations')
    target = record['target']
    ci, cls = next((i, c) for i, c in enumerate(rebeca['reactive_classes']) if c['name'] == target['class'])
    vi, field = next((i, v) for i, v in enumerate(cls['state_variables']) if v['name'] == target['variable'])
    if record['limitations'] and not is_external_input_field(field):
        raise ValueError('Boolean predicates require a concept binding without semantic limitations')
    if field['type'] != 'boolean' or field['array_dimensions']:
        raise ValueError('Boolean predicates require a scalar Boolean field')

    def cites(source, path):
        return any(e['input'] == source and (e['pointer'] == path or e['pointer'].startswith(path + '/'))
                   for e in record['evidence'])

    if not cites('rebeca', f'/reactive_classes/{ci}/state_variables/{vi}'):
        raise ValueError('Boolean predicates require evidence for the specific field declaration')
    statements = {s['id']: (i, s) for i, s in enumerate(colreg['extraction']['statements'])}
    seen = set()
    for predicate in predicates:
        if (not isinstance(predicate, dict) or set(predicate) != {'statement_id', 'value'}
                or not isinstance(predicate['statement_id'], str) or type(predicate['value']) is not bool):
            raise ValueError('Invalid Boolean predicate')
        sid = predicate['statement_id']
        if sid not in record['statement_ids'] or sid in seen:
            raise ValueError('Unknown or duplicate statement for Boolean predicate')
        seen.add(sid)
        i, statement = statements[sid]
        if (statement['subjects'] != [record['entity']]
                or statement['role'] not in ('scope', 'condition', 'obligation', 'prohibition', 'exception')
                or any(statement[key] is not None for key in ('operator', 'value', 'unit'))):
            raise ValueError('Boolean predicates only ground qualitative statements with one participant')
        if not cites('colreg', f'/extraction/statements/{i}'):
            raise ValueError('Boolean predicates require evidence for each specific statement')


def validate_compound_bindings(result, colreg, model):
    """Keep each source object aligned with one actor-local observation slot."""
    statements = {s['id']: s for s in colreg['extraction']['statements']}
    owners = validate_compounds(statements)
    fields = {(c['name'], f['name']): f for c in model['reactive_classes'] for f in c['state_variables']}
    slots = {}
    field_observations = {}
    for row in result['bindings']:
        leaves = [sid for sid in row['statement_ids'] if sid in owners and row['kind'] == 'concept']
        mapping = row.get('object_slots', {})
        roles = statements[leaves[0]].get('object_roles', []) if leaves else []
        if set(mapping) != set(roles):
            raise ValueError('Binding must identify the slot for each compound leaf object role')
        if not leaves:
            continue
        (sid,) = leaves
        target = row['target']
        key = (owners[sid], row['entity'], target['class'])
        known = slots.setdefault(key, {})
        for role, slot in mapping.items():
            if (role in known and known[role] != slot
                    or any(other != role and previous == slot for other, previous in known.items())):
                raise ValueError('Inconsistent or aliased compound object slots')
            known[role] = slot
        field = target['class'], target['variable']
        identity = tuple(mapping[role] for role in roles)
        field_key = key, field
        if field_key in field_observations:
            if fields.get(field, {}).get('type') == 'boolean':
                raise ValueError('A Boolean field cannot stand for multiple leaves of a compound')
            if field_observations[field_key] != identity:
                raise ValueError('A field cannot observe different object slots within a compound')
        field_observations[field_key] = identity
    if any(row.get('refinement') is not None and owners.keys() & set(row['statement_ids'])
           for row in result['unresolved_concepts']):
        raise ValueError('Compound leaves require individual observation refinement')


_NUMERIC_TYPES = {'int', 'byte', 'double', 'float', 'long', 'short'}
_GENERIC_WORDS = {'ship', 'vessel', 'input', 'obs', 'is', 'has', 'the', 'of', 'to', 'in', 'and'}


def _quantity_words(name):
    name = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', name)
    return set(re.findall(r'[a-z]+', name.lower())) - _GENERIC_WORDS


def _looks_related(field, concept):
    labels = [field['name'], (field.get('unit_evidence') or {}).get('quantity') or '']
    return any(normalized(label) == normalized(concept)
               or _quantity_words(label) & _quantity_words(concept) for label in labels)


def evaluate_reuse(result, colreg, model, *, require_reviews=False):
    """Check candidate coverage and compute independent-input blockers."""
    extraction = colreg['extraction']
    statements = {s['id']: s for s in extraction['statements']}
    targets = {b['entity']: b['target'] for b in result['bindings'] if b['kind'] == 'entity'}
    unresolved = {
        (sid, row['entity'], None): (statements[sid], row.get('refinement'))
        for row in result['unresolved_concepts'] if row['kind'] == 'concept'
        for sid in row['statement_ids']
    }
    definitions = definition_dependencies(extraction)
    grounded = {(r['statement_id'], r['component_id']) for r in result.get('definition_bindings', [])}
    for sid, definition in definitions.items():
        for component in definition['components']:
            if (sid, component['id']) not in grounded:
                for entity in statements[sid]['subjects']:
                    unresolved[sid, entity, component['id']] = (
                        {**statements[sid], 'concept': component['id']}, None)

    reviews = {}
    for review in result.get('reuse_reviews', []):
        key = review['statement_id'], review['entity'], review.get('component_id')
        if key not in unresolved or key in reviews or not review['summary'].strip():
            raise ValueError('Invalid or duplicate unresolved reuse review')
        reviews[key] = review

    inventory = compact_inventory(model) if reviews else None
    classes = {c['name']: (i, c) for i, c in enumerate(model['reactive_classes'])}
    blockers = {}
    for key, (statement, derivation) in unresolved.items():
        target = targets.get(key[1])
        review = reviews.get(key)
        if review is None:
            if require_reviews:
                raise ValueError(f'Missing reuse review for {key}')
            blockers[key] = 'Existing-variable reuse review is required before declaring external state'
            continue
        if target is None:
            if review['candidates']:
                raise ValueError('A reuse review without a bound actor cannot identify candidate fields')
            blockers[key] = 'No bound actor for reuse review'
            continue

        ci, cls = classes[target['class']]
        fields = {field['name']: (i, field) for i, field in enumerate(cls['state_variables'])}
        numeric = numeric_statement(statement)
        types = _NUMERIC_TYPES if numeric else {'boolean'}
        plausible = {name for name, (_, field) in fields.items()
                     if not field['array_dimensions'] and field['type'] in types
                     and _looks_related(field, statement['concept'])}
        if derivation:
            plausible.update(derivation['operands'])
        documented = set()
        reasons = []
        for candidate in review['candidates']:
            name = candidate['field']
            if name in documented or name not in fields or not candidate['reason'].strip():
                raise ValueError('Unknown, duplicate, or unexplained reuse candidate')
            documented.add(name)
            index, field = fields[name]
            prefix = f'/reactive_classes/{ci}/state_variables/{index}'
            pointer = candidate['evidence']
            if pointer != prefix and not pointer.startswith(prefix + '/'):
                raise ValueError('Reuse candidate evidence must cite its field')
            try:
                pointer_value(inventory, pointer)
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise ValueError('Invalid reuse candidate evidence') from exc

            disposition = candidate['disposition']
            quantity = (field.get('unit_evidence') or {}).get('quantity') or ''
            compatible_type = field['type'] in types and not field['array_dimensions']
            if numeric and compatible_type and quantity and normalized(quantity) == normalized(statement['concept']):
                if disposition in ('different_semantics', 'inconclusive'):
                    raise ValueError('Candidate declares the required quantity; assess its units')
            if disposition == 'confirmed_equivalent':
                if not compatible_type:
                    raise ValueError('Confirmed equivalent candidate must have compatible scalar type')
                raise ValueError(f'Reuse confirmed equivalent field {name} through an accepted binding')
            if disposition in ('different_semantics', 'inconclusive'):
                continue
            if disposition == 'same_quantity':
                if not numeric or not compatible_type:
                    raise ValueError('Quantitative reuse needs a scalar numeric field')
                decision = assess(statement, key[1], {**target, 'variable': name}, field)
                if decision['compatibility'] in ('matching', 'convertible') and decision['comparison'] is not None:
                    raise ValueError(f'Reuse supported quantity {name} through an accepted binding')
                if (require_reviews and decision['compatibility'] == 'unknown'
                        and decision['comparison'] is not None):
                    raise ValueError(f'Bind existing quantity {name} and record its unknown-unit limitation')
                reasons.append(f'Existing quantity {name}: ' + '; '.join(decision['uncertainty']))
            elif disposition == 'derivation_operand':
                if not derivation or name not in derivation['operands']:
                    raise ValueError('Reuse derivation operand requires a corresponding binding proposal')
                reasons.append(f'Review the existing-field derivation using {name}')
            else:
                raise ValueError('Unsupported reuse candidate disposition')
        if plausible - documented:
            raise ValueError('Reuse review omits plausible fields: ' + ', '.join(sorted(plausible - documented)))
        if reasons:
            blockers[key] = '; '.join(reasons)
    return reviews, blockers


def validate_result(result, colreg, rebeca, schema, *, require_reuse_review=False):
    Draft202012Validator(schema).validate(result)
    if result['rule_id'] != colreg['rule_id']:
        raise ValueError('Rule identifier changed')
    expected = expected_keys(colreg)
    seen = set()
    classes = {c['name']: (index, c) for index, c in enumerate(rebeca['reactive_classes'])}
    owners = {i['name']: i['class'] for i in rebeca['instances']}
    entity_targets = {b['entity']: b['target'] for b in result['bindings'] if b['kind'] == 'entity'}
    sent_rebeca = compact_inventory(rebeca)
    for item in result['bindings'] + result['unresolved_concepts']:
        key = (item['kind'], item['entity'], item['concept'])
        if key not in expected or key in seen or set(item['statement_ids']) != expected[key]:
            raise ValueError('Duplicate, unknown, or incompletely covered concept/entity')
        if item.get('refinement') is not None and item['kind'] != 'concept':
            raise ValueError('Only unresolved concepts can propose refinement')
        seen.add(key)
    validate_compound_bindings(result, colreg, rebeca)
    if seen != set(expected):
        raise ValueError('Some participants or concepts were omitted')
    for b in result['bindings']:
        target = b['target']
        if target['class'] not in classes:
            raise ValueError('Invented model class')
        ci, cls = classes[target['class']]
        if any(owners.get(i) != cls['name'] for i in target['instances']):
            raise ValueError('Invented instance or wrong class ownership')
        if b['kind'] == 'entity':
            if target['variable'] is not None or b['concept'] is not None:
                raise ValueError('Entity binding must not name a variable or concept')
            base = f'/reactive_classes/{ci}'
            source_name = b['entity']
            target_name = cls['name']
        else:
            names = [v['name'] for v in cls['state_variables']]
            if target['variable'] not in names:
                raise ValueError('Invented state variable')
            parent = entity_targets.get(b['entity'])
            if (not parent or parent['class'] != target['class'] or
                    not set(target['instances']) <= set(parent['instances'])):
                raise ValueError('Concept binding disagrees with participant scope')
            base = f'/reactive_classes/{ci}/state_variables/{names.index(target["variable"])}'
            variable = cls['state_variables'][names.index(target['variable'])]
            for stmt in colreg['extraction']['statements']:
                if stmt['id'] not in b['statement_ids']:
                    continue
                numeric = type(stmt['value']) in (int, float)
                boolean = type(stmt['value']) is bool
                if ((numeric or boolean) and variable['array_dimensions'] or
                        numeric and variable['type'] not in {'int', 'byte', 'double', 'float', 'long', 'short'} or
                        boolean and variable['type'] != 'boolean'):
                    raise ValueError('State variable type is incompatible with the extracted scalar constraint')
            source_name, target_name = b['concept'], target['variable']
        if b['match_type'] == 'exact' and normalized(source_name) != normalized(target_name):
            raise ValueError('Exact match claimed for different identifiers')
        if {e['input'] for e in b['evidence']} != {'colreg', 'rebeca'}:
            raise ValueError('Evidence must cite both inputs')
        declaration_cited = False
        statement_cited = False
        entity_index = next(i for i, entity in enumerate(colreg['extraction']['entities'])
                            if entity['id'] == b['entity'])
        relevant_statements = [index for index, stmt in enumerate(colreg['extraction']['statements'])
                               if stmt['id'] in b['statement_ids']]
        for evidence in b['evidence']:
            # Validate against exactly what was sent, not omitted inventory data.
            pointer = evidence['pointer']
            value = colreg if evidence['input'] == 'colreg' else sent_rebeca
            try:
                pointer_value(value, pointer)
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise ValueError('Invalid or unsent evidence pointer') from exc
            if evidence['input'] == 'colreg' and any(
                    pointer == f'/extraction/statements/{index}' or
                    pointer.startswith(f'/extraction/statements/{index}/')
                    for index in relevant_statements):
                statement_cited = True
            # An entity declaration is valid source evidence for a participant.
            if b['kind'] == 'entity' and evidence['input'] == 'colreg' and (
                    pointer == f'/extraction/entities/{entity_index}' or
                    pointer.startswith(f'/extraction/entities/{entity_index}/')):
                statement_cited = True
            # A declaration-list pointer includes the selected field. Its actual
            # membership was checked above; retain the LLM's original citation.
            declaration_list = f'/reactive_classes/{ci}/state_variables'
            if evidence['input'] == 'rebeca' and (
                    pointer == base or pointer.startswith(base + '/') or
                    b['kind'] == 'concept' and pointer == declaration_list):
                declaration_cited = True
        if not declaration_cited or not statement_cited:
            raise ValueError('Evidence must cite a relevant statement and the selected declaration')
        validate_boolean_predicates(b, colreg, rebeca)
    evaluate_reuse(result, colreg, rebeca, require_reviews=require_reuse_review)
    _, missing = definition_groundings(result, colreg, rebeca)
    wanted_status = 'partial' if result['unresolved_concepts'] or missing else 'ok'
    if result['status'] != wanted_status:
        raise ValueError('Status disagrees with unresolved coverage')


def transport_schema(value):
    # Codex structured-output transport omits this unsupported keyword; local
    # validation still enforces the unchanged complete output schema.
    if isinstance(value, dict):
        result = {k: transport_schema(v) for k, v in value.items() if k not in ('uniqueItems', '$schema')}
        for optional in ('boolean_predicates', 'refinement', 'definition_bindings'):
            if optional in result.get('properties', {}) and optional not in result['required']:
                result['required'].append(optional)  # Empty array or null in strict transport.
        return result
    if isinstance(value, list):
        return [transport_schema(v) for v in value]
    return value


def call_codex(prompt, schema, metadata, model=None, timeout=180):
    with tempfile.TemporaryDirectory(prefix='semantic-binding-') as tmp:
        folder = Path(tmp)
        empty = folder / 'empty'; empty.mkdir()
        contract = folder / 'contract.json'
        response = folder / 'response.json'
        contract.write_text(json.dumps(transport_schema(schema)), encoding='utf-8')
        command = ['codex', 'exec', '--ignore-user-config', '--ephemeral',
                   '--skip-git-repo-check', '--sandbox', 'read-only', '--disable', 'shell_tool',
                   '--disable', 'multi_agent', '--disable', 'skill_search',
                   '--enable', 'skip_host_skill_discovery', '-c', 'web_search="disabled"',
                   '--json', '--cd', str(empty), '--output-schema', str(contract),
                   '--output-last-message', str(response)]
        if model:
            command += ['--model', model]
        parts = [token_usage.text_part('input', 'cli_prompt', prompt),
                 token_usage.text_part('input', 'transport_schema', contract.read_text(encoding='utf-8'))]
        metadata['llm_calls_attempted'] = 1  # This is a CLI process count.
        started = perf_counter()
        try:
            process = subprocess.run(command + ['-'], input=prompt, text=True,
                                     capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raw = getattr(exc, 'stdout', None) or ''
            stdout = raw.decode('utf-8', errors='replace') if isinstance(raw, bytes) else raw
            metadata['actual_usage'] = token_usage.codex_exec_usage(
                stdout, finished=False, duration_seconds=round(perf_counter() - started, 3))
            metadata['estimated_observable'] = token_usage.estimate(parts, model)
            raise
        measured = token_usage.codex_exec_usage(
            process.stdout, finished=process.returncode == 0,
            duration_seconds=round(perf_counter() - started, 3))
        metadata['actual_usage'] = measured
        metadata['llm_calls_completed'] = measured['cli_turns_completed']
        metadata['token_usage'] = {key: measured[key] for key in token_usage.TOKEN_FIELDS}
        if response.is_file():
            parts.append(token_usage.text_part('output', 'structured_response', response.read_text(encoding='utf-8')))
        metadata['estimated_observable'] = token_usage.estimate(parts, measured['model'] or model)
        forbidden_tools = []
        for line in process.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            item_type = event.get('item', {}).get('type', '')
            if item_type in {'command_execution', 'mcp_tool_call', 'web_search', 'file_change'}:
                forbidden_tools.append(item_type)
        metadata['provider_exit_code'] = process.returncode
        if forbidden_tools:
            raise ValueError('Provider used prohibited tools: ' + ', '.join(forbidden_tools))
        if process.returncode != 0 or not response.is_file():
            # Keep provider diagnostics local; never print authentication files.
            metadata['provider_error'] = process.stderr[-4000:]
            raise RuntimeError('Codex did not produce a binding response; see usage diagnostics')
        return json.loads(response.read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                     delete=False, suffix='.tmp') as handle:
        temporary = Path(handle.name)
        json.dump(value, handle, indent=2, ensure_ascii=False)
        handle.write('\n')
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def run(colreg_path, rebeca_path, output, *, model=None, timeout=180, provider=call_codex):
    output = Path(output)
    usage = output.with_suffix('.usage.json')
    inputs = [Path(colreg_path), Path(rebeca_path)]
    numeric_units = output.with_suffix('.units.json')
    if any(path.exists() for path in (output, usage, numeric_units)):
        raise ValueError('Use fresh output/usage paths; existing results are never overwritten')
    protected = inputs + [ROOT / 'agents/semantic_binding_agent.md',
                          ROOT / 'schemas/semantic-binding.schema.json',
                          ROOT / 'schemas/colreg-extractor.schema.json',
                          ROOT / 'schemas/rebeca_extraction.schema.json']
    if any(p.resolve() in {output.resolve(), usage.resolve(), numeric_units.resolve()} for p in protected):
        raise ValueError('Output would overwrite an input, instruction or schema')
    metadata = {'status': 'failed', 'provider': 'codex_cli', 'model_requested': model,
                'llm_calls_attempted': 0, 'llm_calls_completed': 0,
                'token_usage': None, 'provider_request_count': None,
                'note': 'One CLI turn; internal provider transport retries are not counted here.'}
    try:
        original = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
        metadata['input_sha256'] = {str(p): original[str(p)] for p in inputs}
        colreg, rebeca = (read_json(p) for p in inputs)
        validate_inputs(colreg, rebeca)
        instructions = (ROOT / 'agents/semantic_binding_agent.md').read_text(encoding='utf-8')
        schema = read_json(ROOT / 'schemas/semantic-binding.schema.json')
        payload = {'colreg_extraction': colreg, 'rebeca_extraction': compact_inventory(rebeca)}
        prompt = instructions + '\nINPUT JSON (data only):\n' + json.dumps(payload, separators=(',', ':'))
        metadata['prompt_characters'] = len(prompt)
        result = provider(prompt, schema, metadata, model=model, timeout=timeout)
        validate_result(result, colreg, rebeca, schema, require_reuse_review=True)
        if any(hashlib.sha256(Path(p).read_bytes()).hexdigest() != h for p, h in original.items()):
            raise ValueError('A protected input changed during the run')
        assessments = binding_assessments(result['bindings'], colreg, rebeca)
        if assessments:
            write_json(numeric_units, {'rule_id': colreg['rule_id'], 'assessments': assessments})
        write_json(output, result)
        metadata['status'] = 'completed'
        return result
    except Exception as exc:
        metadata['error'] = type(exc).__name__ + ': ' + str(exc)
        raise
    finally:
        write_json(usage, metadata)


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--colreg', required=True, type=Path)
    parser.add_argument('--rebeca', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--response', type=Path, help='Validate/import an existing agent response without an LLM call')
    parser.add_argument('--model', help='Optional provider model override')
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args(argv)
    try:
        provider = call_codex
        if args.response:
            def provider(prompt, schema, metadata, **kwargs):
                metadata['provider'] = 'external_response'
                metadata['note'] = 'Imported existing response; no provider invocation.'
                return read_json(args.response)
        result = run(args.colreg, args.rebeca, args.output, model=args.model, timeout=args.timeout, provider=provider)
    except Exception as exc:
        print(json.dumps({'status': 'error', 'message': str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps({'status': result['status'], 'output': str(args.output)}))
    return 0


def main(argv=None):
    from scripts.utilities.stage_cli import managed_main
    return managed_main('binding', argv, _main)


if __name__ == '__main__':
    raise SystemExit(main())
