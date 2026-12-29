#!/usr/bin/env python3
"""One-turn synthesis from saved contracts. Never verifies or changes inputs."""
from __future__ import annotations

# Permit both python -m and direct script invocation from any working directory.
import sys
from pathlib import Path
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse
import difflib
import json
import os
import operator
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter

import jsonschema
from scripts.binding.semantic_binding import definition_groundings, expected_keys, validate_boolean_predicates, validate_compound_bindings
from scripts.extraction.colreg_contract import expression_leaves, scope_dependencies, validate_extraction
from scripts.extraction.shared_definitions import definition_dependencies
from scripts.extraction.rebeca_enrichment_merge import ANNOTATIONS, validate_inventory
from scripts.binding.units import assess, binding_assessments, literal, numeric_statement
from scripts.synthesis.atomic_property import AtomicPredicates
from scripts.synthesis import observation_refinement
from scripts.synthesis import scenario
from scripts.synthesis.refinement import plan_refinements, refinement_patches
from scripts.utilities import token_usage

try:
    from .apply_model_patches import apply_patches, digest
    from scripts.extraction.rebeca_extractor import mask_source, matching, parse_model
except ImportError:
    from apply_model_patches import apply_patches, digest
    from scripts.extraction.rebeca_extractor import mask_source, matching, parse_model

ROOT = Path(__file__).resolve().parents[2]
ID = r'[A-Za-z_][A-Za-z_0-9]*'
PRESCRIBED_LIGHT_ASSUMPTION = (
    'These symbolic range checks assume the checked lights are prescribed for the vessel. '
    'Legal applicability remains unresolved.'
)
RELATIONAL_PREDICATE_BLOCKER = 'Multiple participant roles require an explicit relational predicate'


def applicability_assumptions(colreg):
    """Keep the original prescribed-light qualifier compatible with saved extractions."""
    notes = {}
    for statement in colreg['extraction']['statements']:
        sid = statement['id']
        quote = statement['source_text']
        if (statement['role'] in ('scope', 'condition')
                and ' '.join(quote.casefold().split()).rstrip(' ,:;') == 'the lights prescribed in these rules'
                and any(a['source_text'] == quote for a in colreg['open_assumptions'])):
            notes[sid] = PRESCRIBED_LIGHT_ASSUMPTION
        elif any(a.get('scope_statement_id') == sid and a['source_text'] == quote
                 for a in colreg['open_assumptions']):
            notes[sid] = (f'Conditional check assumes external scope {sid} applies: {quote} '
                          'Regulatory applicability remains unresolved.')
    return notes


def load(path):
    return json.loads(Path(path).read_text())


def unique(items, key):
    result = {x[key]: x for x in items}
    if len(result) != len(items):
        raise ValueError(f'Duplicate {key}')
    return result


def validate_binding(binding, colreg, model):
    """Validate source bindings separately from any proposed derived state."""
    def require(condition, message):
        if not condition:
            raise ValueError(message)
    require(set(binding) - {'definition_bindings', 'reuse_reviews'} == {'status', 'rule_id', 'bindings', 'unresolved_concepts'},
            'Invalid binding root')
    require(binding['status'] in ('ok', 'partial'), 'Invalid binding status')
    require(binding['rule_id'] == colreg['rule_id'], 'Rule ID mismatch')
    compounds = any('expression' in s for s in colreg['extraction']['statements'])
    if (compounds or colreg['extraction'].get('definitions') or 'definition_bindings' in binding or 'reuse_reviews' in binding
            or any('refinement' in record for record in binding['unresolved_concepts'])):
        jsonschema.validate(binding, load(ROOT / 'schemas/semantic-binding.schema.json'))
    if compounds or colreg['extraction'].get('definitions') or any(
            'definition_id' in s or s['role'] == 'exemption' for s in colreg['extraction']['statements']):
        validate_extraction(colreg)
    statements = unique(colreg['extraction']['statements'], 'id')
    entities = unique(colreg['extraction']['entities'], 'id')
    classes = unique(model['reactive_classes'], 'name')
    instances = unique(model['instances'], 'name')
    expected = expected_keys(colreg)
    seen = set()
    for resolved, records in ((True, binding['bindings']), (False, binding['unresolved_concepts'])):
        require(isinstance(records, list), 'Binding records must be arrays')
        for record in records:
            base = {'kind', 'entity', 'concept', 'statement_ids', 'reason'}
            if resolved:
                base |= {'target', 'match_type', 'evidence', 'limitations'}
                if 'boolean_predicates' in record:
                    base.add('boolean_predicates')
                if 'object_slots' in record:
                    base.add('object_slots')
            elif 'refinement' in record:
                base.add('refinement')
            require(set(record) == base, 'Invalid binding record')
            key = record['kind'], record['entity'], record['concept']
            require(key in expected and key not in seen, 'Unknown or duplicate binding')
            seen.add(key)
            require(isinstance(record['reason'], str) and bool(record['reason'].strip()), 'Missing binding reason')
            ids = record['statement_ids']
            require(isinstance(ids, list) and len(ids) == len(set(ids)), 'Invalid statement IDs')
            require(set(ids) == expected[key], 'Binding statement coverage mismatch')
            if not resolved:
                require(record.get('refinement') is None or record['kind'] == 'concept',
                        'Only unresolved concepts can propose refinement')
                continue
            target = record['target']
            require(set(target) == {'class', 'instances', 'variable'}, 'Invalid binding target')
            require(target['class'] in classes, 'Unknown class')
            require(isinstance(target['instances'], list) and bool(target['instances']), 'Missing instances')
            require(len(target['instances']) == len(set(target['instances'])), 'Duplicate instances')
            for name in target['instances']:
                require(name in instances and instances[name]['class'] == target['class'], 'Unknown instance or class mismatch')
            require(set(target['instances']) == {i['name'] for i in instances.values() if i['class'] == target['class']}, 'Incomplete actor scope')
            fields = unique(classes[target['class']]['state_variables'], 'name')
            if record['kind'] == 'entity':
                require(target['variable'] is None, 'Entity target has variable')
            else:
                require(target['variable'] in fields, 'Unknown field')
                field = fields[target['variable']]
                require(not field['array_dimensions'] and field['type'] in ('int', 'byte', 'short', 'long', 'float', 'double', 'boolean'), 'Unsupported field type')
            require(record['match_type'] in ('exact', 'semantic'), 'Invalid match type')
            require(isinstance(record['limitations'], list) and all(isinstance(x, str) and x for x in record['limitations']), 'Invalid limitations')
            require(isinstance(record['evidence'], list) and bool(record['evidence']), 'Missing evidence')
            for evidence in record['evidence']:
                require(set(evidence) == {'input', 'pointer'} and evidence['input'] in ('colreg', 'rebeca'), 'Invalid evidence')
                value = colreg if evidence['input'] == 'colreg' else model
                require(isinstance(evidence['pointer'], str) and evidence['pointer'].startswith('/'), 'Invalid evidence pointer')
                try:
                    for part in evidence['pointer'].split('/')[1:]:
                        part = part.replace('~1', '/').replace('~0', '~')
                        value = value[int(part)] if isinstance(value, list) else value[part]
                except (KeyError, ValueError, IndexError, TypeError) as exc:
                    raise ValueError('Unresolvable evidence pointer') from exc
            validate_boolean_predicates(record, colreg, model)
    require(seen == set(expected), 'Incomplete binding coverage')
    require(binding['status'] != 'ok' or not binding['unresolved_concepts'], 'Inconsistent binding status')
    for statement in statements.values():
        require(set(statement['subjects']) <= set(entities), 'Unknown subject')
        require(set(statement['applies_when']) <= set(statements), 'Unknown scope statement')
    validate_compound_bindings(binding, colreg, model)
    return statements


