"""Run the COLREG pipeline, pausing only for the host's existing LLM agents."""
from __future__ import annotations

import argparse
import contextlib
import difflib
import io
import json
import os
from pathlib import Path
import sys
from time import perf_counter, time
from uuid import uuid4
import xml.etree.ElementTree as ET

from jsonschema import ValidationError, validate

from scripts.binding import semantic_binding as binding
from scripts.coordinator import usage
from scripts.extraction import colreg_contract
from scripts.extraction import rebeca_extractor, rebeca_understanding as understanding
from scripts.extraction import rebeca_enrichment_merge as enrichment
from scripts.extraction import shared_definitions
from scripts.synthesis import observation_refinement, synthesis
from scripts.utilities.experiment_store import (
    SCENARIO_SUMMARY, SCENARIO_VERIFICATION, VERIFICATION_PLAN, VERIFICATION_PLANNING,
    ENRICHED_REBECA, ENRICHED_STAGES, ENRICHMENT_DIAGNOSTICS, ENRICHMENT_PATCH, REQUIRED, ROOT, STAGES, UNDERSTANDING,
    REBINDING, REFINEMENT, REFINEMENT_REPORT, REFINED_BINDING, REFINED_INVENTORY, REFINED_MODEL,
    Experiment, atomic_json, digest, path_key, snapshot,
)
from scripts.utilities.stage_cli import managed_main
from verification import static_scenarios, verify_gate
from verification.utils import requires_verification_inputs

LLM = {
    'colreg_extraction': ('colreg_extractor', 'colreg-extractor.schema.json'),
    UNDERSTANDING: (understanding.PROMPT.stem, understanding.PATCH_SCHEMA.name),
    'binding': ('semantic_binding_agent', 'semantic-binding.schema.json'),
    REFINEMENT: ('synthesis_agent', 'model-refinement.schema.json'),
    REBINDING: ('semantic_binding_agent', 'semantic-binding.schema.json'),
    'synthesis': ('synthesis_agent', 'synthesis.schema.json'),
    VERIFICATION_PLANNING: ('verification_agent', static_scenarios.SCHEMA.name),
}
RULES = {
    'rule3b': ('Rule3b', 'Rule-3b', 'Rule3b.txt'),
    'rule6ai': ('Rule6ai', 'Rule-6ai', 'Rule6ai.txt'),
    'rule13b': ('Rule13b', 'Rule-13b', 'Rule13b.txt'),
    'rule23a': ('Rule23a', 'Rule-23a', 'Rule23a.txt'),
    'rule22a': ('Rule22a', 'Rule-22a', 'Rule22_baseline_colreg.txt'),
    'rule19ab': ('Rule19ab', 'Rule-19', 'Rule19_baseline_colreg.txt'),
    'rule19': ('Rule19ab', 'Rule-19', 'Rule19_baseline_colreg.txt'),
}
RMC_CONFIG = ROOT / 'verification/rmc/configs/rmc_timing_fixed.json'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def schema(name):
    return read(ROOT / 'schemas' / name)


def rule_inputs(rule, colreg, model):
    folder, agent_id, filename = RULES.get(rule.replace('-', '').casefold(), (rule, rule, None))
    if colreg is None:
        if filename is None:
            raise ValueError(f'No default COLREG source for {rule}. Supply --colreg.')
        colreg = ROOT / 'inputs/colreg' / filename
    model = model or ROOT / 'inputs/rebeca/original_model.rebeca'
    for path in (colreg, model):
        if not path.is_file():
            raise ValueError(f'Missing pipeline input: {path}')
    return folder, agent_id, colreg.resolve(), model.resolve()


def verification_summary(result, xml):
    status = result['verification_status']
    xml_status = None
    if xml and xml.is_file():
        try:
            xml_status = ET.parse(xml).findtext('checked-property/result')
        except (OSError, ET.ParseError):
            pass
    if xml_status:
        model_errors = {'queue overflow': 'queue_overflow', 'deadlock': 'deadlock',
                        'deadline missed': 'deadline_missed'}
        status = model_errors.get(xml_status.strip().casefold(), status)
    details = result['rmc_details']
    effective = details.get('checker_retry') or details
    result_artifact = effective.get('result_artifact', {})
    execution = effective.get('model_out', {})
    error = execution.get('error') or result_artifact.get('error')
    if not error and status in {'verification_failed', 'compilation_failed', 'execution_failed'}:
        error = details.get('rmc_outcome') or status
    return {
        'outcome': status, 'gate_status': result['verification_status'],
        'rmc_result': xml_status, 'rmc_outcome': details.get('rmc_outcome'),
        'optional_checks': result['optional_checks'], 'error': error,
        'checker_exit_code': execution.get('exit_code'),
    }


