"""Provider telemetry and reproducible counts of observable pipeline text."""
from functools import lru_cache
from hashlib import sha1, sha256
from importlib.metadata import version
import io
import json
import math
import os
from pathlib import Path
import tarfile
import tempfile
from urllib.request import urlopen

TOKEN_FIELDS = ('input_tokens', 'cached_input_tokens', 'output_tokens',
                'reasoning_tokens', 'total_tokens')
COUNTS = (*TOKEN_FIELDS, 'model_invocations')
DIRECTIONS = ('input', 'output')
ZERO_SOURCES = {'deterministic', 'reused', 'skipped', 'not_run', 'fallback'}
ENCODING = 'o200k_base'
VOCAB_URL = 'https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken'
VOCAB_SHA256 = '446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d'
NPM_TARBALL = 'https://registry.npmjs.org/tiktoken/-/tiktoken-1.0.22.tgz'


def actual(values=None, *, source='unavailable', coverage='unavailable'):
    values = values if values is not None else {}
    counts = {key: values.get(key) for key in COUNTS}
    for key, count in counts.items():
        if count is not None and (type(count) is not int or count < 0):
            raise ValueError(f'{key} must be a nonnegative integer or null')
    for subset, whole in [('cached_input_tokens', 'input_tokens'), ('reasoning_tokens', 'output_tokens')]:
        if counts[subset] is not None and counts[whole] is not None and counts[subset] > counts[whole]:
            raise ValueError(f'{subset} exceeds {whole}')
    if counts['input_tokens'] is not None and counts['output_tokens'] is not None:
        expected = counts['input_tokens'] + counts['output_tokens']
        if counts['total_tokens'] is not None and counts['total_tokens'] != expected:
            raise ValueError('total_tokens must equal input_tokens plus output_tokens')
        counts['total_tokens'] = expected
    model = values.get('model')
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise ValueError('model must be a nonempty identifier or null')
    duration = values.get('duration_seconds')
    if duration is not None and (type(duration) not in (int, float) or duration < 0 or not math.isfinite(duration)):
        raise ValueError('duration_seconds must be finite and nonnegative')
    ids = values.get('evidence_ids', [])
    if not isinstance(ids, list) or any(not isinstance(key, str) or not key.strip() for key in ids):
        raise ValueError('evidence_ids must be a list of nonempty identifiers')
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate usage evidence identifiers')
    return {**counts, 'model': model, 'duration_seconds': duration,
            'source': source, 'coverage': coverage, 'evidence_ids': ids}


def zero(source):
    return actual(dict.fromkeys(COUNTS, 0), source=source, coverage='complete')


def totals(records):
    """Complete totals and disclosed subtotals, without adding token subsets."""
    complete, subtotal = {}, {}
    for key in COUNTS:
        covered = all(row[key] is not None and row['coverage'] == 'complete' for row in records)
        complete[key] = sum(row[key] for row in records) if covered else None
        observed = [row.get('reported_actual_subtotals', row)[key] for row in records
                    if row['source'] not in ZERO_SOURCES]
        known = [value for value in observed if value is not None]
        subtotal[key] = sum(known) if known else complete[key]
    return {'actual_totals': complete, 'reported_actual_subtotals': subtotal}


def read_reported(path, scope, scope_id):
    report = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(report, dict) or (report.get('scope'), report.get('scope_id')) != (scope, scope_id):
        raise ValueError(f'Usage must be scoped to {scope} {scope_id}')
    source, coverage = report.get('source'), report.get('coverage')
    if not isinstance(source, str) or not source.strip() or coverage not in ('complete', 'partial'):
        raise ValueError('Usage requires a source and complete or partial coverage')
    return actual(report, source=source, coverage=coverage)


def codex_exec_usage(stdout, *, finished, duration_seconds=None):
    """Use the last cumulative usage snapshot of a fresh codex exec process."""
    thread_ids = set()
    snapshots = []
    turns = 0
    incomplete = not finished
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get('type')
        if kind == 'thread.started' and isinstance(event.get('thread_id'), str):
            thread_ids.add(event['thread_id'])
        elif kind == 'turn.completed':
            turns += 1
            snapshots.append(event)
        elif kind == 'turn.failed':
            incomplete = True
    if len(thread_ids) > 1:
        raise ValueError('Provide separate Codex exec streams for separate threads')
    row = snapshots[-1] if snapshots else {}
    reported = row.get('usage')
    values = dict(reported) if isinstance(reported, dict) else {}
    if values.get('input_tokens') == 0 and values.get('output_tokens') == 0:
        # Codex emits default zero counters when no usage notification arrived.
        values = {}
    if 'reasoning_tokens' not in values:
        values['reasoning_tokens'] = values.get('reasoning_output_tokens')
    has_tokens = any(values.get(key) is not None for key in TOKEN_FIELDS)
    return {
        **actual({**values, 'model': row.get('model') or values.get('model'),
                  'duration_seconds': duration_seconds,
                  'evidence_ids': ['codex-exec:' + thread for thread in sorted(thread_ids)]},
                 source='codex_exec_jsonl',
                 coverage=('unavailable' if not has_tokens else
                           'partial' if incomplete else 'complete')),
        'cli_turns_completed': turns,
    }