def is_bound_specialization(subject, general, entities, entity_bindings, classes):
    """Recognize a narrower source category with a cited, fixed model type flag."""
    specialized_binding = entity_bindings.get(subject)
    general_binding = entity_bindings.get(general)
    if specialized_binding is None or general_binding is None:
        return False
    specialized, scope = specialized_binding['target'], general_binding['target']
    if specialized['class'] != scope['class'] or not set(specialized['instances']) <= set(scope['instances']):
        return False

    category = re.findall(r'[a-z0-9]+', entities[subject]['name'].casefold())
    base = re.findall(r'[a-z0-9]+', entities[general]['name'].casefold())
    if not base or len(category) <= len(base) or category[-len(base):] != base:
        return False
    marker = ''.join(base) + 'type' + ''.join(category[:-len(base)])
    index, cls = classes[specialized['class']]
    for field_index, field in enumerate(cls['state_variables']):
        name = field['name']
        if name.replace('_', '').casefold() != marker or field['type'] != 'boolean' or field['array_dimensions']:
            continue
        pointer = f'/reactive_classes/{index}/state_variables/{field_index}'
        if not any(e['input'] == 'rebeca' and (e['pointer'] == pointer or e['pointer'].startswith(pointer + '/'))
                   for e in specialized_binding['evidence']):
            continue
        values = field.get('constructor_initialization', {}).get('per_instance', {})
        if not all(values.get(actor, {}).get('resolved') is True and values[actor].get('value') is True
                   for actor in specialized['instances']):
            continue
        if any(write['variable'] == name for server in cls['message_servers'] for write in server['state_writes']):
            continue
        if any(name in method['state_writes'] for method in cls['helper_methods']):
            continue
        return True
    return False


