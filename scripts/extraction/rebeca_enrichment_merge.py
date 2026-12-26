"""Validate a source-anchored enrichment patch and merge it into a copy of the inventory."""
from bisect import bisect_right
from copy import deepcopy
from hashlib import sha256
import json
import re

from jsonschema import Draft202012Validator

from scripts.extraction import rebeca_extractor as parser
from scripts.utilities.experiment_store import ROOT

PATCH_SCHEMA = ROOT / 'schemas/rebeca-understanding-patch.schema.json'
STRUCTURAL_SCHEMA = ROOT / 'schemas/rebeca_extraction.schema.json'
ANNOTATIONS = 'understanding'
LOCAL_ARRAY = re.compile(r'\b(?:boolean|byte|short|int|float|double)\s*'
                         r'(?:\[\s*\d+\s*\]\s*)+(' + parser.ID + r')\s*;')
TABLE_ENTRY = re.compile(r'\s*(' + parser.ID + r')(?:\[\s*\d+\s*\])+\s*=\s*'
                         r'(?:true|false|[+-]?\d+(?:\.\d+)?)\s*;')
LOCAL_DECL = re.compile(rf'\b(?:int|byte|double|boolean|float|long|short|char|String)\b'
                        rf'(?P<dims>(?:\s*\[[^\]]*\])*)\s*(?P<names>{parser.ID}\b[^;]*);')


class UnknownStructure(ValueError):
    """An annotation names a structural entity absent from the model."""


def names_in(expression):
    return set(re.findall(rf'(?<![\w.]){parser.ID}\b(?!\s*\()', expression))


def statement_prefix(code, block, position):
    return re.split(r'[;{}]', code[block['begin'] + 1:position])[-1].strip()


def direct_statement(code, block, position):
    prefix = code[block['begin'] + 1:position]
    return prefix.count('{') == prefix.count('}') and not statement_prefix(code, block, position)


def compact(value, *, sort_keys=False):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=sort_keys, allow_nan=False)


def skeleton_hash(skeleton):
    return sha256(compact(skeleton, sort_keys=True).encode()).hexdigest()


def validate_inventory(inventory):
    """Accept a legacy inventory or the same structural contract with a patch attached."""
    core = ({key: value for key, value in inventory.items() if key != ANNOTATIONS}
            if isinstance(inventory, dict) else inventory)
    Draft202012Validator(json.loads(STRUCTURAL_SCHEMA.read_bytes())).validate(core)
    if ANNOTATIONS in inventory:
        patch = inventory[ANNOTATIONS]
        Draft202012Validator(json.loads(PATCH_SCHEMA.read_bytes())).validate(patch)
        if patch['skeleton_sha256'] != skeleton_hash(core):
            raise ValueError('Enrichment skeleton hash does not match the inventory')
    return core


def check_skeleton(source, skeleton):
    Draft202012Validator(json.loads(STRUCTURAL_SCHEMA.read_bytes())).validate(skeleton)
    # Match the deterministic CLI's decoding and universal newline handling.
    text = source.decode('utf-8-sig')
    parsed = parser.parse_model(text.replace('\r\n', '\n').replace('\r', '\n'), skeleton['source']['path'])
    if skeleton_hash(parsed) != skeleton_hash(skeleton):
        raise ValueError('Deterministic inventory does not match the supplied Rebeca source')
    return text