def cli_attempts(paths, *, finished):
    """Aggregate disjoint fresh CLI streams, including unsuccessful attempts."""
    records = []
    for path in paths:
        blob = path.read_bytes()
        row = codex_exec_usage(blob.decode('utf-8'), finished=finished)
        row['evidence_ids'].append('codex-exec-sha256:' + sha256(blob).hexdigest())
        records.append(row)
    assert_disjoint(records)
    scope = totals(records)
    models = {r['model'] for r in records}
    return {
        **actual({**scope['actual_totals'], 'model': next(iter(models)) if len(models) == 1 else None,
                  'evidence_ids': [key for row in records for key in row['evidence_ids']]},
                 source='codex_exec_jsonl',
                 coverage='complete' if all(r['coverage'] == 'complete' for r in records) else 'partial'),
        **scope,
        'cli_process_attempts': len(records),
        'cli_attempts': records,
    }


def assert_disjoint(records):
    seen = set()
    for record in records:
        ids = set(record['evidence_ids'])
        if seen.intersection(ids):
            raise ValueError('Usage evidence overlaps measurements already attributed to this pipeline run')
        seen.update(ids)


def vocab_path():
    cache = os.environ.get('TIKTOKEN_CACHE_DIR',
                           os.environ.get('DATA_GYM_CACHE_DIR', str(Path(tempfile.gettempdir()) / 'data-gym-cache')))
    if not cache:
        raise ValueError('tiktoken cache is disabled')
    return Path(cache) / sha1(VOCAB_URL.encode()).hexdigest()


def prepare_tokenizer():
    """Fill the normal tiktoken cache with the byte-identical published vocabulary."""
    path = vocab_path()
    if path.is_file() and sha256(path.read_bytes()).hexdigest() == VOCAB_SHA256:
        return path
    with urlopen(NPM_TARBALL, timeout=20) as response:
        archive = io.BytesIO(response.read())
    with tarfile.open(fileobj=archive, mode='r:gz') as package:
        member = package.extractfile('package/encoders/o200k_base.json')
        if member is None:
            raise ValueError('Tokenizer package has no readable vocabulary')
        with member:
            ranks = json.load(member)['bpe_ranks']
    rows = {}
    for block in ranks.split('!'):
        if block.strip():
            start, *tokens = block.split()
            rows.update((int(start) + index, token) for index, token in enumerate(tokens))
    data = ''.join(f'{token} {rank}\n' for rank, token in sorted(rows.items())).encode()
    if sha256(data).hexdigest() != VOCAB_SHA256:
        raise ValueError('Reconstructed tokenizer vocabulary has the wrong checksum')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(data)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


@lru_cache
def get_tokenizer():
    import tiktoken

    path = vocab_path()
    if not path.is_file() or sha256(path.read_bytes()).hexdigest() != VOCAB_SHA256:
        raise ValueError('Tokenizer vocabulary unavailable. Run python -m scripts.utilities.token_usage prepare-tokenizer')
    return tiktoken.get_encoding(ENCODING), version('tiktoken'), tiktoken.encoding_name_for_model


def text_part(direction, label, text):
    return {'direction': direction, 'label': label, 'text': text}


def context_parts(path):
    if path is None:
        return 'append', []
    doc = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(doc, dict) or doc.get('mode') not in ('append', 'replace') or not isinstance(doc.get('parts'), list):
        raise ValueError('Observed context requires mode append or replace and a parts array')
    for item in doc['parts']:
        if (not isinstance(item, dict) or set(item) != {'direction', 'label', 'text'}
                or item['direction'] not in DIRECTIONS or not isinstance(item['label'], str)
                or not item['label'].strip() or not isinstance(item['text'], str)):
            raise ValueError('Each observed part requires direction, label and exact text')
    if len({(p['direction'], p['label']) for p in doc['parts']}) != len(doc['parts']):
        raise ValueError('Duplicate observed context labels')
    return doc['mode'], doc['parts']


def estimate(parts, model=None):
    """Count each observed text segment once. This is not billed usage."""
    report = {'source': 'tokenizer_observable_text', 'status': 'unavailable',
              'input_tokens': None, 'output_tokens': None, 'total_tokens': None, 'tokenizer': ENCODING,
              'tokenizer_package_version': None, 'tokenizer_vocab_sha256': VOCAB_SHA256,
              'model_encoding': None,
              'model_compatibility': 'unknown_model', 'parts': [],
              'hidden_context_and_reasoning': 'unavailable'}
    if not parts:
        return report
    try:
        tokenizer, release, model_encoding = get_tokenizer()
    except (ImportError, OSError, ValueError) as exc:
        return {**report, 'error': str(exc)}
    if model:
        try:
            report['model_encoding'] = model_encoding(model)
        except KeyError:
            report['model_compatibility'] = 'unmapped_model'
        else:
            report['model_compatibility'] = ('matches_tokenizer' if report['model_encoding'] == ENCODING
                                             else 'approximation_different_encoding')
    for part in parts:
        text = part['text']
        record = {key: part[key] for key in ('direction', 'label')}
        record.update(tokens=len(tokenizer.encode_ordinary(text)), sha256=sha256(text.encode()).hexdigest())
        report['parts'].append(record)
    for direction in DIRECTIONS:
        known = [part['tokens'] for part in report['parts'] if part['direction'] == direction]
        report[direction + '_tokens'] = sum(known) if known else None
    if report['input_tokens'] is not None and report['output_tokens'] is not None:
        report['total_tokens'] = report['input_tokens'] + report['output_tokens']
    return {**report, 'status': 'estimated', 'tokenizer_package_version': release}


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare-tokenizer'])
    parser.parse_args(argv)
    print(prepare_tokenizer())


if __name__ == '__main__':
    main()