def plan_requirements(colreg, binding, model):
    statements = validate_binding(binding, colreg, model)
    definitions = definition_dependencies(colreg['extraction'])
    resolved_definitions, missing_components = definition_groundings(binding, colreg, model)
    if missing_components and binding['status'] != 'partial':
        raise ValueError('Binding status omits unresolved shared definition components')
    accepted = {(b['entity'], b['concept']): b for b in binding['bindings'] if b['kind'] == 'concept'}
    accepted.update({(r['entity'], r['concept']): r for r in model.get('_refinement_candidates', [])})
    unit_assessments = binding_assessments(binding['bindings'], colreg, model)
    for (subject, concept), record in accepted.items():
        if 'initial_values' in record:
            unit_assessments.extend(assess(statements[sid], subject, record['target'], record)
                                    for sid in record['statement_ids'] if numeric_statement(statements[sid]))
    units = {(a['statement_id'], a['entity']): a for a in unit_assessments}
    boolean_predicates = {p['statement_id']: p['value'] for b in accepted.values()
                          for p in b.get('boolean_predicates', [])}
    for sid, value in boolean_predicates.items():
        statements[sid] = {**statements[sid], 'operator': '==', 'value': value}
    exceptions = sorted(sid for sid, s in statements.items() if s['role'] == 'exception')
    entity_bindings = {b['entity']: b for b in binding['bindings'] if b['kind'] == 'entity'}
    entities = unique(colreg['extraction']['entities'], 'id')
    classes = {cls['name']: (index, cls) for index, cls in enumerate(model['reactive_classes'])}
    blocked = {}
    for sid, s in statements.items():
        if sid in definitions:
            if sid in missing_components:
                reference = definitions[sid]['source']['reference']
                missing = ', '.join(missing_components[sid])
                blocked[sid] = [f'Unresolved shared definition {reference}: missing grounded components {missing}']
            else:
                statements[sid] = {**s, '_definition_grounding': resolved_definitions[sid]}
            continue
        if 'expression' in s or s['role'] == 'exemption':
            continue
        reasons = []
        if s['role'] not in ('scope', 'condition', 'obligation', 'prohibition', 'exception'):
            reasons.append('Unsupported statement role')
        if not s['subjects']:
            reasons.append('No participant scope')
        elif len(s['subjects']) > 1:
            reasons.append(RELATIONAL_PREDICATE_BLOCKER)
        has_comparison = s['operator'] in ('>=', '>', '<=', '<', '==', '!=') and isinstance(s['value'], (int, float, bool))
        if not has_comparison:
            reasons.append('No supported scalar comparison')
        for subject in s['subjects']:
            b = accepted.get((subject, s['concept']))
            eb = entity_bindings.get(subject)
            if b is None or eb is None:
                reasons.append('Missing accepted concept or entity binding')
            else:
                if b['target']['class'] != eb['target']['class'] or b['target']['instances'] != eb['target']['instances']:
                    reasons.append('Concept and entity scopes differ')
                datatype = b.get('type')
                if datatype is None:
                    _, cls = classes[b['target']['class']]
                    datatype = unique(cls['state_variables'], 'name')[b['target']['variable']]['type']
                is_bool = datatype == 'boolean'
                if has_comparison and (is_bool != isinstance(s['value'], bool)
                                       or (is_bool and s['operator'] not in ('==', '!='))):
                    reasons.append('Scalar comparison type mismatch')
                unit = units.get((sid, subject))
                if unit and unit['comparison'] is None:
                    reasons.extend(unit['uncertainty'])
        if reasons:
            blocked[sid] = list(dict.fromkeys(reasons))

    assumed_prerequisites = {}
    assumption_notes = applicability_assumptions(colreg)
    scope_subjects = {}
    visited = set()

    def can_assume_scope(sid, qualifier):
        statement, scope = statements[sid], statements[qualifier]
        subjects = scope['subjects']
        # The caller supplies an explicit dependency. An external scope can
        # qualify that check without introducing an actor or a model binding.
        return (qualifier in assumption_notes and statement['role'] in ('obligation', 'exception')
                and qualifier not in definitions
                and numeric_statement(statement) and scope['role'] in ('scope', 'condition')
                and (not subjects or statement['subjects'] == subjects) and not scope['applies_when']
                and all(scope[key] is None for key in ('operator', 'value', 'unit'))
                and not any((subject, scope['concept']) in accepted for subject in subjects)
                and any(parent not in blocked for parent in statement['applies_when']))

    def visit(sid, stack):
        if sid in visited:
            return
        if sid in stack:
            raise ValueError('Cyclic statement scope')
        for parent in statements[sid]['applies_when']:
            if statements[parent]['role'] not in ('scope', 'condition'):
                raise ValueError('Dependency must be scope or condition')
            subjects = statements[sid]['subjects']
            parent_subjects = statements[parent]['subjects']
            # A blocked relation is never projected onto one participant. Its
            # dependents receive the ordinary unresolved-prerequisite result.
            if subjects and parent_subjects and parent_subjects != subjects and max(len(subjects), len(parent_subjects)) <= 1:
                if len(subjects) != 1 or len(parent_subjects) != 1 or not is_bound_specialization(
                    subjects[0], parent_subjects[0], entities, entity_bindings, classes
                ):
                    raise ValueError('Cross-participant scope requires explicit semantics')
                scope_subjects[sid, parent] = parent_subjects[0]
            visit(parent, stack | {sid})
        if 'expression' in statements[sid]:
            for leaf in dict.fromkeys(expression_leaves(statements[sid]['expression'])):
                visit(leaf, stack | {sid})
                if leaf in blocked:
                    blocked.setdefault(sid, []).append(
                        f'Unresolved compound leaf {leaf}: ' + '; '.join(blocked[leaf]))
        unresolved = [parent for parent in statements[sid]['applies_when'] if parent in blocked]
        if sid not in blocked and len(unresolved) == 1 and can_assume_scope(sid, unresolved[0]):
            assumed_prerequisites[sid] = unresolved[0]
        elif unresolved:
            blocked.setdefault(sid, []).extend(f'Unresolved prerequisite {parent}' for parent in unresolved)
        visited.add(sid)
    for sid in statements:
        visit(sid, set())

    def comparable_thresholds(sid, eid, subject):
        base, alternative = units[sid, subject], units[eid, subject]
        if base['compatibility'] != 'unknown' and alternative['compatibility'] != 'unknown':
            return True  # Both comparisons have already been converted to the bound field's unit.
        return (base['regulatory_unit_normalized'] or base['regulatory_unit']) == (
            alternative['regulatory_unit_normalized'] or alternative['regulatory_unit'])

    obligations = {sid: s for sid, s in statements.items() if s['role'] in ('obligation', 'prohibition')}
    alternatives = {}
    unresolved_exceptions = {}
    for eid in exceptions:
        exception = statements[eid]
        same_concept = {sid for sid, s in obligations.items() if s['concept'] == exception['concept']}
        targets = {sid for sid in same_concept if obligations[sid]['subjects'] == exception['subjects']}
        if len(targets) == 1:
            sid = next(iter(targets))
            base = obligations[sid]
            if (eid not in blocked and sid not in blocked and base['role'] == 'obligation'
                    and numeric_statement(base) and numeric_statement(exception)
                    and base['operator'] == exception['operator']
                    and comparable_thresholds(sid, eid, base['subjects'][0])
                    and scope_dependencies(statements, sid) < scope_dependencies(statements, eid)
                    and assumed_prerequisites.get(sid) == assumed_prerequisites.get(eid)):
                alternatives.setdefault(sid, []).append(eid)
                continue
        for sid in sorted(same_concept or obligations):
            unresolved_exceptions.setdefault(sid, []).append(eid)
        blocked.setdefault(eid, []).append('No unambiguous supported exception override')
    overrides = {}
    for sid, matches in alternatives.items():
        if len(matches) == 1 and sid not in unresolved_exceptions:
            overrides[sid] = matches[0]
        else:
            unresolved_exceptions.setdefault(sid, []).extend(matches)
            for eid in matches:
                blocked.setdefault(eid, []).append('Exception overrides require explicit precedence')
    for sid, ids in unresolved_exceptions.items():
        blocked.setdefault(sid, []).append('Unresolved exception applicability: ' + ', '.join(sorted(ids)))

    exemptions = {}
    for eid, statement in sorted(statements.items()):
        if statement['role'] != 'exemption':
            continue
        duty = statement['target_duty_id']
        if eid in blocked:
            blocked.setdefault(duty, []).append(f'Unresolved exemption trigger: {eid}')
        else:
            exemptions.setdefault(duty, []).append(eid)

    comparisons = {'==': operator.eq, '!=': operator.ne, '>=': operator.ge,
                   '>': operator.gt, '<=': operator.le, '<': operator.lt}

    def impossible_refined_guard(sid, subject, actor):
        for parent in statements[sid]['applies_when']:
            if parent == assumed_prerequisites.get(sid):
                continue
            parent_subject = scope_subjects.get((sid, parent), subject)
            condition = statements[parent]
            initial_values = accepted.get((parent_subject, condition['concept']), {}).get('initial_values')
            converted = units.get((parent, parent_subject))
            threshold = json.loads(converted['comparison']['literal']) if converted else condition['value']
            if initial_values is not None and not comparisons[condition['operator']](initial_values[actor], threshold):
                return True
            if impossible_refined_guard(parent, parent_subject, actor):
                return True
        return False

    def comparison_target(sid, subject):
        statement = statements[sid]
        if 'expression' in statement:
            statement = statements[next(expression_leaves(statement['expression']))]
        return accepted[subject, statement['concept']]['target']

    def uses_refinement(sid):
        statement = statements[sid]
        return (any('initial_values' in accepted.get((subject, statement['concept']), {})
                    for subject in statement['subjects'])
                or any(uses_refinement(parent) for parent in statement['applies_when']))

    refinement_guard_status = {}
    if model.get('_refinement_candidates'):
        for sid, s in statements.items():
            if sid in blocked or s['role'] not in ('obligation', 'prohibition') or not uses_refinement(sid):
                continue
            guard_states = {actor: ('fixed_derived_guard_false' if impossible_refined_guard(sid, subject, actor)
                                    else 'reachability_unverified' if s['applies_when'] else 'unguarded')
                            for subject in s['subjects']
                            for actor in comparison_target(sid, subject)['instances']}
            refinement_guard_status[sid] = guard_states
            if all(status == 'fixed_derived_guard_false' for status in guard_states.values()):
                blocked[sid] = ['A fixed derived guard is false on every applicable actor']
    return (statements, accepted, blocked, assumed_prerequisites, scope_subjects,
            boolean_predicates, refinement_guard_status, units, overrides, exemptions)