class SourceEvidence:
    """Lexical witnesses for existing symbols, assignments, guards and sends."""

    def __init__(self, text, skeleton):
        self.text = text
        self.clean, self.code = parser.mask_source(text)
        self.lines = re.findall(r'[^\r\n]*(?:\r\n|[\r\n])|[^\r\n]+', text)
        self.offsets = [0]
        for line in self.lines:
            self.offsets.append(self.offsets[-1] + len(line))
        self.classes = {c['name']: c for c in skeleton['reactive_classes']}
        self.env = {v['name']: v for v in skeleton['environment_constants']}
        self.methods = {}
        self.class_spans = {}
        last = 0
        for match in re.finditer(rf'\breactiveclass\s+({parser.ID})\s*\([^)]*\)\s*\{{', self.code):
            if match.start() < last:
                continue
            name = match[1]
            end = parser.matching(self.code, match.end() - 1, '{', '}')
            self.class_spans[name] = (match.start(), end)
            last = end + 1
            for block in parser.find_top_level_blocks(self.clean, self.code, match.end(), end):
                head = parser.HEADER.fullmatch(parser.simplified(block['header']))
                if head:
                    method = head['name']
                    kind = ('message_server' if head['msgsrv'] else
                            'constructor' if method == name else 'helper_method')
                    key = (name, kind, method)
                    self.methods[key] = {**block, 'parameters': parser.parse_parameters(head['params'])}
        self.context_lines = self.source_context()
        self._param_flows = None

    def _build_param_flows(self):
        """Map (env_constant, method_key) to parameter names unambiguously supplied by that constant."""
        by_name = {}
        for key in self.methods:
            by_name.setdefault(key[2], []).append(key)
        # Collect argument expressions per method parameter index across all call sites.
        call_args = {key: [set() for _ in block['parameters']] for key, block in self.methods.items()}
        for caller_key, caller_block in self.methods.items():
            caller_actor = caller_key[0]
            body = self.code[caller_block['begin'] + 1:caller_block['end']]
            for match in re.finditer(rf'(?<![\w.])(?:({parser.ID})\s*\.\s*)?({parser.ID})\s*\(', body):
                receiver, callee = match[1], match[2]
                candidates = by_name.get(callee)
                if not candidates:
                    continue
                if receiver in (None, 'self'):
                    target_keys = [k for k in candidates if k[0] == caller_actor]
                else:
                    target_keys = candidates if len(candidates) == 1 else []
                if len(target_keys) != 1:
                    continue
                target_key = target_keys[0]
                opening = match.end() - 1
                try:
                    closing = parser.matching(body, opening, '(', ')')
                except ValueError:
                    continue
                raw_args = parser.split_top_level(body[opening + 1:closing]) if body[opening + 1:closing].strip() else []
                params = self.methods[target_key]['parameters']
                if len(raw_args) != len(params):
                    continue
                for idx, expr in enumerate(raw_args):
                    stripped = expr.strip()
                    is_self_forward = (caller_key == target_key and stripped == params[idx]['name'])
                    if not is_self_forward:
                        call_args[target_key][idx].add(stripped)
        flows = {}
        for key, per_param in call_args.items():
            block = self.methods[key]
            shadowed = set()
            for decl in LOCAL_DECL.finditer(self.code, block['begin'] + 1, block['end']):
                for name_expr in parser.split_top_level(decl['names']):
                    local = re.match(parser.ID, name_expr.strip())
                    if local:
                        shadowed.add(local[0])
            for idx, args in enumerate(per_param):
                if len(args) == 1:
                    only = next(iter(args))
                    param = block['parameters'][idx]['name']
                    if only in self.env and param not in shadowed:
                        flows.setdefault((only, key), set()).add(param)
        return flows

    def _constant_params_for(self, env_name, method_key):
        if self._param_flows is None:
            self._param_flows = self._build_param_flows()
        return self._param_flows.get((env_name, method_key), set())

    def source_context(self):
        """Retain source lines except for repetitive literal writes to local lookup arrays."""
        context = self.lines.copy()
        for (actor, _, _), block in self.methods.items():
            start, stop = block['begin'] + 1, block['end']
            protected = self.env.keys() | {
                item['name'] for group in ('state_variables', 'known_rebecs') for item in self.classes[actor][group]
            } | {item['name'] for item in block['parameters']}
            locals_ = {decl[1]: decl.end() for decl in LOCAL_ARRAY.finditer(self.code, start, stop)
                       if decl[1] not in protected}
            if not locals_:
                continue
            for index in range(bisect_right(self.offsets, start) - 1, bisect_right(self.offsets, stop) - 1):
                raw = self.lines[index].rstrip('\r\n')
                if len(raw) < 1024:
                    continue
                entries = list(TABLE_ENTRY.finditer(raw))
                if (len(entries) < 32 or entries[0].start() or raw[entries[-1].end():].strip()
                        or any(a.end() != b.start() for a, b in zip(entries, entries[1:]))):
                    continue
                name = entries[0][1]
                if locals_.get(name, stop) > self.offsets[index] or any(e[1] != name for e in entries):
                    continue
                kept = raw[:entries[1].end()]
                ending = self.lines[index][len(raw):]
                context[index] = (f'{kept} /* {len(entries) - 3} local literal table entries omitted */ '
                                  + entries[-1][0] + ending)
        return context

    def quote(self, evidence):
        line, quoted = evidence['line'], evidence['quote']
        if not 1 <= line <= len(self.lines):
            raise ValueError(f'Evidence line out of range: {line}')
        raw = self.lines[line - 1].rstrip('\r\n')
        if quoted not in raw:
            raise ValueError(f'Quotation does not appear on source line {line}')
        if quoted not in self.context_lines[line - 1]:
            raise ValueError(f'Quotation on source line {line} was elided from the agent context')
        column = raw.index(quoted)
        if raw.find(quoted, column + 1) >= 0:
            raise ValueError(f'Ambiguous quotation on source line {line}')
        start = self.offsets[line - 1] + column
        return start, start + len(quoted)

    def comment(self, span):
        start, end = span
        return self.clean[start:end] != self.text[start:end]

    def declaration_comment(self, span, declaration):
        start, end = span
        if not self.comment(span):
            return False
        line = declaration['line']
        start_line = bisect_right(self.offsets, start)
        if start_line == line:
            return True
        # A contiguous comment immediately above the declaration is associated.
        return start_line < line and all(
            self.text[self.offsets[i]:self.offsets[i + 1]].strip()
            and not self.clean[self.offsets[i]:self.offsets[i + 1]].strip()
            for i in range(start_line - 1, line - 1)
        )

    def method(self, actor, item):
        key = (actor, item['kind'], item['method'])
        if key not in self.methods:
            raise UnknownStructure(f'Unknown caller method: {key}')
        return self.methods[key]

    def state(self, actor, variable):
        if actor not in self.classes:
            raise UnknownStructure(f'Unknown class: {actor}')
        for v in self.classes[actor]['state_variables']:
            if v['name'] == variable:
                return v
        raise UnknownStructure(f'Unknown state variable: {actor}.{variable}')

    def operation(self, item, block, pattern):
        start, end = self.quote(item['evidence'])
        # Include a same-line method header if quoted, but match only in its body.
        start = max(start, block['begin'] + 1)
        end = min(end, block['end'])
        matches = list(pattern.finditer(self.code, start, end))
        if len(matches) != 1:
            raise ValueError(f'Expected one matching operation in evidence on line {item["evidence"]["line"]}')
        return matches[0]

    def control(self, item, block, operation):
        guard = item.get('guard')
        if item['control'] == 'conditional' and guard is not None:
            start, end = self.quote(guard)
            if not block['begin'] < start <= end <= operation:
                raise ValueError('Guard evidence falls outside the caller or after the operation')
            ops = list(re.finditer(r'\b(?:if|while|for)\s*\(', self.code[start:end]))
            if len(ops) == 1:
                opening = start + ops[0].end() - 1
                closing = parser.matching(self.code, opening, '(', ')')
                body = re.match(r'\s*\{', self.code[closing+1:block['end']])
                if (closing < end and body and closing + body.end() < operation
                        < parser.matching(self.code, closing + body.end(), '{', '}')):
                    return
            raise ValueError('Guard does not lexically enclose the cited operation')
        if guard is not None or item['control'] == 'conditional':
            raise ValueError('Only conditional operations may claim a guard and must cite it')
        if item['control'] == 'unconditional' and not direct_statement(self.code, block, operation):
            raise ValueError('Cannot confirm a direct top-level operation')

    def dependencies(self, block, match, end, allowed, claimed):
        if not claimed:
            return []
        start = block['begin'] + 1
        # Later writes cannot flow back to a top-level use. For a nested use,
        # include later mutations because a loop may execute the use again.
        scope_end = match.start() if direct_statement(self.code, block, match.start()) else block['end']
        writes = list(parser.ASSIGN.finditer(self.code, start, scope_end))
        # Only follow uniquely defined, top-level scalar locals. List other
        # locals too so shadowed field names cannot terminate a chain.
        locals_ = {}
        for declaration in LOCAL_DECL.finditer(self.code, start, block['end']):
            for name_expression in parser.split_top_level(declaration['names']):
                local = re.match(parser.ID, name_expression.strip())
                if not local:
                    continue
                name = local[0]
                simple = (not declaration['dims'] and declaration['names'].strip() == name_expression.strip()
                          and direct_statement(self.code, block, declaration.start()))
                locals_[name] = declaration if simple and name not in locals_ else None

        def trace(name, uses, before):
            if name in uses and name not in locals_:
                return []
            for local in sorted(uses & locals_.keys()):
                declaration = locals_[local]
                definitions = [w for w in writes if w['name'] == local]
                if declaration is None or len(definitions) != 1:
                    continue
                definition = definitions[0]
                if (definition['op'] != '=' or definition['indices'].strip()
                        or not declaration.start('names') <= definition.start() < before
                        or not (definition.start() == declaration.start('names')
                                or direct_statement(self.code, block, definition.start()))):
                    continue
                # A prefix increment/decrement is not indexed by ASSIGN.
                if re.search(rf'(?:\+\+|--)\s*{re.escape(local)}\b', self.code[start:scope_end]):
                    continue
                finish = self.code.find(';', definition.end(), before)
                if finish < 0:
                    continue
                expression = self.code[definition.end():finish]
                # Limit intermediate expressions to side-effect-free scalar
                # arithmetic. Calls, additional assignments, and array reads
                # need analysis beyond this lexical validator.
                if (not re.fullmatch(r'[\w\s.+*/%()-]+', expression)
                        or re.search(rf'\b{parser.ID}\s*\(|\+\+|--', expression)):
                    continue
                chain = trace(name, names_in(expression), definition.start())
                if chain is not None:
                    return [{'local': local, 'line': bisect_right(self.offsets, definition.start()),
                             'assignment': parser.simplified(self.clean[definition.start():finish])}, *chain]
            return None

        rhs = self.code[match.end():end]
        # Keep both the written array's indices and any indexed reads on the
        # RHS out of the value category.
        values, indices = [], [match['indices']]
        cursor = 0
        while (opening := rhs.find('[', cursor)) >= 0:
            values.append(rhs[cursor:opening])
            closing = parser.matching(rhs, opening, '[', ']')
            indices.append(rhs[opening + 1:closing])
            cursor = closing + 1
        values.append(rhs[cursor:])
        contexts = {'value': names_in(' '.join(values)), 'index': names_in(' '.join(indices))}
        findings = []
        for name in dict.fromkeys(claimed):
            count = len(findings)
            if name in allowed and name not in locals_:
                for role, uses in contexts.items():
                    chain = trace(name, uses, match.start())
                    if chain is not None:
                        findings.append({'name': name, 'kind': f'{"indirect" if chain else "direct"}_{role}',
                                         'via': chain})
            if len(findings) == count:
                raise ValueError(f'Unsupported assignment dependency: {name}')
        return findings

    def update(self, actor, variable, item):
        block = self.method(actor, item)
        match = self.operation(item, block, parser.ASSIGN)
        if match['name'] != variable:
            raise ValueError(f'Cited assignment does not write {actor}.{variable}')
        # Reuse the parser's conservative local shadowing and write detection.
        record = parser.parse_method(block, self.clean, self.code, actor, {variable})
        if not record['state_writes']:
            raise ValueError(f'Cited assignment is not a recognized state write to {actor}.{variable}')
        end = self.code.find(';', match.end(), block['end'])
        if (end < 0 or parser.simplified(self.clean[match.start():end])
                != parser.simplified(item['assignment'].rstrip(';'))):
            raise ValueError('Assignment text does not match the source')
        allowed = self.env.keys() | {v['name'] for v in self.classes[actor]['state_variables']} | {
            p['name'] for p in block['parameters']}
        self.control(item, block, match.start())
        return self.dependencies(block, match, end, allowed, item.get('depends_on', []))

    def interaction_target(self, item):
        actor, target, server = item['class'], item['target'], item['server']
        block = self.method(actor, item)
        declared = {v['name']: v['type'] for v in self.classes[actor]['known_rebecs']}
        declared.update({v['name']: v['type'] for v in block['parameters']})
        receiver = actor if target == 'self' else declared.get(target)
        if receiver not in self.classes:
            raise UnknownStructure(f'Unknown message destination: {target}')
        if server not in {m['name'] for m in self.classes[receiver]['message_servers']}:
            raise UnknownStructure(f'Unknown target message server: {receiver}.{server}')
        return block

    def interaction(self, item):
        block = self.interaction_target(item)
        target, server = item['target'], item['server']
        qualifier = rf'{re.escape(target)}\s*\.\s*'
        if target == 'self':
            qualifier = rf'(?:{qualifier})?'
        call = re.compile(rf'(?<![\w.]){qualifier}{re.escape(server)}\s*\(')
        match = self.operation(item, block, call)
        prefix = statement_prefix(self.code, block, match.start())
        if prefix and prefix != 'else':
            guard = re.match(r'(?:else\s+)?(?:if|while|for)\s*\(', prefix)
            if not guard or parser.matching(prefix, guard.end() - 1, '(', ')') != len(prefix) - 1:
                raise ValueError('Cited call is not a message-send statement')
        position = parser.matching(self.code, match.end() - 1, '(', ')') + 1
        timing = {}
        while clause := re.match(r'\s*(after|deadline)\s*\(', self.code[position:block['end']]):
            opening = position + clause.end() - 1
            closing = parser.matching(self.code, opening, '(', ')')
            timing[clause[1]] = parser.simplified(self.clean[opening+1:closing])
            position = closing + 1
        if not self.code[position:block['end']].lstrip().startswith(';'):
            raise ValueError('Cited call is not a complete supported message send')
        declared_timing = {name: parser.simplified(item[name]) for name in ('after', 'deadline') if name in item}
        if declared_timing != timing:
            raise ValueError('Timing annotations do not match the source send')
        self.control(item, block, match.start())

    def variable_evidence(self, item, declaration, actor=None):
        name = item['name']

        def associated(span):
            start, end = span
            if actor is not None:
                class_start, class_end = self.class_spans[actor]
                if not class_start <= start < end <= class_end + 1:
                    return False
            if self.declaration_comment(span, declaration):
                return True
            if actor is None:
                used = names_in(self.code[start:end])
                if name in used:
                    return True
                for key, block in self.methods.items():
                    if block['begin'] < start < end <= block['end']:
                        if self._constant_params_for(name, key) & used:
                            return True
                return False
            if bisect_right(self.offsets, start) == declaration['line'] and name in names_in(self.code[start:end]):
                return True
            for key, block in self.methods.items():
                if key[0] != actor or not block['begin'] < start < block['end']:
                    continue
                record = parser.parse_method(block, self.clean, self.code, actor, {name})
                if not record['state_writes']:
                    return False
                return any(write['name'] == name and (
                    start <= write.start() and write.end() <= end or self.declaration_comment(
                        span, {'line': bisect_right(self.offsets, write.start())})
                ) for write in parser.ASSIGN.finditer(self.code, block['begin'] + 1, block['end']))
            return False

        spans = [self.quote(e) for e in item['evidence']]
        if not any(associated(span) and (item['basis'] == 'inferred' or self.comment(span)) for span in spans):
            raise ValueError(f'Unassociated {item["basis"]} evidence for {item["name"]}')
        if 'unit' in item:
            clue = item['unit']
            span = self.quote(clue['evidence'])
            if not associated(span) or (clue['basis'] == 'comment' and not self.comment(span)):
                raise ValueError(f'Unassociated unit evidence for {item["name"]}')
            if clue['basis'] == 'comment':
                start, end = span
                comment = ''.join(raw if raw != unmasked else ' ' for raw, unmasked in
                                  zip(self.text[start:end], self.clean[start:end]))
                if not re.search(r'(?<!\w)' + re.escape(clue['unit']) + r'(?!\w)', comment, re.I):
                    raise ValueError(f'Reported unit is absent from the comment for {item["name"]}')

    def method_evidence(self, item):
        block = self.method(item['class'], item)
        spans = [self.quote(e) for e in item['evidence']]
        header = {'line': bisect_right(self.offsets, block['header_start'])}
        if not any(self.declaration_comment((a, b), header) or (
                block['header_start'] <= a < b <= block['end'] + 1
                and (item['basis'] == 'inferred' or self.comment((a, b)))) for a, b in spans):
            raise ValueError('Method annotation has no associated evidence for its stated basis')