class Coordinator:
    def __init__(self, args):
        rule, self.agent_id, self.colreg, self.model = rule_inputs(args.rule_id, args.colreg, args.model)
        self.exp = Experiment(rule, args.experiments_dir)
        self.jar = (args.jar or ROOT / read(RMC_CONFIG)['jar']).resolve()
        scenario = getattr(args, 'scenario', None)
        self.scenario = scenario.resolve() if scenario else None
        if self.scenario and not self.scenario.is_file():
            raise ValueError(f'Missing scenario specification: {self.scenario}')
        self.mode = 'full_rerun' if args.full_rerun else 'reuse'
        self.understanding_mode = getattr(args, 'rebeca_understanding', 'off')
        self.input_budget = getattr(args, 'rebeca_input_budget', understanding.DEFAULT_INPUT_TOKENS)
        self.output_budget = getattr(args, 'rebeca_output_budget', understanding.DEFAULT_OUTPUT_TOKENS)
        self.stages = STAGES if self.understanding_mode == 'off' else ENRICHED_STAGES
        self.observation_refinement = not self.scenario and getattr(args, 'model_refinement', True)
        if self.observation_refinement:
            self.stages = (*self.stages[:-2], REFINEMENT, REBINDING, *self.stages[-2:])
        self.verification_scenarios = getattr(args, 'verification_scenarios', False)
        unit_assumptions = getattr(args, 'verification_unit_assumptions', None)
        self.verification_unit_assumptions = unit_assumptions.resolve() if unit_assumptions else None
        if self.verification_unit_assumptions:
            if not self.verification_scenarios:
                raise ValueError('Verification unit assumptions require --verification-scenarios')
            static_scenarios.read_unit_assumptions(self.verification_unit_assumptions)
        self.checker_timeout = getattr(args, 'model_out_timeout_seconds', None)
        self.checker_retry = getattr(args, 'model_out_retry_timeout_seconds', None)
        if self.verification_scenarios:
            self.checker_timeout = self.checker_timeout or static_scenarios.DEFAULT_CHECKER_TIMEOUT
            self.checker_retry = self.checker_retry or static_scenarios.DEFAULT_RETRY_TIMEOUT
            if self.scenario:
                raise ValueError('Static Verification planning and legacy Synthesis scenario mode are mutually exclusive')
            self.stages = (*self.stages[:-1], VERIFICATION_PLANNING, SCENARIO_VERIFICATION)
        self.work = self.exp.work_root / 'coordinator'
        self.state_path = self.work / 'state.json'
        self.report_path = self.exp.folder / 'coordinator_report.json'
        self.state = {}

    def rebeca_inventory(self):
        status = self.state.get('stages', {}).get(UNDERSTANDING, {}).get('status')
        if self.understanding_mode != 'off' and status in {'executed', 'reused'}:
            return self.exp.folder / ENRICHED_REBECA
        return self.exp.folder / 'rebeca_extraction.json'

    def synthesis_sources(self):
        folder = self.exp.folder
        rebound = self.state.get('stages', {}).get(REBINDING, {}).get('status') in {'executed', 'reused'}
        if rebound:
            return folder / REFINED_BINDING, folder / REFINED_INVENTORY, folder / REFINED_MODEL
        return folder / 'semantic_binding.json', self.rebeca_inventory(), self.model

    def stage_inputs(self, stage):
        if stage == 'colreg_extraction':
            return (self.colreg, *shared_definitions.definition_paths(self.colreg))
        folder = self.exp.folder
        colreg = folder / 'colreg_extraction.json'
        rebeca = self.rebeca_inventory()
        bound = folder / 'semantic_binding.json'
        options = (self.scenario, self.colreg) if self.scenario else ()
        observation_report = self.synthesis_observation_report()
        if observation_report is not None:
            options += (observation_report,)
        proof = (folder / 'synthesis/scenario.json',) if self.scenario else ()
        if stage in (VERIFICATION_PLANNING, SCENARIO_VERIFICATION):
            paths = (self.colreg, folder / 'synthesis/model.rebeca', folder / 'synthesis/model.property',
                     folder / 'synthesis/report.json', self.synthesis_sources()[0])
            if observation_report is not None:
                paths += (observation_report,)
            if self.verification_unit_assumptions:
                paths += (self.verification_unit_assumptions,)
            if stage == SCENARIO_VERIFICATION:
                paths += (folder / VERIFICATION_PLAN, self.jar, RMC_CONFIG)
            return paths
        return {
            'rebeca_extraction': (self.model,),
            UNDERSTANDING: (self.model, folder / 'rebeca_extraction.json'),
            'binding': (colreg, rebeca),
            REFINEMENT: (colreg, bound, rebeca, self.model),
            REBINDING: (colreg, folder / REFINED_INVENTORY, folder / REFINEMENT_REPORT, bound),
            'synthesis': (colreg, *self.synthesis_sources(), *options),
            'verification': (folder / 'synthesis/model.rebeca', folder / 'synthesis/model.property', self.jar, *proof),
        }[stage]

    def contracts(self, stage):
        if stage == SCENARIO_VERIFICATION:
            return tuple(ROOT / path for path in (
                'verification/static_scenarios.py', 'verification/verify_gate.py', 'verification/run_rmc.py',
                'verification/rmc_result_parser.py', 'scripts/extraction/rebeca_extractor.py',
                'scripts/synthesis/refinement.py', 'verification/utils.py', 'scripts/binding/units.py'))
        if stage == 'verification' and self.scenario:
            return (ROOT / 'verification/scenario_coverage.py', ROOT / 'verification/verify_gate.py')
        unit_rules = ROOT / 'scripts/binding/units.py'
        if stage == 'rebeca_extraction':
            return (ROOT / 'scripts/extraction/rebeca_extractor.py', ROOT / 'schemas/rebeca_extraction.schema.json',
                    unit_rules)
        if stage in LLM:
            agent, contract = LLM[stage]
            paths = (ROOT / 'agents' / f'{agent}.md', ROOT / 'schemas' / contract)
            if stage == VERIFICATION_PLANNING:
                paths += self.contracts(SCENARIO_VERIFICATION)
            if stage == UNDERSTANDING:
                paths += (Path(understanding.__file__), Path(enrichment.__file__), enrichment.STRUCTURAL_SCHEMA)
            if stage in ('binding', REBINDING):
                paths += (ROOT / 'scripts/binding/semantic_binding.py', unit_rules, colreg_contract.SCHEMA)
            if stage in ('colreg_extraction', 'binding', REBINDING):
                paths += (Path(colreg_contract.__file__),)
            if stage in ('colreg_extraction', 'binding', 'synthesis', REFINEMENT, REBINDING):
                paths += (Path(shared_definitions.__file__),)
            if stage == 'synthesis':
                paths += (unit_rules, Path(binding.__file__), Path(colreg_contract.__file__), colreg_contract.SCHEMA,
                          Path(observation_refinement.__file__), ROOT / 'verification/utils.py')
                paths += tuple(ROOT / 'scripts/synthesis' / name for name in
                               ('synthesis.py', 'refinement.py', 'atomic_property.py'))
                if self.scenario:
                    paths += (ROOT / 'scripts/synthesis/scenario.py', ROOT / 'schemas/scenario-refinement.schema.json')
            if stage in (REFINEMENT, REBINDING):
                paths += (Path(observation_refinement.__file__), Path(rebeca_extractor.__file__),
                          ROOT / 'schemas/rebeca_extraction.schema.json', ROOT / 'verification/utils.py')
            if stage == REFINEMENT:
                paths += (Path(binding.__file__), Path(colreg_contract.__file__), colreg_contract.SCHEMA, unit_rules,
                          ROOT / 'scripts/synthesis/refinement.py',
                          ROOT / 'scripts/synthesis/apply_model_patches.py')
            return paths
        return ()

    def synthesis_options(self):
        bound, inventory, model = self.synthesis_sources()
        args = ['--binding', str(bound), '--rebeca', str(inventory), '--model', str(model)]
        observation_report = self.synthesis_observation_report()
        if observation_report is not None:
            args += ['--observation-report', str(observation_report)]
        return args + (['--scenario', str(self.scenario), '--regulation', str(self.colreg)] if self.scenario else [])

    def synthesis_observation_report(self):
        if self.synthesis_sources()[0] == self.exp.folder / REFINED_BINDING:
            return self.exp.folder / REFINEMENT_REPORT
        return None

    def refinement_request(self):
        colreg, bound, inventory, model = self.stage_inputs(REFINEMENT)
        return observation_refinement.prepare(read(colreg), read(bound), read(inventory), model.read_bytes())

    def stages_current(self):
        records = self.exp.inspect()['stages']
        for stage, completed in self.state['stages'].items():
            if completed['status'] not in {'executed', 'reused'}:
                continue
            record = records[stage]
            if record['status'] != 'current' or record['last_success'] != completed['last_success']:
                raise ValueError(f'{stage} changed since this Coordinator invocation began')

    def validate_colreg(self, value):
        colreg_contract.validate_extraction(value, regulation=self.colreg)
        if value['rule_id'] != self.agent_id:
            raise ValueError(f'Expected extraction rule_id {self.agent_id}, got {value["rule_id"]}')
        source = self.colreg.read_text(encoding='utf-8-sig')
        extraction = value['extraction']
        if any(item['source_text'] not in source for key in ('entities', 'statements')
               for item in extraction[key]):
            raise ValueError('Extraction source quotation is absent from the selected COLREG input')

    def validate_verification(self, payload):
        validate(payload, schema('verification.schema.json'))

    def checker_settings(self):
        return {'baseline_seconds': self.checker_timeout or 30, 'retry_seconds': self.checker_retry}

    def check_reuse(self, stage):
        if self.mode != 'reuse':
            return False
        current = self.exp.inspect()['stages'].get(stage, {})
        if current.get('status') != 'current':
            return False
        success = current['last_success']
        if not REQUIRED[stage] <= success['artifacts'].keys():
            return False
        if stage == 'synthesis' and ('synthesis/scenario.json' in success['artifacts']) != bool(self.scenario):
            return False
        if stage in (VERIFICATION_PLANNING, SCENARIO_VERIFICATION):
            config = self.verification_unit_assumptions
            if success.get('provenance', {}).get('unit_assumption_config') != (path_key(config) if config else None):
                return False
        if stage == SCENARIO_VERIFICATION:
            if success.get('provenance', {}).get('checker_timeouts') != self.checker_settings():
                return False
        if stage == 'verification':
            details = read(self.exp.folder / 'verification/result.json')['rmc_details']
            if details.get('checker_timeouts', {'baseline_seconds': 30, 'retry_seconds': None}) != self.checker_settings():
                return False
        return all(sha is not None and success['inputs'].get(key) == sha
                   for key, sha in snapshot((*self.stage_inputs(stage), *self.contracts(stage))).items())

    def managed(self, stage, runner, args, *, expected=None):
        common = ['--rule', self.exp.rule, '--experiments-dir', str(self.exp.folder.parent)]
        if expected is None:
            expected = snapshot(self.stage_inputs(stage))
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = managed_main(
                stage, common + args, runner, expected_inputs=expected,
                contract_inputs=self.contracts(stage),
                validate_outputs=lambda work: self.validate_output(stage, work, scratch=True),
            )
        if code not in (None, 0):
            raise ValueError(stderr.getvalue().strip() or f'{stage} runner exited with code {code}')
        return json.loads(stdout.getvalue())

    def request(self, stage):
        agent, contract = LLM[stage]
        paths = self.stage_inputs(stage)
        tracked = snapshot((*paths, *self.contracts(stage)))
        if None in tracked.values():
            raise ValueError(f'Missing inputs for {stage}')
        response = self.work / 'agent-response.json'
        response.unlink(missing_ok=True)
        if stage == 'colreg_extraction':
            data = {'rule_id': self.agent_id, 'colreg_input': str(self.colreg), 'output_file': str(response)}
            definitions = shared_definitions.linked_definitions(self.colreg)
            if definitions:
                data['referenced_definitions'] = definitions
        elif stage == UNDERSTANDING:
            data = None  # Prepare inside the managed attempt to retain validation diagnostics.
        elif stage in ('binding', REBINDING):
            colreg, rebeca = map(read, paths[:2])
            binding.validate_inputs(colreg, rebeca)
            data = {'colreg_extraction': colreg, 'rebeca_extraction': binding.compact_inventory(rebeca)}
            if stage == REBINDING:
                data['validated_observations'] = read(paths[2])['accepted']
                data['prior_binding'] = read(paths[3])
        elif stage == REFINEMENT:
            data = self.refinement_request()
        elif stage == VERIFICATION_PLANNING:
            clause, model, prop, report, bound = paths[:5]
            refinement_report = self.synthesis_observation_report()
            data = static_scenarios.planning_input(
                clause.read_bytes().decode('utf-8'), model.read_bytes().decode('utf-8'),
                prop.read_bytes().decode('utf-8'), read(report), read(bound),
                read(refinement_report) if refinement_report else None,
                unit_assumptions=self.read_verification_unit_assumptions())
        else:
            prepared = self.managed('synthesis', synthesis._main,
                                    ['--prepare-only', *self.synthesis_options()], expected=tracked)
            data = read(prepared['request'])
        request = {
            'request_id': uuid4().hex, 'stage': stage, 'agent': agent,
            'instructions': str(self.contracts(stage)[0]), 'schema': str(ROOT / 'schemas' / contract),
            'input': data, 'response_path': str(response),
        }
        request_path = self.work / 'request.json'
        delegate_prompt = (
            f"Execute {agent} for checkpoint {request['request_id']}. Read {request_path}, "
            'then use its canonical instructions, schema, and bounded input. Follow only this specialist '
            'workflow and return its response to the Coordinator.'
        )
        if stage == UNDERSTANDING:
            delegate_prompt += f' Keep the JSON response within {self.output_budget} observable tokens.'
        handoff = {
            'status': 'awaiting_agent', 'rule': self.exp.rule, 'stage': stage,
            'agent': agent, 'request_id': request['request_id'], 'request': str(request_path),
            'response_path': str(response), 'run_id': self.state['usage']['run_id'],
            'delegation_prompt': delegate_prompt,
        }
        if stage == UNDERSTANDING:
            handoff['token_budget'] = {'input': self.input_budget, 'output': self.output_budget,
                                       'scope': 'observable_text'}
            with self.exp.attempt(stage, (*paths, *self.contracts(stage))) as attempt:
                if attempt.inputs != tracked:
                    raise ValueError('Enrichment inputs changed during request preparation')
                model, skeleton = paths
                request['input'] = understanding.prepare(model.read_bytes(), read(skeleton))
                packet = attempt.workspace / 'request.json'
                atomic_json(packet, request, compact=True)
                input_text = packet.read_text(encoding='utf-8')
                measure = understanding.enforce_budget(
                    understanding.input_parts(input_text, delegate=delegate_prompt), 'input', self.input_budget)
                handoff['estimated_input_tokens'] = measure['input_tokens']
                attempt.prepared()
                atomic_json(request_path, request, compact=True)
        else:
            atomic_json(request_path, request, compact=True)
        usage.measure_handoff(self.state, request_path, handoff)
        if self.state.get('warnings'):
            handoff['warnings'] = list(self.state['warnings'])
        self.state['pending'] = {'request_id': request['request_id'], 'stage': stage, 'inputs': tracked,
                                 'delegation_prompt': delegate_prompt, 'dispatched_epoch': time(),
                                 'request_sha256': digest(request_path)}
        atomic_json(self.state_path, self.state)
        return handoff

    def import_response(self, stage, response, expected):
        if stage == VERIFICATION_PLANNING:
            config = self.verification_unit_assumptions
            with self.exp.attempt(stage, (*self.stage_inputs(stage), *self.contracts(stage), response),
                                  provenance={'execution': 'validated_static_scenario_plan',
                                              'unit_assumption_config': path_key(config) if config else None}) as attempt:
                if any(attempt.inputs.get(key) != value for key, value in expected.items()):
                    raise ValueError('Scenario planning inputs changed after dispatch')
                self.prepare_scenarios(response)
                attempt.publish({VERIFICATION_PLAN: response}, transient_inputs=[response])
        elif stage == 'colreg_extraction':
            with self.exp.attempt(stage, [*self.stage_inputs(stage), *self.contracts(stage), response],
                                  provenance={'execution': 'coordinator_agent_response'}) as attempt:
                if any(attempt.inputs.get(key) != value for key, value in expected.items()):
                    raise ValueError('Extraction inputs changed after the LLM request')
                self.validate_colreg(read(response))
                attempt.publish({'colreg_extraction.json': response}, transient_inputs=[response])
        elif stage == UNDERSTANDING:
            model, skeleton = self.stage_inputs(stage)
            with self.exp.attempt(stage, (model, skeleton, *self.contracts(stage), response),
                                  provenance={'execution': 'validated_enrichment_patch',
                                              'token_budget': {'input': self.input_budget,
                                                               'output': self.output_budget}}) as attempt:
                if any(attempt.inputs.get(key) != value for key, value in expected.items()):
                    raise ValueError('Enrichment inputs changed after the LLM request')
                patch_path = attempt.workspace / 'patch.json'
                patch_path.write_bytes(response.read_bytes())
                enriched, diagnostics, _ = understanding.import_patch(
                    model.read_bytes(), read(skeleton), patch_path.read_bytes().decode('utf-8'), self.output_budget)
                enriched_path = attempt.workspace / 'enriched.json'
                diagnostics_path = attempt.workspace / 'diagnostics.json'
                atomic_json(enriched_path, enriched, compact=True)
                atomic_json(diagnostics_path, diagnostics)
                attempt.publish({ENRICHMENT_PATCH: patch_path, ENRICHED_REBECA: enriched_path,
                                 ENRICHMENT_DIAGNOSTICS: diagnostics_path}, transient_inputs=[response])
        elif stage == 'binding':
            self.managed(stage, binding._main, ['--rebeca', str(self.rebeca_inventory()),
                                                  '--response', str(response)], expected=expected)
        elif stage in (REFINEMENT, REBINDING):
            inputs = self.stage_inputs(stage)
            with self.exp.attempt(stage, (*inputs, *self.contracts(stage), response),
                                  provenance={'execution': 'validated_observation_refinement'}) as attempt:
                if any(attempt.inputs.get(key) != value for key, value in expected.items()):
                    raise ValueError('Refinement or rebinding inputs changed after dispatch')
                if stage == REFINEMENT:
                    files = self.materialize_refinement(response, attempt.workspace)
                else:
                    self.validate_rebinding(read(response))
                    files = {REFINED_BINDING: response}
                attempt.publish(files, transient_inputs=[response])
        else:
            self.managed(stage, synthesis._main,
                         ['--response', str(response), *self.synthesis_options()], expected=expected)

    def materialize_refinement(self, response, work):
        source = self.model.read_bytes()
        refined, report = observation_refinement.apply_response(
            self.refinement_request(), read(response), source, read(self.rebeca_inventory()))
        atomic_json(work / 'report.json', report)
        files = {REFINEMENT_REPORT: work / 'report.json', 'model_refinement/response.json': response}
        if report['accepted']:
            inventory = observation_refinement.refined_inventory(refined)
            binding.validate_inputs(read(self.exp.folder / 'colreg_extraction.json'), inventory)
            atomic_json(work / 'rebeca_extraction.json', inventory)
            (work / 'model.rebeca').write_bytes(refined)
            (work / 'model.diff').write_text(''.join(difflib.unified_diff(
                source.decode('utf-8').splitlines(keepends=True), refined.decode('utf-8').splitlines(keepends=True),
                fromfile='original.rebeca', tofile='refined.rebeca')))
            files.update({REFINED_MODEL: work / 'model.rebeca', REFINED_INVENTORY: work / 'rebeca_extraction.json',
                          'model_refinement/model.diff': work / 'model.diff'})
        return files

    def validate_rebinding(self, result):
        colreg, inventory, report = map(read, self.stage_inputs(REBINDING)[:3])
        binding.validate_result(result, colreg, inventory, schema('semantic-binding.schema.json'),
                                require_reuse_review=True)
        observation_refinement.validate_rebinding(result, report)

    def record(self, stage, status):
        record = self.exp.inspect()['stages'][stage]
        for name in REQUIRED[stage]:
            if not (self.exp.folder / name).is_file():
                raise ValueError(f'Missing stage output: {name}')
        if record['status'] != 'current':
            raise ValueError(f'{stage} output is stale')
        self.state['stages'][stage] = {'status': status, 'last_success': record['last_success']}

    def read_verification_unit_assumptions(self):
        config = self.verification_unit_assumptions
        return static_scenarios.read_unit_assumptions(config) if config else None

    def prepare_scenarios(self, plan):
        clause, model, prop, report, *_ = self.stage_inputs(VERIFICATION_PLANNING)
        return static_scenarios.prepare(read(plan), clause.read_bytes().decode('utf-8'), model.read_bytes(),
                                        prop.read_bytes(), read(report),
                                        unit_assumptions=self.read_verification_unit_assumptions())

    def execute_scenarios(self):
        folder = self.exp.folder
        config = self.verification_unit_assumptions
        with self.exp.attempt(SCENARIO_VERIFICATION,
                              (*self.stage_inputs(SCENARIO_VERIFICATION), *self.contracts(SCENARIO_VERIFICATION)),
                              provenance={'execution': 'static_scenarios_existing_verification_gate',
                                          'checker_timeouts': self.checker_settings(),
                                          'unit_assumption_config': path_key(config) if config else None}) as attempt:
            cases, coverage = self.prepare_scenarios(folder / VERIFICATION_PLAN)
            files = static_scenarios.execute(cases, coverage, folder / 'synthesis/model.property',
                                             self.jar, self.agent_id, attempt.workspace,
                                             verify_gate.run_verification_gate,
                                             checker_timeout=self.checker_timeout, retry_timeout=self.checker_retry)
            attempt.publish(files)

    def validate_output(self, stage, folder, *, scratch=False):
        """Check published cache entries and validate runner outputs before promotion."""
        if stage == VERIFICATION_PLANNING:
            return self.prepare_scenarios(folder / VERIFICATION_PLAN)
        if stage == SCENARIO_VERIFICATION:
            summary = read(folder / SCENARIO_SUMMARY)
            if summary['property_sha256'] != digest(folder / 'synthesis/model.property'):
                raise ValueError('Cached scenario results refer to a different Property')
            return
        if stage == 'colreg_extraction':
            return self.validate_colreg(read(folder / 'colreg_extraction.json'))
        if stage == 'rebeca_extraction':
            return validate(read(folder / 'rebeca_extraction.json'), schema('rebeca_extraction.schema.json'))
        if stage == UNDERSTANDING:
            model, skeleton = self.stage_inputs(stage)
            expected, diagnostics = enrichment.merge(model.read_bytes(), read(skeleton), read(folder / ENRICHMENT_PATCH))
            if (read(folder / ENRICHED_REBECA) != expected
                    or read(folder / ENRICHMENT_DIAGNOSTICS) != diagnostics):
                raise ValueError('Cached enriched inventory differs from its validated patch')
            return
        if stage == 'binding':
            # The binding runner already validates responses before writing.
            if not scratch:
                colreg, rebeca = map(read, self.stage_inputs(stage))
                binding.validate_result(read(folder / 'semantic_binding.json'), colreg, rebeca,
                                        schema('semantic-binding.schema.json'))
        elif stage == REFINEMENT:
            source = self.model.read_bytes()
            refined, report = observation_refinement.apply_response(
                self.refinement_request(), read(folder / 'model_refinement/response.json'),
                source, read(self.rebeca_inventory()))
            if report != read(folder / REFINEMENT_REPORT):
                raise ValueError('Cached refinement disagrees with validated plan')
            if report['accepted'] and (refined != (folder / REFINED_MODEL).read_bytes()
                    or observation_refinement.refined_inventory(refined) != read(folder / REFINED_INVENTORY)):
                raise ValueError('Cached observation model or inventory disagrees with validated plan')
        elif stage == REBINDING:
            self.validate_rebinding(read(folder / REFINED_BINDING))
        elif stage == 'synthesis':
            output = folder / ('result' if scratch else 'synthesis')
            response = read(output / 'response.json')
            report = read(output / 'report.json')
            if not scratch:
                colreg, bound, inventory = map(read, self.stage_inputs(stage)[:3])
                source = self.synthesis_sources()[2].read_bytes()
                options = {'scenario_spec': read(self.scenario), 'regulation': self.colreg.read_bytes()} if self.scenario else {}
                observation_report = self.synthesis_observation_report()
                if observation_report is not None:
                    options['observation_report'] = read(observation_report)
                request, model = synthesis.prepare(
                    colreg, bound, source, understanding=inventory.get(enrichment.ANNOTATIONS), **options)
                generated = synthesis.validate_response(response, request, model)
                result, patches, introduced = synthesis.materialize_model(source, request, response, generated)
                if (result != (output / 'model.rebeca').read_bytes() or patches != read(output / 'patches.json')
                        or introduced != report.get('introduced_variables', [])):
                    raise ValueError('Published synthesis output disagrees with the deterministic patch plan')
            if digest(output / 'model.rebeca') != report['model_sha256']:
                raise ValueError('Synthesis model does not match its report')
            prop = output / 'model.property'
            if prop.is_file() != report['property_generated']:
                raise ValueError('Synthesis Property availability disagrees with its report')
            if prop.is_file() and prop.read_text() != response['property_content']:
                raise ValueError('Synthesis Property disagrees with the validated response')
        elif stage == 'verification':
            self.validate_verification(read(folder / ('result' if scratch else 'verification') / 'result.json'))

    def report(self, status, error=None):
        started = perf_counter()
        folder = self.exp.folder
        stages = dict(self.state['stages'])
        verification = self.state.get('verification')
        current = self.exp.inspect()['stages']
        processed = {
            stage for stage, record in stages.items()
            if record['status'] in {'executed', 'reused'} and current[stage]['status'] == 'current'
            and current[stage]['last_success'] == record['last_success']
        }
        for stage, record in stages.copy().items():
            if record['status'] in {'executed', 'reused'} and stage not in processed:
                stages[stage] = {'status': 'stale'}
            elif stage in processed:
                stages[stage] = {'status': record['status'],
                                 'artifacts': sorted(record['last_success']['artifacts'])}
        verification_stage = SCENARIO_VERIFICATION if self.verification_scenarios else 'verification'
        if verification_stage not in processed and stages.get(verification_stage, {}).get('status') != 'failed':
            verification = None
        bound_path = folder / (REFINED_BINDING if REBINDING in processed else 'semantic_binding.json')
        bound = read(bound_path) if 'binding' in processed else {}
        synthesis_report = read(folder / 'synthesis/report.json') if 'synthesis' in processed else {}
        colreg = read(folder / 'colreg_extraction.json') if 'colreg_extraction' in processed else {}
        llm = self.state['llm']
        complete_usage = all(call.get('actual', {}).get('coverage') == 'complete' for call in llm)
        totals = {
            key: sum(call[key] for call in llm)
            if complete_usage and all(call[key] is not None for call in llm) else None
            for key in ('input_tokens', 'output_tokens')
        }
        report = {
            'rule': self.exp.rule, 'rule_id': self.agent_id, 'status': status, 'mode': self.mode,
            'stages': {**{stage: stages.get(stage, {'status': 'not_run'}) for stage in self.stages},
                       'reporting': {'status': 'executed'}},
            'model': path_key(folder / 'synthesis/model.rebeca') if synthesis_report else None,
            'property': path_key(folder / 'synthesis/model.property') if synthesis_report.get('property_generated') else None,
            'verification': verification,
            'freshness_manifest': path_key(self.exp.manifest),
            **({'rebeca_inventory': path_key(self.rebeca_inventory())}
               if self.understanding_mode != 'off' and 'rebeca_extraction' in processed else {}),
            'incomplete_checks': [
                name for name, value in (verification or {}).get('optional_checks', {}).items()
                if value in {'disabled', 'not_run', 'unknown'}
            ],
            'binding_status': bound.get('status'),
            'synthesis_status': synthesis_report.get('status'),
            'scenario': synthesis_report.get('scenario'),
            'model_refinement': read(folder / REFINEMENT_REPORT) if REFINEMENT in processed else
                                self.state.get('refinement_unavailable'),
            'binding_unresolved': bound.get('unresolved_concepts', []),
            'introduced_variables': synthesis_report.get('introduced_variables', []),
            'verification_inputs': synthesis_report.get('verification_inputs', []),
            'rejected_refinements': synthesis_report.get('rejected_refinements', []),
            'refinement_guard_status': synthesis_report.get('refinement_guard_status', {}),
            'unresolved': synthesis_report.get('unresolved', []),
            'semantic_uncertainties': synthesis_report.get('semantic_uncertainties', {}),
            'open_assumptions': synthesis_report.get('open_assumptions', colreg.get('open_assumptions', [])),
            'interpretation': synthesis_report.get('interpretation'),
            'regulatory_compliance': 'not_established',
            'llm': {'passes_reported_this_invocation': len(llm), **totals, 'passes': llm},
            **({'warnings': list(self.state['warnings'])} if self.state.get('warnings') else {}),
            'error': error,
        }
        self.state['usage']['finished_epoch'] = time()
        self.state['usage']['deterministic_seconds']['reporting'] = round(perf_counter() - started, 6)
        self.state['usage']['terminal_status'] = status
        self.state['usage']['terminal_stages'] = {key: {'status': stage['status']}
                                                   for key, stage in report['stages'].items()}
        token_path = self.publish_usage()
        report['run_id'] = self.state['usage']['run_id']
        report['token_usage'] = str(token_path)
        target = self.work / 'last-report.json'
        atomic_json(target, report)
        if status in {'completed', 'partial'}:
            atomic_json(self.report_path, report)
            target = self.report_path
        atomic_json(self.state_path, self.state)
        result = {'status': status, 'rule': self.exp.rule, 'report': str(target), 'error': error,
                  'run_id': report['run_id'], 'token_usage': str(token_path)}
        if self.state.get('warnings'):
            result['warnings'] = list(self.state['warnings'])
        return result

    def publish_usage(self):
        measured = self.state['usage']
        report = usage.summarize(self.state, measured['terminal_stages'], ROOT)
        target = self.work / 'last-token-usage.json'
        atomic_json(target, report)
        durable = self.exp.folder / 'token_usage.json'
        if 'publish_durable' not in measured:
            measured['publish_durable'] = (measured['terminal_status'] in {'completed', 'partial'}
                                            and (bool(self.state['llm']) or not durable.exists()))
        if measured['publish_durable']:
            atomic_json(durable, report)
            return durable
        return target

    def finalize_usage(self, args):
        self.state = read(self.state_path)
        measured = self.state.get('usage', {})
        if (measured.get('run_id') != args.finalize_usage or not measured.get('terminal_status')
                or self.state['selection'] != self.selection()):
            raise ValueError('No matching terminal run for this rule, inputs, and run mode')
        usage.update_coordinator(self.state, args, ROOT)
        target = self.publish_usage()
        atomic_json(self.state_path, self.state)
        return {'status': 'usage_finalized', 'rule': self.exp.rule, 'run_id': measured['run_id'],
                'token_usage': str(target)}

    def advance(self, args):
        if args.resume:
            self.state = read(self.state_path)
            pending = self.state.get('pending')
            if not pending or args.resume != pending['request_id'] or self.state['selection'] != self.selection():
                raise ValueError('No matching pending request for this rule, inputs, and run mode')
            if 'usage' not in self.state:
                self.state['usage'] = usage.start()
            usage.update_coordinator(self.state, args, ROOT)
            self.state['llm'].append(usage.measure_specialist(self.state, pending, args, self.work / 'request.json'))
        else:
            self.state = {'selection': self.selection(), 'stages': {}, 'llm': [], 'pending': None,
                          'usage': usage.start()}
            usage.update_coordinator(self.state, args, ROOT)

        for stage in self.stages:
            if stage in self.state['stages']:
                continue
            prior_verification_attempt = (self.exp.inspect()['stages'][stage].get('last_attempt')
                                          if stage == 'verification' else None)
            started = perf_counter()
            try:
                self.stages_current()
                if stage == REFINEMENT:
                    request = self.refinement_request()
                    if not request['targets']:
                        self.state['refinement_unavailable'] = request['unavailable'] or None
                        self.state['stages'][stage] = {'status': 'skipped', 'reason': 'No supported refinement targets'}
                        continue
                if stage == REBINDING and (self.state['stages'][REFINEMENT]['status'] == 'skipped'
                                           or not read(self.exp.folder / REFINEMENT_REPORT)['accepted']):
                    self.state['stages'][stage] = {'status': 'skipped', 'reason': 'No accepted model observations'}
                    continue
                if stage in ('verification', VERIFICATION_PLANNING) and not (self.exp.folder / 'synthesis/model.property').is_file():
                    self.state['stages'][stage] = {'status': 'skipped', 'reason': 'Synthesis produced no supported Property'}
                    return self.report('partial')
                if stage == 'verification' and requires_verification_inputs(
                    (self.exp.folder / 'synthesis/model.rebeca').read_bytes()
                ):
                    self.state['stages'][stage] = {'status': 'skipped', 'reason': 'External state requires Verification inputs'}
                    return self.report('partial')
                if stage in ('verification', SCENARIO_VERIFICATION) and digest(self.jar) != read(RMC_CONFIG)['sha256']:
                    raise ValueError(f'Missing or incorrect timing-corrected RMC JAR at {self.jar}. '
                                     'Build the pinned JAR with verification.rmc.timing_fix.build.')
                pending = self.state['pending']
                if pending:
                    self.state['pending'] = None
                    atomic_json(self.state_path, self.state)
                    if stage != pending['stage'] or snapshot((*self.stage_inputs(stage), *self.contracts(stage))) != pending['inputs']:
                        raise ValueError('Stage inputs changed after the LLM request')
                    if args.agent_error:
                        with self.exp.attempt(stage, (*self.stage_inputs(stage), *self.contracts(stage))):
                            raise ValueError(args.agent_error)
                    self.import_response(stage, args.response, pending['inputs'])
                    status = 'executed'
                elif self.check_reuse(stage):
                    status = 'reused'
                    self.validate_output(stage, self.exp.folder)
                elif stage in LLM:
                    return self.request(stage)
                elif stage == 'rebeca_extraction':
                    self.managed(stage, rebeca_extractor._main, ['--input', str(self.model)])
                    status = 'executed'
                elif stage == SCENARIO_VERIFICATION:
                    self.execute_scenarios()
                    status = 'executed'
                else:
                    scenario_options = (['--scenario-plan', str(self.exp.folder / 'synthesis/scenario.json')]
                                        if self.scenario else [])
                    checker_options = ['--model-out-timeout-seconds', str(self.checker_timeout or 30)]
                    if self.checker_retry is not None:
                        checker_options += ['--model-out-retry-timeout-seconds', str(self.checker_retry)]
                    self.managed(stage, verify_gate._main,
                                 ['--jar', str(self.jar), *scenario_options, *checker_options])
                    status = 'executed'

                self.record(stage, status)
                if stage in usage.DETERMINISTIC and status == 'executed':
                    self.state['usage']['deterministic_seconds'][stage] = round(perf_counter() - started, 6)
                if stage == 'verification':
                    self.state['verification'] = self.verification_result()
                elif stage == SCENARIO_VERIFICATION:
                    self.state['verification'] = read(self.exp.folder / SCENARIO_SUMMARY)
                self.stages_current()
                atomic_json(self.state_path, self.state)
            except Exception as exc:
                if stage == UNDERSTANDING and self.understanding_mode == 'optional':
                    warning = f'Optional stage {stage} fell back ({type(exc).__name__}): {exc}'
                    print(f'WARNING: {warning}', file=sys.stderr)
                    self.state['stages'][stage] = {
                        'status': 'fallback',
                        'error_type': type(exc).__name__,
                        'reason': str(exc),
                    }
                    self.state.setdefault('warnings', []).append({'stage': stage, 'message': warning})
                    self.state['pending'] = None
                    atomic_json(self.state_path, self.state)
                    continue
                self.state['stages'][stage] = {'status': 'failed'}
                if stage in usage.DETERMINISTIC:
                    self.state['usage']['deterministic_seconds'][stage] = round(perf_counter() - started, 6)
                if (stage == 'verification'
                        and self.exp.inspect()['stages'][stage].get('last_attempt') != prior_verification_attempt):
                    try:
                        self.state['verification'] = self.verification_result(failed=True)
                    except (OSError, ValueError, KeyError, ValidationError):
                        pass
                self.state['pending'] = None
                atomic_json(self.state_path, self.state)
                message = exc.message if isinstance(exc, ValidationError) else str(exc)
                return self.report('failed', {'stage': stage, 'message': message})
        if self.verification_scenarios and self.state['verification']['status'] == 'partial':
            return self.report('partial')
        return self.report('completed')

    def selection(self):
        selection = {'rule': self.exp.rule, 'rule_id': self.agent_id, 'mode': self.mode,
                     'colreg': path_key(self.colreg), 'model': path_key(self.model), 'jar': path_key(self.jar)}
        if self.understanding_mode != 'off':
            selection['rebeca_understanding'] = {'mode': self.understanding_mode, 'input_budget': self.input_budget,
                                                'output_budget': self.output_budget}
        if self.verification_scenarios:
            selection['verification_scenarios'] = True
        if self.verification_unit_assumptions:
            selection['verification_unit_assumptions'] = path_key(self.verification_unit_assumptions)
        if self.checker_timeout is not None or self.checker_retry is not None:
            selection['checker_timeouts'] = self.checker_settings()
        if self.scenario:
            selection['scenario'] = path_key(self.scenario)
        if self.observation_refinement:
            selection['model_refinement'] = 'observations'
        return selection

    def verification_result(self, *, failed=False):
        folder = self.exp.folder / 'verification'
        scratch = self.exp.work_root / 'verification' / ('failed' if failed else 'latest') / 'result'
        result = (scratch if failed else folder) / 'result.json'
        if not result.is_file():
            return None
        payload = read(result)
        self.validate_verification(payload)
        retry = payload['rmc_details'].get('checker_retry')
        xml_name = 'model_result.retry.xml' if retry else 'model_result.xml'
        xml = folder / xml_name if not failed else scratch / 'rmc' / xml_name
        if not xml.is_file() and not failed:
            path = (retry or payload['rmc_details']).get('result_artifact', {}).get('path')
            if path and Path(path).is_relative_to(scratch):
                xml = Path(path)
        summary = verification_summary(payload, xml)
        summary['result'] = path_key(result)
        summary['xml'] = path_key(xml) if xml.is_file() else None
        coverage = (scratch if failed else folder) / 'guard_coverage.json'
        if coverage.is_file():
            summary['guard_coverage'] = read(coverage)
        assessment = folder / 'assessment.md'
        if not failed and assessment.is_file():
            summary['assessment'] = path_key(assessment)
        output_dir = payload['rmc_details'].get('output_dir')
        logs = scratch / 'rmc' if failed or not output_dir else Path(output_dir)
        summary['logs'] = {name: path_key(logs / name) for name in
                           ('rmc_stdout.log', 'rmc_stderr.log', 'compile_stderr.log') if (logs / name).is_file()}
        workflow = scratch.parent / 'runner.stderr.log'
        if workflow.is_file() and (failed or logs == scratch / 'rmc'):
            summary['logs']['workflow'] = path_key(workflow)
        return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rule-id', '--rule', required=True)
    parser.add_argument('--colreg', type=Path)
    parser.add_argument('--model', type=Path)
    parser.add_argument('--jar', type=Path)
    scenarios = parser.add_mutually_exclusive_group()
    scenarios.add_argument('--scenario', type=Path, help='Opt in to a reviewed scenario refinement')
    scenarios.add_argument('--verification-scenarios', action='store_true',
                           help='Plan and verify static cases after Synthesis')
    parser.add_argument('--verification-unit-assumptions', type=Path,
                        help='Operator-supplied JSON object mapping Class.field to an assumed unit')
    parser.add_argument('--model-out-timeout-seconds', type=verify_gate.positive_seconds,
                        help='Checker timeout (default: 120 with static scenarios, otherwise 30)')
    parser.add_argument('--model-out-retry-timeout-seconds', type=verify_gate.positive_seconds,
                        help='One checker timeout retry (default: 300 with static scenarios)')
    parser.add_argument('--no-model-refinement', dest='model_refinement', action='store_false',
                        help='Skip the observation refinement and rebinding checkpoints')
    parser.add_argument('--experiments-dir', type=Path)
    parser.add_argument('--rebeca-understanding', choices=['off', 'optional', 'required'], default='off',
                        help='Opt in to one model enrichment call, with optional deterministic fallback')
    parser.add_argument('--rebeca-input-budget', type=understanding.positive_tokens,
                        default=understanding.DEFAULT_INPUT_TOKENS)
    parser.add_argument('--rebeca-output-budget', type=understanding.positive_tokens,
                        default=understanding.DEFAULT_OUTPUT_TOKENS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--reuse', action='store_true', help='Reuse current matching outputs (default)')
    mode.add_argument('--full-rerun', action='store_true', help='Execute every stage again')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--resume', metavar='REQUEST_ID')
    action.add_argument('--finalize-usage', metavar='RUN_ID', help='Attach Coordinator telemetry after the terminal report')
    response = parser.add_mutually_exclusive_group()
    response.add_argument('--response', type=Path)
    response.add_argument('--agent-error')
    parser.add_argument('--execution', choices=['native', 'same-session', 'external'], default='external')
    parser.add_argument('--input-tokens', type=int)
    parser.add_argument('--output-tokens', type=int)
    actual = parser.add_mutually_exclusive_group()
    actual.add_argument('--usage-file', type=Path, help='Exclusive provider usage for this specialist checkpoint')
    actual.add_argument('--codex-events', type=Path, action='append', metavar='FRESH_EXEC_JSONL',
                        help='One fresh isolated Codex exec stream per attempt; repeat for retries')
    parser.add_argument('--observed-context', type=Path, help='Supplement or replace the specialist observable text')
    parser.add_argument('--coordinator-usage-file', type=Path, help='Exclusive provider usage for the Coordinator run')
    parser.add_argument('--coordinator-context', type=Path, help='Supplement or replace the Coordinator observable text')
    args = parser.parse_args(argv)
    if bool(args.resume) != bool(args.response or args.agent_error):
        parser.error('--resume requires --response or --agent-error and vice versa')
    flags = any(count is not None for count in (args.input_tokens, args.output_tokens))
    if flags and (args.usage_file or args.codex_events):
        parser.error('Choose one source for specialist usage')
    if (flags or args.usage_file or args.codex_events or args.observed_context) and not args.resume:
        parser.error('Specialist telemetry requires --resume')
    if args.coordinator_usage_file and not (args.resume or args.finalize_usage):
        parser.error('Coordinator telemetry needs the run ID from a checkpoint or final report')
    if args.finalize_usage and not (args.coordinator_usage_file or args.coordinator_context):
        parser.error('--finalize-usage requires Coordinator telemetry or observable context')
    if any(count is not None and count < 0 for count in (args.input_tokens, args.output_tokens)):
        parser.error('Token counts must be nonnegative')
    try:
        coordinator = Coordinator(args)
        coordinator.work.mkdir(parents=True, exist_ok=True)
        lock = coordinator.work / '.publish.lock'
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            result = coordinator.finalize_usage(args) if args.finalize_usage else coordinator.advance(args)
        finally:
            lock.unlink(missing_ok=True)
    except Exception as exc:
        result = {'status': 'failed', 'error': {'stage': 'coordinator_preflight', 'message': str(exc)}}
    print(json.dumps(result, indent=2))
    return int(result['status'] == 'failed')


if __name__ == '__main__':
    raise SystemExit(main())