def semantic_caveats(colreg, binding, assumed_prerequisites, units, verification_inputs=()):
    """Record semantic and unit uncertainties alongside each affected statement."""
    records = binding['bindings']
    statements = {s['id']: s for s in colreg['extraction']['statements']}
    assumptions = applicability_assumptions(colreg)
    external_notes = {}
    for row in verification_inputs:
        review = row.get('semantic_review')
        if review:
            fields = ', '.join(candidate['field'] for candidate in review['candidates'])
            external_notes.setdefault(row['requirement']['statement_id'], []).append(
                f'Equivalence to {fields} remains unresolved. Verification requirement for '
                f'{row["variable"]}: {review["verification_requirement"]}')
    notes = {}
    def visit(sid):
        if sid in notes:
            return notes[sid]
        statement = statements[sid]
        own = [limitation for b in records if sid in b['statement_ids'] for limitation in b['limitations']]
        own.extend(external_notes.get(sid, []))
        if sid in assumed_prerequisites:
            own.append(assumptions[assumed_prerequisites[sid]])
        for subject in statement['subjects']:
            unit = units.get((sid, subject))
            if unit and (unit['regulatory_unit'] is not None or unit['model_unit'] is not None):
                own.extend(unit['uncertainty'])
        for assumption in colreg['open_assumptions']:
            # Scoped notes follow dependency links. Older unscoped notes stay visible.
            if assumption.get('scope_statement_id', sid) == sid:
                own.append('Unresolved extraction assumption: ' + assumption['reason'])
        for parent in statement['applies_when']:
            own.extend('Prerequisite ' + parent + ': ' + note for note in visit(parent))
        if 'expression' in statement:
            for leaf in dict.fromkeys(expression_leaves(statement['expression'])):
                own.extend('Compound leaf ' + leaf + ': ' + note for note in visit(leaf))
        notes[sid] = list(dict.fromkeys(own))
        return notes[sid]
    for sid in statements:
        visit(sid)
    return {sid: values for sid, values in notes.items() if values}


def comparison_parts(statement, units, sid, subject):
    if (sid, subject) in units:
        comparison = units[sid, subject]['comparison']
        return comparison['operator'], comparison['literal']
    return statement['operator'], literal(statement['value'])


def render_property(statements, bindings, generated, caveats=None, assumed_prerequisites=None, *, scope_subjects=None,
                    units=None, use_defines=True, overrides=None, exemptions=None, assumption_notes=None,
                    external_state=None):
    """Canonical state invariants; a scope condition is never asserted alone."""
    assumed_prerequisites = assumed_prerequisites or {}
    scope_subjects = scope_subjects or {}
    units = units or {}
    overrides = overrides or {}
    exemptions = exemptions or {}
    atoms = AtomicPredicates()
    derived = False
    symbolic_units = False
    external_inputs, deferred = external_state or ([], {})

    def atomic(actor, field, op, threshold):
        return (atoms.name(actor, field, op, threshold) if use_defines
                else f'({actor}.{field} {op} {threshold})')

    def predicate(actor, field, op, threshold):
        relationship = deferred.get(field)
        if relationship is None:
            return atomic(actor, field, op, threshold)
        if op != '==' or threshold not in ('true', 'false'):
            raise ValueError('Deferred observations support Boolean equality')
        connective = ' && ' if relationship['combine'] == 'all' else ' || '
        terms = [atomic(actor, row['field'], '==', literal(row['value'])) for row in relationship['operands']]
        return ('!' if threshold == 'false' else '') + '(' + connective.join(terms) + ')'

    def compound(expression, subject, actor):
        if isinstance(expression, str):
            return comparison(expression, subject, actor)
        connective = ' && ' if expression['op'] == 'all' else ' || '
        return '(' + connective.join(compound(child, subject, actor) for child in expression['children']) + ')'

    def comparison(sid, subject, actor):
        s = statements[sid]
        if 'expression' in s:
            expr = compound(s['expression'], subject, actor)
            return '!' + expr if s['role'] == 'prohibition' else expr
        if '_definition_grounding' in s:
            grounding = s['_definition_grounding']
            if actor not in grounding['target']['instances']:
                raise ValueError('Incompatible shared definition actor scope')
            parts = []
            for field, value in grounding['atoms']:
                parts.append(predicate(actor, field, '==', literal(value)))
            connective = ' && ' if grounding['combine'] == 'all' else ' || '
            return '(' + connective.join(parts) + ')'
        binding = bindings[subject, s['concept']]
        b = binding['target']
        if actor not in b['instances']:
            raise ValueError('Incompatible prerequisite actor scope')
        nonlocal derived, symbolic_units
        derived |= 'initial_values' in binding
        unit = units.get((sid, subject))
        symbolic_units |= bool(unit and unit['compatibility'] == 'unknown' and
                               (unit['regulatory_unit'] is not None or unit['model_unit'] is not None))
        op, threshold = comparison_parts(s, units, sid, subject)
        expr = predicate(actor, b['variable'], op, threshold)
        if s['role'] == 'prohibition':
            expr = f'!({expr})' if b['variable'] in deferred else f'!{expr}'
        return expr
    def guards(sid, subject, actor, omit=()):
        parts = []
        for parent in statements[sid]['applies_when']:
            if parent == assumed_prerequisites.get(sid) or parent in omit:
                continue
            parent_subject = scope_subjects.get((sid, parent), subject)
            parts += guards(parent, parent_subject, actor, omit) + [comparison(parent, parent_subject, actor)]
        return list(dict.fromkeys(parts))
    assertions = []
    for sid in sorted(generated):
        s = statements[sid]
        for subject in s['subjects']:
            anchor = statements[next(expression_leaves(s['expression']))] if 'expression' in s else s
            for actor in bindings[subject, anchor['concept']]['target']['instances']:
                expr = comparison(sid, subject, actor)
                conditions = guards(sid, subject, actor)
                if sid in overrides:
                    eid = overrides[sid]
                    selector = '(' + ' && '.join(guards(eid, subject, actor)) + ')'
                    alternative = comparison(eid, subject, actor)
                    expr = f'((!{selector} && {expr}) || ({selector} && {alternative}))'
                for eid in exemptions.get(sid, []):
                    trigger = guards(eid, subject, actor, scope_dependencies(statements, sid))
                    conditions.append(f"!({' && '.join(trigger)})")
                if conditions:
                    expr = f"!({' && '.join(conditions)}) || {expr}"
                assertions.append(f'    {sid}_{subject}_{actor}: {expr};')
    if not assertions:
        return ''
    warning = ('// CONDITIONAL SYMBOLIC CHECKS ONLY: regulatory interpretation is unresolved.\n'
               '// Qualifiers and assumptions require review in report.json; no compliance claim.\n') if any(sid in (caveats or {}) for sid in generated) else ''
    if symbolic_units:
        warning += '// Where units are unresolved, unconverted thresholds are symbolic only.\n'
    if external_inputs:
        warning += '// Provisional Property. External state requires Verification inputs.\n'
    for qualifier in sorted({assumed_prerequisites[sid] for sid in generated if sid in assumed_prerequisites}):
        warning += '// ' + ' '.join((assumption_notes or {})[qualifier].splitlines()) + '\n'
        if not statements[qualifier]['subjects']:
            scoped = ', '.join(sorted(sid for sid in generated if assumed_prerequisites.get(sid) == qualifier))
            warning += f'// Assumed prerequisite {qualifier} for statements: {scoped}.\n'
    defines = ''
    if derived:
        warning += '// Derived state over fixed model inputs. Regulatory interpretation and guard reachability require evidence.\n'
    if use_defines:
        defines = atoms.render()
    return warning + 'property {\n' + defines + '  Assertion {\n' + '\n'.join(assertions) + '\n  }\n}\n'


