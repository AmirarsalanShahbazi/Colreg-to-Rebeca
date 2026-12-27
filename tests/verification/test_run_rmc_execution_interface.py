"""Tests for run_rmc detailed execution interface and model.out args passthrough."""

from __future__ import annotations

import tempfile
from pathlib import Path

import importlib
run_rmc_module = importlib.import_module('verification.run_rmc')


def test_run_model_out_passes_args(monkeypatch) -> None:
    captured = {"cmd": None}

    class _Proc:
        returncode = 0

    def _run_stub(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Proc()

    monkeypatch.setattr(run_rmc_module.subprocess, "run", _run_stub)

    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as td:
        exe = Path(td) / "model.out"
        exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

        result = run_rmc_module.run_model_out(
            executable=exe,
            timeout_seconds=5,
            args=["--seed", "42"],
        )

    assert result["executed"] is True
    assert result["exit_code"] == 0
    assert captured["cmd"] == [str(exe), "--seed", "42"]


def test_run_model_out_supports_rmc_flags(monkeypatch) -> None:
    captured = {"cmd": None}

    class _Proc:
        returncode = 0

    def _run_stub(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Proc()

    monkeypatch.setattr(run_rmc_module.subprocess, "run", _run_stub)

    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as td:
        base = Path(td)
        exe = base / "model.out"
        exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

        result = run_rmc_module.run_model_out(
            executable=exe,
            timeout_seconds=5,
            export_result="res.txt",
            hashmap_size=21,
            export_statespace="states.txt",
        )

    assert result["executed"] is True
    assert captured["cmd"] == [
        str(exe),
        "-o", str(exe.parent / "res.txt"),
        "-s", "21",
        "-x", str(exe.parent / "states.txt"),
    ]


def test_run_model_out_rejects_small_hashmap_size() -> None:
    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as td:
        exe = Path(td) / "model.out"
        exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

        result = run_rmc_module.run_model_out(
            executable=exe,
            timeout_seconds=5,
            hashmap_size=20,
        )

    assert result["executed"] is False
    assert "must be > 20" in str(result["error"])


def test_run_rmc_detailed_forwards_model_out_args(monkeypatch) -> None:
    calls = {"model_out_args": None}

    class _Proc:
        def __init__(self, returncode: int):
            self.returncode = returncode

    def _subprocess_stub(cmd, **kwargs):
        # java call: create one cpp artifact so parse phase passes
        if cmd and cmd[0] == "java":
            cwd = Path(kwargs["cwd"])
            (cwd / "generated.cpp").write_text("int main(){return 0;}\n", encoding="utf-8")
            return _Proc(0)
        # g++ call: create expected executable
        if cmd and cmd[0] == "g++":
            exe_path = Path(cmd[-1])
            exe_path.write_text("binary", encoding="utf-8")
            return _Proc(0)
        return _Proc(0)

    def _model_out_stub(executable, timeout_seconds=30, args=None, **kwargs):
        calls["model_out_args"] = list(args or [])
        (Path(executable).parent / kwargs["export_result"]).write_text("<result>satisfied</result>")
        return {
            "executed": True,
            "exit_code": 0,
            "outcome": "satisfied",
            "error": None,
        }

    monkeypatch.setattr(run_rmc_module.subprocess, "run", _subprocess_stub)
    monkeypatch.setattr(run_rmc_module, "run_model_out", _model_out_stub)

    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as td:
        base = Path(td)
        jar = base / "rmc.jar"
        model = base / "m.rebeca"
        prop = base / "p.property"
        out = base / "out"

        jar.write_text("jar", encoding="utf-8")
        model.write_text("reactiveclass A(1) {} main { A a():(); }\n", encoding="utf-8")
        prop.write_text("property { Assertion { R: true; } }\n", encoding="utf-8")

        details = run_rmc_module.run_rmc_detailed(
            jar=str(jar),
            model=str(model),
            property_file=str(prop),
            output_dir=str(out),
            run_model_outcome=True,
            model_out_args=["--steps", "10"],
        )

    assert details["rmc_exit_code"] == 0
    assert details["verification_outcome"] == "satisfied"
    assert calls["model_out_args"] == ["--steps", "10"]


def test_run_rmc_detailed_forwards_model_out_named_flags(monkeypatch) -> None:
    calls = {
        "model_out_args": None,
        "export_result": None,
        "hashmap_size": None,
        "export_statespace": None,
    }

    class _Proc:
        def __init__(self, returncode: int):
            self.returncode = returncode

    def _subprocess_stub(cmd, **kwargs):
        if cmd and cmd[0] == "java":
            cwd = Path(kwargs["cwd"])
            (cwd / "generated.cpp").write_text("int main(){return 0;}\n", encoding="utf-8")
            return _Proc(0)
        if cmd and cmd[0] == "g++":
            exe_path = Path(cmd[-1])
            exe_path.write_text("binary", encoding="utf-8")
            return _Proc(0)
        return _Proc(0)

    def _model_out_stub(executable, timeout_seconds=30, args=None, export_result=None,
                        hashmap_size=None, export_statespace=None):
        calls["model_out_args"] = list(args or [])
        calls["export_result"] = export_result
        calls["hashmap_size"] = hashmap_size
        calls["export_statespace"] = export_statespace
        (Path(executable).parent / export_result).write_text("<result>satisfied</result>")
        return {
            "executed": True,
            "exit_code": 0,
            "outcome": "satisfied",
            "error": None,
        }

    monkeypatch.setattr(run_rmc_module.subprocess, "run", _subprocess_stub)
    monkeypatch.setattr(run_rmc_module, "run_model_out", _model_out_stub)

    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as td:
        base = Path(td)
        jar = base / "rmc.jar"
        model = base / "m.rebeca"
        prop = base / "p.property"
        out = base / "out"

        jar.write_text("jar", encoding="utf-8")
        model.write_text("reactiveclass A(1) {} main { A a():(); }\n", encoding="utf-8")
        prop.write_text("property { Assertion { R: true; } }\n", encoding="utf-8")

        details = run_rmc_module.run_rmc_detailed(
            jar=str(jar),
            model=str(model),
            property_file=str(prop),
            output_dir=str(out),
            run_model_outcome=True,
            model_out_args=["--steps", "10"],
            model_out_export_result="res.txt",
            model_out_hashmap_size=21,
            model_out_export_statespace="states.txt",
        )

    assert details["rmc_exit_code"] == 0
    assert details["verification_outcome"] == "satisfied"
    assert calls["model_out_args"] == ["--steps", "10"]
    assert calls["export_result"] == "res.txt"
    assert calls["hashmap_size"] == 21
    assert calls["export_statespace"] == "states.txt"


def test_run_rmc_detailed_uses_result_artifact_when_model_out_unknown(monkeypatch) -> None:
    class _Proc:
        def __init__(self, returncode: int):
            self.returncode = returncode

    def _subprocess_stub(cmd, **kwargs):
        if cmd and cmd[0] == "java":
            cwd = Path(kwargs["cwd"])
            (cwd / "generated.cpp").write_text("int main(){return 0;}\n", encoding="utf-8")
            return _Proc(0)
        if cmd and cmd[0] == "g++":
            exe_path = Path(cmd[-1])
            exe_path.write_text("binary", encoding="utf-8")
            return _Proc(0)
        return _Proc(0)

    def _model_out_stub(executable, timeout_seconds=30, args=None, **kwargs):
        return {
            "executed": False,
            "exit_code": None,
            "outcome": "unknown",
            "error": "simulated unknown outcome",
        }

    def _parse_stub(result_path):
        return {
            "path": result_path,
            "exists": True,
            "parsed": True,
            "format": "xml",
            "outcome": "cex",
            "error": None,
        }

    monkeypatch.setattr(run_rmc_module.subprocess, "run", _subprocess_stub)
    monkeypatch.setattr(run_rmc_module, "run_model_out", _model_out_stub)
    monkeypatch.setattr(run_rmc_module, "parse_rmc_result_file", _parse_stub)

    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as td:
        base = Path(td)
        jar = base / "rmc.jar"
        model = base / "m.rebeca"
        prop = base / "p.property"
        out = base / "out"

        jar.write_text("jar", encoding="utf-8")
        model.write_text("reactiveclass A(1) {} main { A a():(); }\n", encoding="utf-8")
        prop.write_text("property { Assertion { R: true; } }\n", encoding="utf-8")

        details = run_rmc_module.run_rmc_detailed(
            jar=str(jar),
            model=str(model),
            property_file=str(prop),
            output_dir=str(out),
            run_model_outcome=True,
            model_out_export_result="result.xml",
        )

    assert details["rmc_exit_code"] == 0
    assert details["verification_outcome"] == "cex"
    assert details["result_artifact"]["parsed"] is True
    assert details["result_artifact"]["outcome"] == "cex"


def test_run_rmc_detailed_prefers_result_artifact_over_model_out_exit_outcome(monkeypatch) -> None:
    class _Proc:
        def __init__(self, returncode: int):
            self.returncode = returncode

    def _subprocess_stub(cmd, **kwargs):
        if cmd and cmd[0] == "java":
            cwd = Path(kwargs["cwd"])
            (cwd / "generated.cpp").write_text("int main(){return 0;}\n", encoding="utf-8")
            return _Proc(0)
        if cmd and cmd[0] == "g++":
            exe_path = Path(cmd[-1])
            exe_path.write_text("binary", encoding="utf-8")
            return _Proc(0)
        return _Proc(0)

    def _model_out_stub(executable, timeout_seconds=30, args=None, **kwargs):
        return {
            "executed": True,
            "exit_code": 0,
            "outcome": "satisfied",
            "error": None,
        }

    def _parse_stub(result_path):
        return {
            "path": result_path,
            "exists": True,
            "parsed": True,
            "format": "xml",
            "outcome": "cex",
            "error": None,
        }

    monkeypatch.setattr(run_rmc_module.subprocess, "run", _subprocess_stub)
    monkeypatch.setattr(run_rmc_module, "run_model_out", _model_out_stub)
    monkeypatch.setattr(run_rmc_module, "parse_rmc_result_file", _parse_stub)

    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as td:
        base = Path(td)
        jar = base / "rmc.jar"
        model = base / "m.rebeca"
        prop = base / "p.property"
        out = base / "out"

        jar.write_text("jar", encoding="utf-8")
        model.write_text("reactiveclass A(1) {} main { A a():(); }\n", encoding="utf-8")
        prop.write_text("property { Assertion { R: true; } }\n", encoding="utf-8")

        details = run_rmc_module.run_rmc_detailed(
            jar=str(jar),
            model=str(model),
            property_file=str(prop),
            output_dir=str(out),
            run_model_outcome=True,
            model_out_export_result="result.xml",
        )

    assert details["rmc_exit_code"] == 0
    assert details["verification_outcome"] == "cex"


def test_compile_and_exit_zero_without_result_is_unknown(monkeypatch, tmp_path):
    class Proc:
        returncode = 0

    def run(cmd, **kwargs):
        if cmd[0] == 'java':
            (Path(kwargs['cwd']) / 'generated.cpp').write_text('int main() { return 0; }')
        elif cmd[0] == 'g++':
            Path(cmd[-1]).write_text('binary')
        return Proc()

    monkeypatch.setattr(run_rmc_module.subprocess, 'run', run)
    model = tmp_path / 'model.rebeca'; model.write_text('model')
    prop = tmp_path / 'model.property'; prop.write_text('property')
    jar = tmp_path / 'rmc.jar'; jar.write_text('jar')
    out = tmp_path / 'out'; out.mkdir()
    # An old satisfied result must not be reused in a new run.
    (out / 'model_result.xml').write_text('<result>satisfied</result>')
    result = run_rmc_module.run_rmc_detailed(str(jar), str(model), str(prop), str(out), run_model_outcome=True)
    assert result['cpp_compile_ok'] is True
    assert result['model_out']['exit_code'] == 0
    assert result['verification_outcome'] == 'unknown'


def test_java_failure_cannot_reuse_old_cpp(monkeypatch, tmp_path):
    class Proc:
        returncode = 0
    monkeypatch.setattr(run_rmc_module.subprocess, 'run', lambda *a, **kw: Proc())
    files = [tmp_path / name for name in ['rmc.jar', 'model.rebeca', 'model.property']]
    for path in files:
        path.write_text('input')
    out = tmp_path / 'out'; out.mkdir()
    (out / 'stale.cpp').write_text('int main() {return 0;}')
    result = run_rmc_module.run_rmc_detailed(*(str(p) for p in files), str(out), run_model_outcome=True)
    assert result['cpp_compile_ok'] is False
    assert result['verification_outcome'] == 'unknown'


def test_timeout_retry_reuses_compilation_and_preserves_both_xml_files(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from verification.verify_gate import run_verification_gate

    jar, model, prop = (tmp_path / name for name in ('rmc.jar', 'm.rebeca', 'p.property'))
    for path in (jar, model, prop):
        path.write_text('fixture')
    commands, checks = [], []

    def compile_stub(cmd, **kwargs):
        commands.append(cmd[0])
        if cmd[0] == 'java':
            (Path(kwargs['cwd']) / 'generated.cpp').write_text('fixture')
        else:
            binary = Path(cmd[-1])
            binary.write_text('fixture')
            binary.chmod(0o700)
        return SimpleNamespace(returncode=0)

    def checker_stub(executable, *, timeout_seconds, export_result, **kwargs):
        checks.append((executable, timeout_seconds))
        if len(checks) == 1:
            (executable.parent / export_result).write_text('<partial')
            return {'executed': False, 'exit_code': None, 'outcome': 'timeout', 'error': 'fixture timeout'}
        (executable.parent / export_result).write_text('<result>assertion failed</result>')
        return {'executed': True, 'exit_code': 0, 'outcome': 'satisfied', 'error': None}

    monkeypatch.setattr(run_rmc_module.subprocess, 'run', compile_stub)
    monkeypatch.setattr(run_rmc_module, 'run_model_out', checker_stub)
    result = run_verification_gate(str(jar), str(model), str(prop), 'fixture', str(tmp_path / 'out'),
                                   skip_vacuity=True, skip_mutation=True, model_out_timeout_seconds=120,
                                   model_out_retry_timeout_seconds=300)
    details = result['rmc_details']
    assert commands == ['java', 'g++']
    assert checks[0][0] == checks[1][0] and [row[1] for row in checks] == [120, 300]
    assert details['baseline_verification_status'] == 'execution_failed'
    assert result['verification_status'] == 'violated'
    assert all(seconds >= 0 for seconds in details['phase_seconds'].values())
    assert details['checker_retry']['checker_seconds'] >= 0
    assert (checks[0][0].parent / 'model_result.xml').read_text() == '<partial'
    assert (checks[0][0].parent / 'model_result.retry.xml').is_file()
