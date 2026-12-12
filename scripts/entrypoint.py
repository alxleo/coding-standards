#!/usr/bin/env python3
"""coding-standards entrypoint — routes commands to MegaLinter or built-in tools.

Usage:
    docker run ... ghcr.io/alxleo/coding-standards:latest              # full lint
    docker run ... ghcr.io/alxleo/coding-standards:latest lint ruff     # single linter
    docker run ... ghcr.io/alxleo/coding-standards:latest fix           # auto-fix
    docker run ... ghcr.io/alxleo/coding-standards:latest recommend     # what to enable
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import typer
import yaml

SCRIPTS = Path("/opt/coding-standards/scripts")
BAKED_CONFIG = Path("/opt/coding-standards/.mega-linter-default.yml")
GIT_CREDENTIALS = Path("/tmp/.git-credentials")
EXTENDS_URL = "https://raw.githubusercontent.com/alxleo/coding-standards/main/.mega-linter-default.yml"
REQUIRED_LOCAL_CONFIGS_KEY = "CODING_STANDARDS_REQUIRED_LOCAL_CONFIGS"
SEMGREP_ARGUMENTS = "REPOSITORY_SEMGREP_ARGUMENTS"
RETIRED_LINTERS = ("REPOSITORY_TRIVY", "REPOSITORY_TRIVY_CUSTOM", "REPOSITORY_TRIVY_SBOM")
LINTER_SELECTION_KEYS = ("DISABLE_LINTERS", "ENABLE_LINTERS", "ENABLE_DISABLE_LINTERS_PRIORITY")

app = typer.Typer(
    name="coding-standards",
    help="Centralized linting image. Detects your stack, runs the right checks.",
    add_completion=False,
    invoke_without_command=True,
)


def _workspace() -> Path:
    return Path(os.environ.get("DEFAULT_WORKSPACE", "/tmp/lint"))


def _local_rules_directory(rules_path: str, workspace: Path) -> Path:
    rules_directory = (workspace / rules_path).resolve()
    if rules_directory.is_relative_to(workspace.resolve()) and rules_directory.is_dir():
        return rules_directory
    message = f"LINTER_RULES_PATH should be a workspace directory ({rules_path})"
    raise ValueError(message)


def _select_matching_consumer_configs(
    merged: dict[str, object], overrides: dict[str, object], rules_path: str, rules_directory: Path
) -> None:
    for key, value in tuple(merged.items()):
        if not (key.endswith("_CONFIG_FILE") and isinstance(value, str)):
            continue
        config_path = Path(value)
        if config_path.is_absolute() or len(config_path.parts) != 1:
            continue
        if (rules_directory / config_path).is_file():
            rules_key = f"{key.removesuffix('_CONFIG_FILE')}_RULES_PATH"
            if rules_key not in overrides:
                # MegaLinter searches the workspace root before RULES_PATH. Use
                # the explicit workspace-relative filename so the canonical
                # directory wins even during a migration with stale root files.
                merged[key] = str(Path(rules_path) / config_path)


def _warn_for_missing_overrides(overrides: dict[str, object], workspace: Path, rules_directory: Path) -> None:
    for key, value in overrides.items():
        if not (key.endswith("_CONFIG_FILE") and isinstance(value, str)):
            continue
        config_path = Path(value)
        if config_path.is_absolute():
            continue
        if not (workspace / config_path).is_file() and not (rules_directory / config_path).is_file():
            typer.echo(f"Warning: {key} override points to missing file: {value}", err=True)


def _validate_required_local_configs(
    merged: dict[str, object], required: object, workspace: Path, rules_directory: Path
) -> None:
    if required is None:
        return
    if not isinstance(required, list) or not all(isinstance(key, str) for key in required):
        message = f"{REQUIRED_LOCAL_CONFIGS_KEY} must be a list of _CONFIG_FILE keys"
        raise ValueError(message)

    errors: list[str] = []
    for key in required:
        if not key.endswith("_CONFIG_FILE"):
            errors.append(f"{key}: expected a _CONFIG_FILE key")
            continue
        value = merged.get(key)
        if not isinstance(value, str):
            errors.append(f"{key}: no effective config is declared")
            continue
        resolved = (workspace / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
        if not resolved.is_relative_to(rules_directory) or not resolved.is_file():
            errors.append(f"{key}: {value} is not a file under {rules_directory.relative_to(workspace)}")

    if errors:
        message = "Required local linter configs did not resolve:\n- " + "\n- ".join(errors)
        raise ValueError(message)


def _apply_consumer_rules_directory(merged: dict[str, object], overrides: dict[str, object], workspace: Path) -> None:
    """Overlay a consumer LINTER_RULES_PATH without hiding baked configs.

    MegaLinter treats LINTER_RULES_PATH as a replacement.  The coding-standards
    image instead keeps its baked directory as the fallback and selects each
    matching consumer config by its explicit workspace-relative path. This also
    avoids MegaLinter v9.6's root-first search order and absolute-path
    activation bug.
    """
    required = overrides.pop(REQUIRED_LOCAL_CONFIGS_KEY, None)
    merged.pop(REQUIRED_LOCAL_CONFIGS_KEY, None)
    rules_path = overrides.pop("LINTER_RULES_PATH", None)
    if rules_path is None:
        if required is not None:
            message = f"{REQUIRED_LOCAL_CONFIGS_KEY} requires LINTER_RULES_PATH"
            raise ValueError(message)
        return
    if not isinstance(rules_path, str) or not rules_path.strip():
        message = "LINTER_RULES_PATH must be a non-empty directory path"
        raise ValueError(message)
    if rules_path.startswith("http") or Path(rules_path).is_absolute():
        if required is not None:
            message = f"{REQUIRED_LOCAL_CONFIGS_KEY} requires a workspace-relative LINTER_RULES_PATH"
            raise ValueError(message)
        merged["LINTER_RULES_PATH"] = rules_path
        return

    rules_directory = _local_rules_directory(rules_path, workspace)
    _select_matching_consumer_configs(merged, overrides, rules_path, rules_directory)
    _warn_for_missing_overrides(overrides, workspace, rules_directory)
    _validate_required_local_configs(merged, required, workspace, rules_directory)


def _export_git_setting(key: str, value: str) -> None:
    """Give every child process one git setting through the environment.

    Git reads GIT_CONFIG_COUNT and its KEY_n/VALUE_n pairs as command-scope
    configuration, which honours `safe.directory`.  Appending after any
    existing pairs keeps wrappers such as betterleaks-git composable, and no
    config file is written, so a developer's `~/.gitconfig` stays untouched.
    """
    existing = os.environ.get("GIT_CONFIG_COUNT", "").strip()  # unset or empty: start at zero
    index = int(existing) if existing else 0
    os.environ[f"GIT_CONFIG_KEY_{index}"] = key
    os.environ[f"GIT_CONFIG_VALUE_{index}"] = value
    os.environ["GIT_CONFIG_COUNT"] = str(index + 1)


def _with_shared_semgrep_arguments(shared: list[str], local: str | list[str] | None) -> list[str]:
    arguments = shlex.split(local) if isinstance(local, str) else (local or [])
    if "--no-rewrite-rule-ids" in arguments:
        # The bundled rule packs live directly under /rules.
        shared = [arg.replace("--exclude-rule=rules.", "--exclude-rule=", 1) for arg in shared]
    return [arg for arg in shared if arg not in arguments] + arguments


def _inherit_semgrep_arguments(shared: list[str], overrides: dict[str, Any]) -> None:
    if not shared:
        return

    # MegaLinter reads environment settings ahead of the resolved YAML.
    if SEMGREP_ARGUMENTS in os.environ:
        overrides.pop(SEMGREP_ARGUMENTS, None)
        os.environ[SEMGREP_ARGUMENTS] = shlex.join(
            _with_shared_semgrep_arguments(shared, os.environ[SEMGREP_ARGUMENTS])
        )
    elif SEMGREP_ARGUMENTS in overrides:
        overrides[SEMGREP_ARGUMENTS] = _with_shared_semgrep_arguments(shared, overrides[SEMGREP_ARGUMENTS])


def _linter_selection(workspace: Path) -> dict[str, Any]:
    config_name = os.environ.get("MEGALINTER_CONFIG", ".mega-linter.yml")
    config_path = workspace / config_name
    values = (yaml.safe_load(config_path.read_text()) or {}) if config_path.is_file() else {}
    if "EXTENDS" not in values and "EXTENDS" not in os.environ and not config_name.startswith("https://"):
        return {key: os.environ.get(key, values.get(key)) for key in LINTER_SELECTION_KEYS}

    # Delegate consumer-specific inheritance to the pinned MegaLinter loader.
    from megalinter import config as megalinter_config  # noqa: PLC0415

    policy = "coding-standards-scanner-policy"
    try:
        megalinter_config.init_config(policy, str(workspace))
        return {key: megalinter_config.get(policy, key) for key in LINTER_SELECTION_KEYS}
    finally:
        megalinter_config.delete(policy)


def _linter_list(configured: str | list[str] | None) -> list[str]:
    if isinstance(configured, str):
        if configured.startswith("["):
            return json.loads(configured)
        return configured.split(",") if configured else []
    return configured or []


def _apply_scanner_policy(workspace: Path) -> None:
    selection = _linter_selection(workspace)
    disabled = _linter_list(selection["DISABLE_LINTERS"])
    # Preserve existing ENABLE winners before applying the mandatory exclusions.
    if selection["ENABLE_DISABLE_LINTERS_PRIORITY"] != "DISABLE":
        enabled = set(_linter_list(selection["ENABLE_LINTERS"]))
        disabled = [linter for linter in disabled if linter not in enabled]
    rejected = [*RETIRED_LINTERS]
    if os.environ.get("GITHUB_EVENT_NAME", "").startswith("pull_request"):
        rejected.append("REPOSITORY_SEMGREP")
    os.environ["DISABLE_LINTERS"] = ",".join(dict.fromkeys([*disabled, *rejected]))
    os.environ["ENABLE_DISABLE_LINTERS_PRIORITY"] = "DISABLE"


def _setup() -> None:
    """Pre-flight: git safe.directory, config resolution, semgrep discovery."""
    workspace = _workspace()

    # Git settings travel in the environment, never in a config file: the
    # entrypoint can then run on any machine without editing its global config.
    if workspace.is_dir():
        _export_git_setting("safe.directory", str(workspace))

    # Git credential helper for GitHub API + git protocol.
    # Tools like zizmor use git-upload-pack (git protocol) to verify action
    # pins, which doesn't use GITHUB_TOKEN env var. Configure git to use
    # the token for all github.com HTTPS operations.
    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    if gh_token:
        # Store credentials via git credential store so git-upload-pack
        # (used by zizmor for action pin verification) authenticates.
        fd = os.open(GIT_CREDENTIALS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"https://x-access-token:{gh_token}@github.com\n")
        _export_git_setting("credential.helper", f"store --file={GIT_CREDENTIALS}")

    # Config resolution (zero-config by default).
    # Use the baked shared config and leave consumer-specific EXTENDS intact.
    consumer_config = workspace / ".mega-linter.yml"
    if not consumer_config.exists():
        os.environ["MEGALINTER_CONFIG"] = str(BAKED_CONFIG)
        if SEMGREP_ARGUMENTS in os.environ:
            baked = yaml.safe_load(BAKED_CONFIG.read_text())
            _inherit_semgrep_arguments(baked.get(SEMGREP_ARGUMENTS, []), {})
    elif EXTENDS_URL in consumer_config.read_text():
        overrides = yaml.safe_load(consumer_config.read_text()) or {}
        extends = overrides.pop("EXTENDS", [])
        if isinstance(extends, str):
            extends = extends.split(",")
        consumer_policies = [source for source in extends if source != EXTENDS_URL]
        if consumer_policies:
            overrides["EXTENDS"] = consumer_policies
        baked = yaml.safe_load(BAKED_CONFIG.read_text())
        _inherit_semgrep_arguments(baked.get(SEMGREP_ARGUMENTS, []), overrides)
        if overrides:
            consumer_rules_path = overrides.pop("LINTER_RULES_PATH", None)
            baked.update(overrides)
            if consumer_rules_path is not None:
                overrides["LINTER_RULES_PATH"] = consumer_rules_path
            _apply_consumer_rules_directory(baked, overrides, workspace)
        with tempfile.NamedTemporaryFile(suffix=".yml", prefix="mega-linter-merged-", delete=False, mode="w") as f:
            yaml.dump(baked, f, default_flow_style=False)
            os.environ["MEGALINTER_CONFIG"] = f.name

    # Auto-discover consumer semgrep rules
    semgrep_dir = workspace / ".semgrep"
    if semgrep_dir.is_dir():
        os.environ["REPOSITORY_SEMGREP_RULESETS"] = (
            f"/rules/security-audit.json,/rules/trailofbits.json,/rules/custom/,{semgrep_dir}/"
        )


def _run_megalinter() -> None:
    """Run MegaLinter and exit with its return code."""
    _apply_scanner_policy(_workspace())
    # The full lint run owns its process lifetime.
    # nosemgrep: coding-standards.python-helper-interpreter, coding-standards.python-subprocess-timeout
    result = subprocess.run(["python3", "-m", "megalinter.run"], check=False)
    raise SystemExit(result.returncode)


@app.callback()
def main(ctx: typer.Context) -> None:
    """Run pre-flight setup, then dispatch to subcommand or MegaLinter."""
    _setup()
    if ctx.invoked_subcommand is None:
        _run_megalinter()


@app.command()
def lint(linter: str | None = typer.Argument(None, help="Linter name (e.g. ruff, PYTHON_RUFF)")) -> None:
    """Run full lint suite, or a single linter."""
    if linter:
        os.environ["ENABLE_LINTERS"] = linter.upper()
    _run_megalinter()


@app.command()
def fix() -> None:
    """Auto-fix all fixable issues."""
    os.environ["APPLY_FIXES"] = "all"
    _run_megalinter()


@app.command()
def standards() -> None:
    """Run repo-standards checks only."""
    workspace = _workspace()
    with tempfile.NamedTemporaryFile(suffix=".json", prefix="repo-manifest-", delete=False) as f:
        manifest = Path(f.name)
    try:
        subprocess.run(
            [sys.executable, str(SCRIPTS / "generate_repo_manifest.py"), str(workspace), str(manifest)],
            check=True,
            timeout=120,
        )
        subprocess.run(
            [
                "conftest",
                "test",
                str(manifest),
                "--all-namespaces",
                "--no-color",
                "-p",
                "/opt/coding-standards/policies/repo-standards/",
            ],
            check=True,
            timeout=60,
        )
    finally:
        manifest.unlink(missing_ok=True)


@app.command()
def recommend() -> None:
    """Show recommended checks for this repo (JSON output)."""
    workspace = _workspace()
    subprocess.run(
        [sys.executable, str(SCRIPTS / "recommend.py"), str(workspace)],
        check=True,
        timeout=60,
    )


@app.command(
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
)
def catalog(ctx: typer.Context) -> None:
    """Show full catalog of checks. Use --rules for per-tool rule details."""
    subprocess.run(
        [sys.executable, str(SCRIPTS / "show_catalog.py"), *ctx.args],
        check=True,
        timeout=60,
    )


@app.command()
def warnings() -> None:
    """Show warnings from last run (grouped by linter)."""
    os.chdir(_workspace())
    subprocess.run([sys.executable, str(SCRIPTS / "show_warnings.py")], check=True, timeout=60)


@app.command(name="show-config", context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def show_config(ctx: typer.Context) -> None:
    """Show which config file each linter uses + local overrides."""
    os.chdir(_workspace())
    subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "show_config.py"),
            ".",
            "--mega-linter-yml",
            os.environ.get("MEGALINTER_CONFIG", str(BAKED_CONFIG)),
            *ctx.args,
        ],
        check=True,
        timeout=60,
    )


@app.command(name="blast-radius", context_settings={"allow_extra_args": True, "allow_interspersed_args": False})
def blast_radius(ctx: typer.Context) -> None:
    """Change impact analysis (blast radius, coupling, criticality)."""
    os.chdir(_workspace())
    cmd = [sys.executable, str(SCRIPTS / "blast_radius.py"), *ctx.args]
    subprocess.run(cmd, check=True, timeout=120)


if __name__ == "__main__":
    app()