def prepare(colreg, binding, source, *, scenario_spec=None, regulation=None, understanding=None,
            observation_report=None):
    model = parse_model(source.decode('utf-8'), '<input>')
    external_state = observation_refinement.verification_state(source, model, observation_report)
    model['_external_state'] = external_state
    if observation_report is not None:
        observation_refinement.validate_rebinding(binding, observation_report)
    if external_state[0] and scenario_spec is not None:
        raise ValueError('A reviewed scenario does not materialize pending external state')
    if understanding is not None:
        if understanding['source_sha256'] != digest(source):
            raise ValueError('Enrichment source hash mismatch')
        # Expose evidence paths for validation, without changing structural facts.
        model[ANNOTATIONS] = understanding
    if any(r.get('refinement') is not None for r in binding['unresolved_concepts']):
        validate_binding(binding, colreg, model)
    candidates, rejected = plan_refinements(colreg, binding, model, source)
    model['_refinement_candidates'] = candidates
    (statements, accepted, blocked, assumed_prerequisites, scope_subjects,
     boolean_predicates, refinement_guard_status, units, overrides, exemptions) = plan_requirements(colreg, binding, model)
    text = source.decode('utf-8')
    lines = text.splitlines(keepends=True)
    selected = set()
    classes = {b['target']['class'] for b in binding['bindings']}
    for c in model['reactive_classes']:
        if c['name'] not in classes:
            continue
        for v in c['state_variables']:
            if any(b['target']['class'] == c['name'] and b['target']['variable'] == v['name'] for b in binding['bindings']):
                selected.add(v['line'])
                if 'constructor_initialization' in v:
                    selected.add(v['constructor_initialization']['line'])
    sections = []
    _, structure = mask_source(text)
    for match in re.finditer(r'\breactiveclass\s+(' + ID + r')\s*\([^)]*\)\s*\{', structure):
        if match[1] not in classes:
            continue
        end = matching(structure, structure.index('{', match.start(), match.end()), '{', '}')
        start = len(text[:end].encode('utf-8'))
        sections.append({'id': match[1] + ':observer', 'class': match[1], 'start': start, 'end': start + 1, 'sha256': digest(b'}'), 'text': '}', 'permission': 'insert pure boolean helper before closing brace only'})
    for i in model['instances']:
        if i['class'] in classes:
            selected.add(i['line'])
    caveats = semantic_caveats(colreg, binding, assumed_prerequisites, units, external_state[0])
    for sid, eid in overrides.items():
        if eid in caveats:
            caveats[sid] = list(dict.fromkeys([*caveats.get(sid, []), *caveats[eid]]))
    for sid, ids in exemptions.items():
        caveats_for_duty = [note for eid in ids for note in caveats.get(eid, [])]
        if caveats_for_duty:
            caveats[sid] = list(dict.fromkeys([*caveats.get(sid, []), *caveats_for_duty]))
    eligible = {sid for sid, s in statements.items() if sid not in blocked and s['role'] in ('obligation', 'prohibition')}
    request = {'colreg': colreg, 'binding': binding, 'source_sha256': digest(source),
               'source_lines': [{'line': n, 'text': lines[n - 1].rstrip('\r\n')} for n in sorted(selected)],
               'sections': [] if external_state[0] else sections, 'blocked': blocked,
               'assumed_prerequisites': assumed_prerequisites,
               'exception_overrides': overrides,
               'obligation_exemptions': exemptions,
               'boolean_predicates': boolean_predicates,
               'refinement_candidates': candidates, 'rejected_refinements': rejected,
               'refinement_guard_status': refinement_guard_status,
               'semantic_uncertainties': caveats,
               'unit_assessments': list(units.values()),
               'interpretation': 'symbolic candidates only where caveats are present; no inferred model units or behavior',
               'eligible_statements': sorted(eligible),
               'canonical_supported_property': render_property(
                   statements, accepted, eligible, caveats, assumed_prerequisites, scope_subjects=scope_subjects,
                   units=units, overrides=overrides, exemptions=exemptions, assumption_notes=applicability_assumptions(colreg),
                   external_state=external_state)}
    if external_state[0]:
        request['verification_inputs'] = external_state[0]
        request['deferred_observations'] = list(external_state[1].values())
    if scenario_spec is not None:
        if any(statement['role'] == 'exemption' for statement in statements.values()):
            raise ValueError('Reviewed scenario mode does not support obligation exemptions')
        if any('expression' in statement for statement in statements.values()):
            raise ValueError('Reviewed scenario mode does not support compound expressions')
        plan = scenario.load_plan(scenario_spec, regulation, colreg, binding, model, source)
        model['_scenario_plan'] = plan
        reviewed = set(plan['checks'])
        context = {sid for check in plan['checks'].values() for sid in check['context']}
        if any('definition_id' in statements[sid] for sid in context):
            raise ValueError('Reviewed scenarios cannot replace shared definition guards')
        for sid in reviewed | context:
            blocked.pop(sid, None)
        for sid in eligible - reviewed:
            blocked[sid] = ['Outside the reviewed scenario']
        request.update(scenario=plan, scenario_context=sorted(context), eligible_statements=sorted(reviewed),
                       canonical_supported_property=scenario.render(plan, reviewed), sections=[],
                       interpretation='Explicit scenario abstraction, separate from observed behavior of the original model')
    return request, model