def unique(records, fields):
    seen = set()
    for record in records:
        key = tuple(record[field] for field in fields)
        if key in seen:
            raise ValueError(f'Duplicate annotation: {key}')
        seen.add(key)
        yield record


def merge(source, skeleton, patch):
    Draft202012Validator(json.loads(PATCH_SCHEMA.read_bytes())).validate(patch)
    if patch['source_sha256'] != sha256(source).hexdigest():
        raise ValueError('Enrichment source hash does not match the Rebeca file')
    if patch['skeleton_sha256'] != skeleton_hash(skeleton):
        raise ValueError('Enrichment skeleton hash does not match the inventory')
    evidence = SourceEvidence(check_skeleton(source, skeleton), skeleton)
    accepted = deepcopy(patch)
    diagnostics = {'rejected_annotations': [], 'assignment_dependencies': []}

    def check(pointer, item, validate):
        try:
            return True, validate()
        except UnknownStructure:
            raise
        except ValueError as exc:
            diagnostics['rejected_annotations'].append({'pointer': pointer, 'annotation': deepcopy(item),
                                                        'reason': str(exc)})
            return False, None

    def filter_records(records, group, path, validate, *, keys=None):
        if group not in records:
            return
        items = unique(records[group], keys) if keys else records[group]
        records[group] = [item for index, item in enumerate(items) if validate(f'{path}/{group}/{index}', item)]

    def state(pointer, item):
        actor, name = item['class'], item['name']
        declaration = evidence.state(actor, name)
        for update in item.get('updates', []):
            evidence.method(actor, update)
        valid, _ = check(pointer, item, lambda: evidence.variable_evidence(item, declaration, actor))
        if valid and 'updates' in item:
            updates = []
            for i, update in enumerate(item['updates']):
                path = f'{pointer}/updates/{i}'
                keep, dependencies = check(path, update, lambda: evidence.update(actor, name, update))
                if keep:
                    updates.append(update)
                    if dependencies:
                        diagnostics['assignment_dependencies'].append({'pointer': path, 'dependencies': dependencies})
            item['updates'] = updates
        return valid

    def environment(pointer, item):
        if item['name'] not in evidence.env:
            raise UnknownStructure(f'Unknown environment constant: {item["name"]}')
        return check(pointer, item, lambda: evidence.variable_evidence(item, evidence.env[item['name']]))[0]

    def assumption(pointer, item):
        def validate():
            for quote in item['evidence']:
                evidence.quote(quote)
        return check(pointer, item, validate)[0]

    annotations = accepted['annotations']
    filter_records(annotations, 'state_variables', '/annotations', state, keys=('class', 'name'))
    filter_records(annotations, 'environment_constants', '/annotations', environment, keys=('name',))
    filter_records(annotations, 'methods', '/annotations',
                   lambda p, item: check(p, item, lambda: evidence.method_evidence(item))[0],
                   keys=('class', 'kind', 'method'))
    filter_records(annotations, 'actor_interactions', '/annotations',
                   lambda p, item: check(p, item, lambda: evidence.interaction(item))[0])
    filter_records(accepted, 'behavioral_assumptions', '', assumption)
    # The namespace attaches by checked identifiers while preserving every core value and index.
    result = deepcopy(skeleton)
    result[ANNOTATIONS] = accepted
    validate_inventory(result)
    return result, diagnostics
