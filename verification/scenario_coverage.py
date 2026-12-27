"""Confirm that RMC checked scenario assertions and can reach their antecedents."""
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree as ET

from scripts.synthesis.apply_model_patches import digest
from verification.run_rmc import run_rmc_detailed

ID = r'[A-Za-z_][A-Za-z_0-9]*'


def validate_plan(plan, model, prop):
    if (digest(Path(model).read_bytes()) != plan['generated_model_sha256']
            or digest(Path(prop).read_bytes()) != plan['property_sha256']):
        raise ValueError('Scenario proof plan does not match generated model and Property')
    atoms, checks = plan['atoms'], plan['checks']
    if not 1 <= len(checks) <= 4 or not 1 <= len(atoms) <= 32:
        raise ValueError('Invalid bounded scenario proof plan')
    expr = rf'{ID}\.{ID} (?:==|!=|>=|<=|>|<) (?:true|false|-?[0-9]+)'
    if any(not re.fullmatch(ID, name) or not re.fullmatch(expr, value) for name, value in atoms.items()):
        raise ValueError('Invalid proof atomic proposition')
    actual = Path(prop).read_text().splitlines()
    if any(f'    {name} = ({value});' not in actual for name, value in atoms.items()):
        raise ValueError('Proof atoms must match the generated Property')
    start = actual.index('  Assertion {') + 1
    end = actual.index('  }', start)
    if end - start != len(checks):
        raise ValueError('Proof plan must cover every generated assertion')
    for label, check in checks.items():
        guard = check['guard']
        obligation = check['obligation']
        if (not re.fullmatch(ID, label) or not set(guard.split(' && ')) <= atoms.keys() or obligation not in atoms
                or f'    {label}: !({guard}) || {obligation};' not in actual):
            raise ValueError('Proof check must match the generated assertion')


def result_details(path):
    if path.is_file():
        try:
            root = ET.parse(path)
        except ET.ParseError:
            pass
        else:
            return {key: root.findtext(f'./checked-property/{key}') for key in ('result', 'message', 'name')}
    return {}


def was_wired(output, label):
    checker = Path(output) / 'TimedModelChecker.cpp'
    return checker.is_file() and bool(re.search(rf'\b_propAssert_{label}\s*\(\s*\)\s*;', checker.read_text()))


def prove_coverage(plan, baseline, jar, model, output, timeout):
    output = Path(output)
    work = Path(baseline['rmc_details']['output_dir'])
    xml_name = 'model_result.retry.xml' if baseline['rmc_details'].get('checker_retry') else 'model_result.xml'
    xml = result_details(work / xml_name)
    coverage = {}
    for label, check in plan['checks'].items():
        row = {'source': check['source'], 'actor': check['actor'], 'guard': check['guard'],
               'checker_assertion_wired': was_wired(work, label), 'assertion_outcome': 'unknown',
               'reachability': 'unknown', 'evidence': None}
        coverage[label] = row
        if not row['checker_assertion_wired']:
            continue
        if baseline['verification_status'] == 'violated' and xml.get('result') == 'assertion failed' and xml.get('message') == label:
            row.update(assertion_outcome='violated', reachability='reachable', evidence=xml_name,
                       method='Counterexample to the named guarded obligation')
            continue
        if baseline['verification_status'] not in {'satisfied', 'violated'}:
            continue
        if baseline['verification_status'] == 'satisfied' and xml.get('result') == 'satisfied':
            row['assertion_outcome'] = 'satisfied'
        # Query the same unmodified model. A counterexample to !guard witnesses guard reachability.
        query_label = f'guard_{label}'
        defs = ''.join(f'    {ap} = ({plan["atoms"][ap]});\n' for ap in check['guard'].split(' && '))
        query = output / f'{query_label}.property'
        query.write_text('property {\n  define {\n' + defs
                         + f"  }}\n  Assertion {{\n    {query_label}: !({check['guard']});\n  }}\n}}\n")
        scratch = output / 'coverage' / label
        details = run_rmc_detailed(jar, model, str(query), str(scratch), timeout_seconds=timeout,
                                   run_model_outcome=True)
        proof = result_details(scratch / 'model_result.xml')
        if (details['cpp_compile_ok'] and details['model_out']['executed']
                and details['model_out']['exit_code'] == 0 and was_wired(scratch, query_label)):
            if proof.get('result') == 'assertion failed' and proof.get('message') == query_label:
                row['reachability'] = 'reachable'
            elif proof.get('result') == 'satisfied':
                row['reachability'] = 'unreachable'
        if proof:
            evidence = f'{query_label}.xml'
            shutil.copyfile(scratch / 'model_result.xml', output / evidence)
            row['evidence'] = evidence
        row['method'] = 'Independent antecedent reachability query on the same model'
        row['query'] = query.name
        row['query_result'] = proof
    return coverage