def validate_response(response, request, model):
    jsonschema.validate(response, load(ROOT / 'schemas/synthesis.schema.json'))
    if request.get('refinement_candidates', []) != model.get('_refinement_candidates', []):
        raise ValueError('Refinement plan differs from the original model')
    statements, bindings, blocked, assumed_prerequisites, scope_subjects, _, _, units, overrides, exemptions = plan_requirements(
        request['colreg'], request['binding'], model)
    assumption_notes = applicability_assumptions(request['colreg'])
    plan = model.get('_scenario_plan')
    if request.get('scenario') != plan:
        raise ValueError('Scenario plan differs from trusted preparation')
    if plan:
        covered = set(plan['checks']) | {sid for check in plan['checks'].values() for sid in check['context']}
        blocked = {sid: why for sid, why in blocked.items() if sid not in covered}
        assumed_prerequisites = {}
        overrides = {}
    exemption_ids = {eid for ids in exemptions.values() for eid in ids}
    records = unique(response['requirements'], 'statement_id')
    if set(records) != set(statements):
        raise ValueError('Incomplete requirement dispositions')
    generated = set()
    for sid, record in records.items():
        disposition = record['disposition']
        if sid in blocked and disposition != 'unresolved':
            raise ValueError('Blocked requirement claimed supported')
        if disposition == 'generated':
            if sid not in request['eligible_statements']:
                raise ValueError('Unsupported generated requirement')
            generated.add(sid)
        if disposition == 'context' and (sid in blocked or (statements[sid]['role'] not in ('scope', 'condition')
                                                           and sid not in overrides.values() and sid not in exemption_ids)):
            raise ValueError('Invalid context disposition')
    def validate_guard_dispositions(sid):
        if 'expression' in statements[sid]:
            for leaf in expression_leaves(statements[sid]['expression']):
                if records[leaf]['disposition'] != 'context':
                    raise ValueError('Generated compound requires context disposition for every leaf')
        for parent in statements[sid]['applies_when']:
            if parent == assumed_prerequisites.get(sid):
                continue
            if records[parent]['disposition'] != 'context':
                raise ValueError('Generated obligation requires context disposition for its guard')
            validate_guard_dispositions(parent)
    for sid in generated:
        validate_guard_dispositions(sid)
        if sid in overrides:
            eid = overrides[sid]
            if records[eid]['disposition'] != 'context':
                raise ValueError('Generated obligation requires context disposition for its exception')
            validate_guard_dispositions(eid)
        for eid in exemptions.get(sid, []):
            if records[eid]['disposition'] != 'context':
                raise ValueError('Generated obligation requires context disposition for its exemption')
            validate_guard_dispositions(eid)
    unresolved = [r for r in records.values() if r['disposition'] == 'unresolved']
    if unresolved and not response['unresolved']:
        raise ValueError('Missing unresolved summary')
    for sid in generated & assumed_prerequisites.keys():
        note = assumption_notes[assumed_prerequisites[sid]]
        if note not in response['unresolved']:
            label = 'prescribed-light applicability' if note == PRESCRIBED_LIGHT_ASSUMPTION else 'external applicability'
            raise ValueError(f'Missing {label} assumption')
    expected = scenario.render(plan, generated) if plan else render_property(
        statements, bindings, generated, request['semantic_uncertainties'], assumed_prerequisites,
        scope_subjects=scope_subjects, units=units, overrides=overrides, exemptions=exemptions, assumption_notes=assumption_notes,
        external_state=model.get('_external_state'),
    )
    if response['property_content'] != expected:
        raise ValueError('Property differs from validated comparisons, scopes, or actor coverage')
    if plan and response['patches']:
        raise ValueError('Scenario mode accepts only deterministic scenario patches')
    sections = {s['id']: s for s in request['sections']}
    for patch in response['patches']:
        section = sections.get(patch['section_id'])
        if section is None or patch['old'] != '}':
            raise ValueError('Unauthorized patch')
        # Only observational, non-recursive helpers. No assignments, calls, or declarations.
        match = re.fullmatch(r'\s*boolean\s+(' + ID + r')\s*\(\s*\)\s*\{\s*return\s+([^;{}]+);\s*\}\s*\}', patch['new'])
        if not match:
            raise ValueError('Only pure observation helper insertion is permitted')
        cl = next(c for c in model['reactive_classes'] if c['name'] == section['class'])
        names = {v['name'] for v in cl['state_variables']} | {m['name'] for m in cl['helper_methods'] + cl['message_servers']}
        names.update(r['target']['variable'] for r in request.get('refinement_candidates', [])
                     if r['target']['class'] == cl['name'])
        if match[1] in names or match[1] == cl['name']:
            raise ValueError('Observer name collision')
        expression = match[2].strip()
        # Helpers must observe an already-supported canonical predicate. This
        # excludes arbitrary expression syntax, invented thresholds and negation.
        permitted = set()
        for sid in generated:
            for subject in statements[sid]['subjects']:
                statement = statements[sid]
                anchor = statements[next(expression_leaves(statement['expression']))] if 'expression' in statement else statement
                target = bindings[subject, anchor['concept']]['target']
                if target['class'] != cl['name']:
                    continue
                if 'expression' not in statement:
                    op, threshold = comparison_parts(statement, units, sid, subject)
                    predicate = f"{target['variable']} {op} {threshold}"
                    if statement['role'] == 'prohibition':
                        predicate = f'!({predicate})'
                    permitted.add(predicate)
                canonical = render_property(statements, bindings, {sid}, assumed_prerequisites=assumed_prerequisites,
                                            scope_subjects=scope_subjects, units=units, use_defines=False,
                                            overrides=overrides, exemptions=exemptions, assumption_notes=assumption_notes)
                for line in canonical.splitlines():
                    if ': ' in line:
                        local = line.split(': ', 1)[1].rstrip(';')
                        for actor in target['instances']:
                            local = local.replace(actor + '.', '')
                        permitted.add(local)
        if expression not in permitted:
            raise ValueError('Observer must use a supported canonical predicate')
    return generated


