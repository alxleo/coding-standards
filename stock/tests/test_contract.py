"""Exercise the real stock scanner and Renovate dependency contracts."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

import pytest

from stock.image_pins import image_pins

TESTS = Path(__file__).parent
ROOT = TESTS.parent.parent
FIXTURE = TESTS / "fixture"
EXPECTED = json.loads((TESTS / "expected.json").read_text())
sys.path.insert(0, str(ROOT / "stock"))
from containers import (  # noqa: E402
    configure_scan,
    consumer_policy,
    full_scan_linters,
    is_pull_request_event,
    pr_linters,
    scan_one,
    select_linter_keys,
    semgrep_scope,
    summary,
    tracked_semgrep_targets,
)

LINTERS = (
    "ACTION_ZIZMOR",
    "JSON_V8R",
    "PYTHON_RUFF",
    "REPOSITORY_BETTERLEAKS",
    "REPOSITORY_SEMGREP",
    "YAML_YAMLLINT",
)


def run(*args, cwd=None, env=None, check=True):
    return subprocess.run(args, cwd=cwd, env=env, check=check, capture_output=True, text=True, timeout=600)


def copy_fixture(stage, source):
    for path in stage.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(stage)
        target = source / relative.with_name(path.name.removesuffix(".fixture"))
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.name.endswith("-token.txt"):
            # Generate a recognizable but fictitious token only inside the test repo.
            value = "ghp_" + hashlib.sha256(target.name.encode()).hexdigest()[:36]
            target.write_text(path.read_text().replace("TOKEN_PLACEHOLDER", value))
        else:
            shutil.copyfile(path, target)


def commit(source):
    run("git", "add", "--all", cwd=source)
    run(
        "git",
        "-c",
        "user.name=Stock Contract",
        "-c",
        "user.email=stock@example.com",
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-m",
        "Stock contract fixture",
        cwd=source,
    )
    return run("git", "rev-parse", "HEAD", cwd=source).stdout.strip()


def scan(
    source,
    reports,
    cache,
    *options,
    event="stock-contract",
    semgrep_targets=True,
):
    scan_env = os.environ.copy()
    scan_env["GITHUB_EVENT_NAME"] = event
    command = [
        "uv",
        "run",
        "--script",
        str(ROOT / "stock/containers.py"),
        "--source",
        str(source),
        "--reports",
        str(reports),
        "--cache",
        str(cache),
        "--persistent",
    ]
    command += ["--consumer-config", ".mega-linter.yml"]
    command += ["--semgrep-config", "policy/semgrep.yml"]
    if semgrep_targets:
        command += ["--semgrep-targets", ":(glob)tests/**/*.py"]
    command += [option for key in LINTERS for option in ("--linter", key)]
    result = run(
        *command,
        *options,
        env=scan_env,
        check=False,
    )
    assert (reports / "containers.json").is_file(), result.stderr[-10000:]
    return result.returncode, json.loads((reports / "containers.json").read_text())


def test_retired_trivy_cannot_be_selected_by_consumer_config(tmp_path):
    config = tmp_path / ".mega-linter.yml"
    config.write_text("ENABLE_LINTERS:\n  - REPOSITORY_TRIVY\n  - REPOSITORY_TRIVY_CUSTOM\n")
    consumer = consumer_policy(tmp_path, Path(".mega-linter.yml"))
    images = image_pins()["images"]
    selected = select_linter_keys(images, None, is_pull_request=True)

    assert {"REPOSITORY_TRIVY", "REPOSITORY_TRIVY_CUSTOM"} <= consumer.blocking
    assert "REPOSITORY_TRIVY" not in images
    assert "REPOSITORY_TRIVY_CUSTOM" not in images
    assert "REPOSITORY_SEMGREP" not in selected
    for key in ("REPOSITORY_TRIVY", "REPOSITORY_TRIVY_CUSTOM"):
        with pytest.raises(ValueError, match="Unsupported stock linter selection"):
            select_linter_keys(images, (key,), is_pull_request=True)


def test_inherited_policy_honors_explicit_disable(tmp_path):
    policy = Path(".mega-linter.yml")
    (tmp_path / policy).write_text(
        "EXTENDS: https://raw.githubusercontent.com/alxleo/coding-standards/main/.mega-linter-default.yml\n"
        "DISABLE_LINTERS: [PYTHON_RUFF]\n"
    )
    inherited = consumer_policy(tmp_path, policy)
    assert "PYTHON_PYRIGHT" in inherited.blocking
    assert "PYTHON_RUFF" not in inherited.blocking


def test_stock_semgrep_smoke_is_explicit():
    image_lock = image_pins()
    images = image_lock["images"]
    selectors = json.loads((ROOT / "stock/file-selectors.json").read_text())

    assert selectors["version"] == image_lock["version"]
    assert selectors["selectors"].keys() == images.keys()
    assert "REPOSITORY_SEMGREP" not in select_linter_keys(images, None, is_pull_request=True)
    assert select_linter_keys(images, ("REPOSITORY_SEMGREP",), is_pull_request=False) == ["REPOSITORY_SEMGREP"]


@pytest.mark.parametrize(
    ("key", "filename"), [("ACTION_ACTIONLINT", "actionlint.yml"), ("ACTION_ZIZMOR", ".zizmor.yml")]
)
def test_workflow_config_change_selects_full_scan(tmp_path, key, filename):
    (tmp_path / "rules").mkdir()
    config = Path("rules") / filename
    (tmp_path / config).write_text("{}\n")
    policy = Path(".mega-linter.yml")
    (tmp_path / policy).write_text(f"ENABLE_LINTERS: [{key}]\nLINTER_RULES_PATH: rules\n")
    args = SimpleNamespace(
        source=tmp_path,
        consumer=consumer_policy(tmp_path, policy),
        consumer_config=policy,
        pyright_project=None,
        diff=[str(config)],
        changed_files=[str(config)],
    )
    args.full_linters = full_scan_linters(args)
    assert args.full_linters == {key}
    assert pr_linters(args, image_pins(), ["ACTION_ACTIONLINT", "ACTION_ZIZMOR"]) == [key]


@pytest.mark.parametrize("event", ["pull_request", "pull_request_target"])
def test_pull_request_source_ref_without_base_skips_full_semgrep(tmp_path, monkeypatch, event):
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    args = SimpleNamespace(
        is_pull_request=is_pull_request_event(),
        base="",
        semgrep_pr_scope="auto",
        consumer=None,
        semgrep_targets=[],
        semgrep_config=Path("policy/semgrep.yml"),
        source=tmp_path,
    )
    images = image_pins()["images"]

    assert args.is_pull_request
    assert "REPOSITORY_SEMGREP" not in select_linter_keys(images, None, is_pull_request=args.is_pull_request)
    assert semgrep_scope(args) == (None, "pull-request base commit is unavailable")


def local_rules_args(source, targets, changed_files):
    config = source / "policy" / "semgrep.yml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("rules:\n  - id: local-rule\n    pattern: $X\n")
    return SimpleNamespace(
        is_pull_request=True,
        base="0123456789abcdef",
        semgrep_pr_scope="auto",
        consumer=None,
        semgrep_targets=targets,
        semgrep_config=Path("policy/semgrep.yml"),
        source=source,
        diff=[],
        changed_files=changed_files,
    )


def test_pull_request_runs_local_rules_when_paths_are_file_scoped(tmp_path):
    args = local_rules_args(tmp_path, [], ["src/code.py"])

    assert semgrep_scope(args) == (["src/code.py"], None)


@pytest.mark.parametrize("changed_path", ["policy/semgrep.yml", ".semgrepignore"])
def test_pull_request_reports_rules_or_ignore_changes_as_unscoped(tmp_path, changed_path):
    args = local_rules_args(tmp_path, [], ["src/code.py"])
    args.diff = [changed_path]

    assert semgrep_scope(args) == (None, "Semgrep rules or path-ignore files changed")


def test_pull_request_skips_local_rules_when_expanded_targets_exceed_limit(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    run("git", "init", "--quiet", cwd=source)
    (source / "tests").mkdir()
    prefix = "tests/long_target_name_used_to_exercise_semgrep_command_limits_"
    for index in range(1100):
        (source / f"{prefix}{index:04d}.py").touch()
    run("git", "add", "--all", cwd=source)
    targets = tracked_semgrep_targets(source, ["tests/"])
    args = local_rules_args(source, targets, [])

    assert len(targets) == 1100
    paths, reason = semgrep_scope(args)
    assert paths is None
    assert reason == "file-scoped arguments exceed the command limit"

    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    summary([], tmp_path, [{"linter": "REPOSITORY_SEMGREP_LOCAL", "reason": reason}])
    assert (
        "REPOSITORY_SEMGREP_LOCAL | skipped: file-scoped arguments exceed the command limit" in summary_path.read_text()
    )


def sarif_findings(key, report):
    for entry in report["runs"]:
        for result in entry.get("results", []):
            for location in result.get("locations", []):
                uri = location["physicalLocation"]["artifactLocation"]["uri"]
                uri_path = urlsplit(uri)
                path = unquote(uri_path.path or uri_path.netloc).removeprefix("/tmp/lint/").removeprefix("./")
                yield key, path, result["ruleId"]


def json_findings(key, report):
    # These pinned adapters report diagnostics only in MegaLinter's detailed JSON.
    for linter in report["active_linters"]:
        output = linter["stdout"]
        if key == "JSON_V8R":
            for match in re.finditer(r"^(.+?)#(\S+) (.+)$", output, re.MULTILINE):
                yield key, match[1], f"{match[2]} {match[3]}"
        elif key == "YAML_YAMLLINT":
            for block in output.strip().split("\n\n"):
                path, _, diagnostics = block.partition("\n")
                for rule in re.findall(r"\(([^()]+)\)$", diagnostics, re.MULTILINE):
                    yield key, path.strip(), rule


def findings(directory):
    rows = set()
    for linter in directory.iterdir():
        if not linter.is_dir():
            continue
        key = linter.name.upper()
        if key == "REPOSITORY_SEMGREP_LOCAL":
            data = json.loads((linter / "findings.json").read_text())
            rows.update((key, item["path"], item["check_id"]) for item in data["results"])
        elif key == "ACTION_ZIZMOR":
            data = json.loads((linter / "console.log").read_text())
            for item in data:
                paths = {location["symbolic"]["key"]["Local"]["given_path"] for location in item["locations"]}
                rows.update((key, path.removeprefix("./"), item["ident"]) for path in paths)
        elif key in {"JSON_V8R", "YAML_YAMLLINT"}:
            data = json.loads((linter / "mega-linter-report.json").read_text())
            rows.update(json_findings(key, data))
        elif (report := linter / "megalinter-report.sarif").is_file():
            rows.update(sarif_findings(key, json.loads(report.read_text())))
    return sorted(map(list, rows))


def test_stock_scanners(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    run("git", "init", "--quiet", cwd=source)
    copy_fixture(FIXTURE / "base", source)
    commit(source)
    (source / "changed.py").write_text('marker = "allowed"\n')
    base = commit(source)
    cache = tmp_path / "cache"
    copy_fixture(FIXTURE / "pr", source)
    commit(source)
    digest = image_pins()["images"]["REPOSITORY_SEMGREP"].removeprefix("sha256:")
    rules = cache / f"semgrep-{digest}"
    rules.mkdir(parents=True)
    for name in ("security-audit", "trailofbits"):
        (rules / f"{name}.yaml").write_text("rules: []\n")
    observed = {}
    for mode, options in (("pr", ("--base", base)), ("full", ())):
        reports = tmp_path / mode
        code, metrics = scan(
            source,
            reports,
            cache,
            *options,
            event="pull_request" if mode == "pr" else "stock-contract",
            semgrep_targets=mode != "pr",
        )
        assert code == 1
        expected_linters = {*LINTERS, "REPOSITORY_SEMGREP_LOCAL"}
        if mode == "pr":
            expected_linters.remove("REPOSITORY_SEMGREP")
        assert {row["linter"] for row in metrics["linters"]} == expected_linters
        exits = {row["linter"]: row["exit"] for row in metrics["linters"]}
        if mode == "full":
            assert exits["REPOSITORY_SEMGREP"] == 0, exits
        assert all(exits[key] for key in expected_linters - {"REPOSITORY_SEMGREP"}), exits
        assert metrics["skipped_scans"] == []
        observed[mode] = findings(reports)
    assert observed == EXPECTED["findings"], json.dumps(observed, indent=2)


def test_stock_inherited_policy_and_pyright_project(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    run("git", "init", "--quiet", cwd=source)
    (source / ".gitignore").write_text(".venv/\n")
    (source / ".mega-linter.yml").write_text(
        "EXTENDS:\n"
        "  - https://raw.githubusercontent.com/alxleo/coding-standards/main/.mega-linter-default.yml\n"
        "LINTER_RULES_PATH: rules\n"
        "PYTHON_PYRIGHT_CONFIG_FILE: types.json\n"
    )
    rules = source / "rules"
    rules.mkdir()
    (rules / "types.json").write_text(
        json.dumps(
            {
                "reportAssignmentType": "none",
                "reportMissingImports": "error",
                "reportUndefinedVariable": "error",
                "venvPath": "../project",
                "venv": ".venv",
            }
        )
    )
    project = source / "project"
    project.mkdir()
    package = "fixture_dependency-1.0-py3-none-any.whl"
    info = "fixture_dependency-1.0.dist-info"
    with ZipFile(source / package, "w") as wheel:
        wheel.writestr("fixture_dependency/__init__.py", "value: int = 1\n")
        wheel.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: fixture-dependency\nVersion: 1.0\n")
        wheel.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{info}/RECORD", "")
    project_config = (
        '[project]\nname = "fixture"\nversion = "{version}"\nrequires-python = ">=3.11"\n'
        'dependencies = ["fixture-dependency"]\n\n[tool.uv]\npackage = false\n'
        '[tool.uv.sources]\nfixture-dependency = {{ path = "../' + package + '" }}\n'
    )
    (project / "pyproject.toml").write_text(project_config.format(version="0"))
    run("uv", "lock", "--offline", cwd=project)
    (project / "check.py").write_text("from fixture_dependency import value\nallowed: str = value\n")
    commit(source)
    monkeypatch.setenv("STOCK_PYRIGHT_PROJECT", "project")
    options = (
        "uv",
        "run",
        "--script",
        str(ROOT / "stock/containers.py"),
        "--source",
        str(source),
        "--cache",
        str(tmp_path / "cache"),
        "--consumer-config",
        ".mega-linter.yml",
        "--linter",
        "PYTHON_PYRIGHT",
    )
    good = run(*options, "--reports", str(tmp_path / "good"), check=False)
    assert good.returncode == 0, good.stderr[-10000:]
    assert not (project / ".venv").exists()
    (project / "check.py").write_text("value = missing\n")
    base = commit(source)
    (project / "pyproject.toml").write_text(project_config.format(version="1"))
    run("uv", "lock", "--offline", cwd=project)
    lock_change = commit(source)
    reports = tmp_path / "changed-dependencies"
    bad = run(*options, "--reports", str(reports), "--base", base, check=False)
    assert bad.returncode == 1, bad.stderr[-10000:]
    report = json.loads((reports / "python_pyright/mega-linter-report.json").read_text())
    (linter,) = report["active_linters"]
    assert linter["final_config_file"] == "/tmp/lint/rules/types.json"
    assert linter["number_errors"] == 1
    assert "reportUndefinedVariable" in linter["stdout"]

    config = rules / "types.json"
    contents = json.loads(config.read_text())
    config.write_text(json.dumps({**contents, "reportUndefinedVariable": "none"}))
    commit(source)
    reports = tmp_path / "changed-policy"
    fixed = run(*options, "--reports", str(reports), "--base", lock_change, check=False)
    assert fixed.returncode == 0, fixed.stderr[-10000:]
    assert (reports / "python_pyright/mega-linter-report.json").is_file()
    assert not (project / ".venv").exists()


@pytest.mark.skipif(os.environ.get("STOCK_RENOVATE") != "true", reason="Run Renovate on the CI host with Node")
def test_stock_renovate(tmp_path):
    route = tmp_path / ".github/workflows"
    route.mkdir(parents=True)
    shutil.copytree(ROOT / "stock", tmp_path / "stock", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(ROOT / ".github/workflows/stock-lint.yml", route / "stock-lint.yml")
    shutil.copyfile(FIXTURE / "consumer.yml.fixture", route / "consumer.yml")
    shutil.copyfile(ROOT / "renovate.json", tmp_path / "renovate.json")
    run("git", "init", "--quiet", cwd=tmp_path)
    commit(tmp_path)
    run("renovate-config-validator", "--strict", "renovate.json", cwd=tmp_path)
    environment = {**os.environ, "LOG_FORMAT": "json", "LOG_LEVEL": "debug"}
    dry_run = run("renovate", "--platform=local", "--dry-run=extract", cwd=tmp_path, env=environment)
    logs = [json.loads(line) for line in dry_run.stdout.splitlines() if line.startswith("{")]
    packages = next(row["packageFiles"] for row in logs if row["msg"] == "Extracted dependencies")
    dependencies = sorted(
        {
            (manager, dep["depName"])
            for manager, files in packages.items()
            for file in files
            for dep in file["deps"]
            if dep.get("depName") and dep.get("currentValue")
        }
    )
    assert list(map(list, dependencies)) == EXPECTED["dependencies"], json.dumps(dependencies, indent=2)


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (None, 1),
        ({"errors": [], "paths": {"scanned": []}}, 1),
        ({"errors": [{"type": "PartialParsing"}], "paths": {"scanned": ["ok.py"]}}, 1),
        ({"errors": [], "paths": {"scanned": ["ok.py"]}}, 0),
    ],
)
def test_strict_shared_scan_requires_fresh_complete_report(tmp_path, monkeypatch, report, expected):
    policy = Path(".mega-linter.yml")
    (tmp_path / policy).write_text("ENABLE_LINTERS: [REPOSITORY_SEMGREP]\nREPOSITORY_SEMGREP_ARGUMENTS: --strict\n")
    args = SimpleNamespace(
        reports=tmp_path,
        base="",
        advisory=False,
        full_linters=set(),
        cache=tmp_path,
        consumer=consumer_policy(tmp_path, policy),
        started=0,
    )
    coverage = tmp_path / "repository_semgrep/coverage.json"
    coverage.parent.mkdir()
    coverage.write_text('{"errors":[],"paths":{"scanned":["previous.py"]}}')

    def run_tool(key, args, source, options, command_line):
        if report is not None:
            coverage.write_text(json.dumps(report))
        return subprocess.CompletedProcess(command_line, 0, stdout="")

    monkeypatch.setattr("containers.run_tool", run_tool)
    monkeypatch.setattr("containers.packs", lambda *_: [])
    image = SimpleNamespace(result=lambda: ("image", {"Id": "id", "Size": 1}, 0, 0))
    result = scan_one("REPOSITORY_SEMGREP", "digest", args, tmp_path, image)
    assert result["exit"] == expected


@pytest.mark.parametrize("arguments", ["[--offline]", "--offline --no-progress"])
def test_offline_links_isolate_lychee(tmp_path, arguments):
    policy = Path(".mega-linter.yml")
    (tmp_path / policy).write_text(f"ENABLE_LINTERS: [SPELL_LYCHEE]\nSPELL_LYCHEE_ARGUMENTS: {arguments}\n")
    args = SimpleNamespace(consumer=consumer_policy(tmp_path, policy))
    env, options = {}, []
    configure_scan("SPELL_LYCHEE", args, "digest", tmp_path, tmp_path, "", env, options)
    assert env["SPELL_LYCHEE_ARGUMENTS"] == "--offline"
    assert options == ["--network", "none"]