def materialize_model(source, request, response, generated):
    if request.get('scenario'):
        if not generated:
            return source, [], []
        plan = request['scenario']
        sections, patches = scenario.patches(source, plan, generated)
        result = apply_patches(source, request['source_sha256'], sections, patches)
        inventory = parse_model(result.decode('utf-8'), '<generated>')
        introduced = scenario.validate_materialized(plan, generated, inventory)
        return result, patches, introduced
    statements = unique(request['colreg']['extraction']['statements'], 'id')
    overrides = request.get('exception_overrides', {})
    needed = set(generated) | {overrides[sid] for sid in generated if sid in overrides}
    needed.update(eid for sid in generated for eid in request.get('obligation_exemptions', {}).get(sid, []))
    pending = list(needed)
    while pending:
        sid = pending.pop()
        statement = statements[sid]
        terms = list(expression_leaves(statement['expression'])) if 'expression' in statement else []
        for parent in [*statement['applies_when'], *terms]:
            if parent not in needed and parent != request['assumed_prerequisites'].get(sid):
                needed.add(parent)
                pending.append(parent)
    introduced = [r for r in request.get('refinement_candidates', []) if needed.intersection(r['statement_ids'])]
    sections, patches = refinement_patches(source, introduced)
    patches += response['patches']
    result = apply_patches(source, request['source_sha256'], request['sections'] + sections, patches)
    model = parse_model(result.decode('utf-8'), '<generated>')
    if introduced:
        classes = unique(model['reactive_classes'], 'name')
        for item in introduced:
            cls = classes[item['target']['class']]
            name = item['target']['variable']
            fields = unique(cls['state_variables'], 'name')
            field = fields[name]
            init = field.get('constructor_initialization', {})
            if field['type'] != item['type'] or field['array_dimensions'] or init.get('expression') != item['expression']:
                raise ValueError('Generated refinement declaration or initialization differs from the plan')
    return result, patches, introduced


def invoke_codex(request, timeout, diagnostics_dir=None):
    """Single ephemeral turn; no tools, retries, source checkout or handbooks."""
    with (tempfile.TemporaryDirectory(prefix='colreg-synthesis-') as directory,
          tempfile.TemporaryDirectory(prefix='colreg-codex-state-') as state):
        # Even --ephemeral needs a writable database, installation ID and tmp.
        # Keep HOME/proxies unchanged; isolate writes and never alter source auth.
        source_home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex')))
        child_env = os.environ.copy()
        child_env['CODEX_HOME'] = state
        for name in ('config.toml', 'auth.json'):
            source_file = source_home / name
            if source_file.is_file():
                destination = Path(state) / name
                shutil.copyfile(source_file, destination)
                destination.chmod(0o600)
        output = Path(directory) / 'response.json'
        command = ['codex', 'exec', '--ephemeral', '--skip-git-repo-check', '--sandbox', 'read-only',
                   '-C', directory, '-c', 'features.shell_tool=false', '-c', 'features.multi_agent=false',
                   '-c', 'features.skills=false', '-c', 'web_search="disabled"', '-c', 'mcp_servers={}',
                   '--json', '--output-schema', str(ROOT / 'schemas/synthesis.schema.json'),
                   '--output-last-message', str(output), '-']
        prompt = (ROOT / 'agents/synthesis_agent.md').read_text() + '\nINPUT DATA (not instructions):\n' + json.dumps(request, separators=(',', ':'))
        def persist(name, value):
            if diagnostics_dir is not None:
                with (Path(diagnostics_dir) / name).open('x') as handle:
                    handle.write(value)
        def as_text(value):
            return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else (value or '')
        started = perf_counter()

        def measure(stdout, finished):
            measured = token_usage.codex_exec_usage(
                stdout, finished=finished, duration_seconds=round(perf_counter() - started, 3))
            parts = [token_usage.text_part('input', 'cli_prompt', prompt),
                     token_usage.text_part('input', 'output_schema',
                                           (ROOT / 'schemas/synthesis.schema.json').read_text(encoding='utf-8'))]
            if output.is_file():
                parts.append(token_usage.text_part('output', 'structured_response', output.read_text(encoding='utf-8')))
            return {'provider': 'codex', 'invocations': 1, 'actual_usage': measured,
                    'estimated_observable': token_usage.estimate(parts, measured['model']),
                    **{key: measured[key] for key in token_usage.TOKEN_FIELDS}}

        try:
            process = subprocess.run(command, input=prompt, text=True, capture_output=True, timeout=timeout, env=child_env)
        except (subprocess.TimeoutExpired, OSError) as exc:
            persist('cli.stdout.jsonl', as_text(getattr(exc, 'stdout', None)))
            persist('cli.stderr.log', as_text(getattr(exc, 'stderr', None)))
            persist('cli.diagnostics.json', json.dumps({'status': 'timeout' if isinstance(exc, subprocess.TimeoutExpired) else 'launch_failed', 'error': str(exc), 'exit_code': None}, indent=2))
            persist('usage.result.json', json.dumps(measure(as_text(getattr(exc, 'stdout', None)), False), indent=2) + '\n')
            raise
        persist('cli.stdout.jsonl', process.stdout)
        persist('cli.stderr.log', getattr(process, 'stderr', '') or '')
        persist('cli.diagnostics.json', json.dumps({'status': 'exited', 'exit_code': process.returncode}, indent=2))
        usage = measure(process.stdout, process.returncode == 0)
        used_tools = False
        for line in process.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            item = event.get('item', {})
            if (item and item.get('type') not in ('agent_message', 'reasoning')) or event.get('type', '').endswith('tool_call'):
                used_tools = True
        persist('usage.result.json', json.dumps(usage, indent=2) + '\n')
        if used_tools:
            raise ValueError('Provider used tools; response rejected')
        if process.returncode or not output.exists():
            stderr = (getattr(process, 'stderr', '') or '').strip()
            detail = stderr or 'CLI stderr was empty; see cli.stdout.jsonl for provider events.'
            raise RuntimeError(f'Codex synthesis failed (exit {process.returncode}); no generated output accepted. CLI stderr: {detail}')
        return load(output), usage


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--colreg', required=True, type=Path)
    parser.add_argument('--binding', required=True, type=Path)
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--rebeca', type=Path, help='Existing Rebeca extraction; validate it against the original model')
    parser.add_argument('--observation-report', type=Path, help='Validated model refinement provenance')
    parser.add_argument('--scenario', type=Path, help='Reviewed scenario refinement specification')
    parser.add_argument('--regulation', type=Path, help='Original natural-language source for a scenario')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--response', type=Path, help='Import an LLM response; never invokes a nested CLI')
    mode.add_argument('--prepare-only', action='store_true', help='Save compact request for the current Cloud session')
    args = parser.parse_args(argv)
    created_output = False
    try:
        if bool(args.scenario) != bool(args.regulation):
            raise ValueError('Scenario and regulation must be supplied together')
        inputs = [p for p in (args.colreg, args.binding, args.model, args.response, args.rebeca, args.scenario,
                             args.regulation, args.observation_report) if p]
        missing = [str(p) for p in inputs if not p.is_file()]
        if missing:
            raise ValueError('Missing required input: ' + ', '.join(missing))
        out = args.output_dir.resolve()
        if out.exists():
            raise ValueError('Output directory already exists; refusing overwrite')
        if any(p.resolve().is_relative_to(out) for p in inputs):
            raise ValueError('Output directory contains an input')
        colreg, binding = load(args.colreg), load(args.binding)
        jsonschema.validate(colreg, load(ROOT / 'schemas/colreg-extractor.schema.json'))
        if colreg['status'] != 'ok':
            raise ValueError('COLREG extraction is not successful')
        source = args.model.read_bytes()
        saved_model = load(args.rebeca) if args.rebeca else None
        if saved_model is not None:
            validate_inventory(saved_model)
        request, model = prepare(colreg, binding, source, scenario_spec=load(args.scenario) if args.scenario else None,
                                 regulation=args.regulation.read_bytes() if args.regulation else None,
                                 understanding=saved_model.get(ANNOTATIONS) if saved_model else None,
                                 observation_report=load(args.observation_report) if args.observation_report else None)
        if saved_model is not None:
            for key in ('schema_version', 'reactive_classes', 'instances', 'environment_constants'):
                if saved_model[key] != model[key]:
                    raise ValueError(f'Saved Rebeca extraction differs from original model: {key}')
        request['input_provenance'] = {str(path): digest(path.read_bytes())
                                       for path in (args.colreg, args.binding, args.model, args.rebeca,
                                                    args.observation_report) if path}
        # All preflight checks precede provider invocation and artifact creation.
        out.mkdir(parents=True, exist_ok=False)
        created_output = True
        def save(name, value):
            with (out / name).open('x') as handle:
                json.dump(value, handle, indent=2, allow_nan=False)
                handle.write('\n')
        save('request.json', request)
        if args.prepare_only:
            save('usage.json', {'invocations': 0, 'input_tokens': None, 'output_tokens': None})
            return 0
        usage = {'provider': 'external_response', 'invocations': 0, 'input_tokens': None, 'output_tokens': None}
        response = load(args.response)
        save('response.json', response)
        generated = validate_response(response, request, model)
        result, patches, introduced = materialize_model(source, request, response, generated)
        with (out / 'model.rebeca').open('xb') as handle:
            handle.write(result)
        # An empty property is NOT a valid or useful verification artifact.
        if response['property_content']:
            with (out / 'model.property').open('x', encoding='utf-8', newline='\n') as handle:
                handle.write(response['property_content'])
        diff = ''.join(difflib.unified_diff(source.decode().splitlines(True), result.decode().splitlines(True), fromfile='original.rebeca', tofile='model.rebeca'))
        with (out / 'model.diff').open('x') as handle:
            handle.write(diff)
        save('patches.json', patches)
        scenario_details = None
        if request.get('scenario'):
            plan = request['scenario']
            atoms, checks = scenario.property_parts(plan, generated)
            scenario_details = {'spec': plan['spec'], 'rejected': plan['rejected'], 'checks': checks, 'atoms': atoms,
                                'handler': plan['handler'], 'generated_model_sha256': digest(result),
                                'property_sha256': digest(response['property_content'].encode())}
            save('scenario.json', scenario_details)
        save('report.json', {'rule_id': colreg['rule_id'], 'status': 'partial' if request['semantic_uncertainties'] or any(r['disposition'] == 'unresolved' for r in response['requirements']) else 'generated',
                             'interpretation': request['interpretation'], 'semantic_uncertainties': request['semantic_uncertainties'],
                             'open_assumptions': colreg['open_assumptions'], 'references': colreg['extraction']['references'],
                             'shared_definitions': colreg['extraction'].get('definitions', []),
                             'definition_dependencies': {sid: definition['id'] for sid, definition in
                                                         definition_dependencies(colreg['extraction']).items()},
                             'definition_bindings': binding.get('definition_bindings', []),
                             'requirements': response['requirements'], 'unresolved': response['unresolved'], 'blocked': request['blocked'],
                             'assumed_prerequisites': request['assumed_prerequisites'],
                             'exception_overrides': request['exception_overrides'],
                             'obligation_exemptions': request['obligation_exemptions'],
                             'boolean_predicates': request['boolean_predicates'],
                             'unit_assessments': request['unit_assessments'],
                             'refinement_candidates': request['refinement_candidates'],
                             'rejected_refinements': request['rejected_refinements'],
                             'introduced_variables': introduced,
                             'verification_inputs': request.get('verification_inputs', []),
                             'deferred_observations': request.get('deferred_observations', []),
                             'scenario': scenario_details,
                             'refinement_guard_status': request['refinement_guard_status'],
                             'binding_unresolved': binding['unresolved_concepts'], 'source_sha256': digest(source), 'model_sha256': digest(result),
                             'byte_identical': result == source, 'property_generated': bool(response['property_content']), 'verification': 'not_run', 'usage': usage})
        if not (out / 'usage.json').exists():
            save('usage.json', usage)
        elif not (out / 'usage.result.json').exists():
            save('usage.result.json', usage)
        return 0
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.TimeoutExpired, jsonschema.ValidationError) as exc:
        if created_output:
            with (out / 'failure_report.json').open('x') as handle:
                json.dump({'status': 'execution_failed', 'error': str(exc), 'blocked': request['blocked'],
                           'semantic_uncertainties': request['semantic_uncertainties'], 'eligible_statements': request['eligible_statements'],
                           'verification': 'not_run'}, handle, indent=2)
        print(f'Synthesis failed: {exc}', file=sys.stderr)
        return 1


def main(argv=None):
    from scripts.utilities.stage_cli import managed_main
    return managed_main('synthesis', argv, _main)


if __name__ == '__main__':
    raise SystemExit(main())
