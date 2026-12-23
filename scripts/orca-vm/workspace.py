#!/usr/bin/env -S uv run --no-project --python >=3.11 --script
"""Orca lifecycle for a local Docker Desktop workspace."""

import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

CONFIG = Path.home() / ".config/orca/coding-standards.json"
KNOWN_HOSTS = Path.home() / ".ssh/known_hosts"
ROOT = "/workspace/coding-standards"
REPO = "https://github.com/alxleo/coding-standards.git"
LABEL = "coding-standards.orca.instance"


def run(*args, stdin=None, timeout=120):
    result = subprocess.run(args, input=stdin, text=True, stdout=subprocess.PIPE, check=True, timeout=timeout)
    return result.stdout.strip()


def record_host(port, key, *, remove=False):
    endpoint = f"[127.0.0.1]:{port}"
    entry = f"{endpoint} {key}"
    # Keep the lock on a stable inode while replacing the file atomically.
    with CONFIG.parent.joinpath("known-hosts.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = KNOWN_HOSTS.resolve()
        lines = path.read_text().splitlines() if path.exists() else []
        if remove:
            if entry not in lines:
                return
            lines.remove(entry)
        else:
            lines = [line for line in lines if not line.startswith(endpoint + " ")]
            lines.append(entry)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            updated = Path(directory) / "known_hosts"
            updated.write_text("".join(line + "\n" for line in lines))
            updated.chmod(0o600)
            updated.replace(path)


def build_image():
    tools = tomllib.loads(Path("stock/mise.toml").read_text())["tools"]
    args = []
    for tool in ("node", "uv", "conftest", "just"):
        args.extend(["--build-arg", f"{tool.upper()}_VERSION={tools[tool]}"])
    return run("docker", "build", "-q", *args, "scripts/orca-vm", timeout=1800)


def start(name, instance, config):
    identity = Path(config["identityFile"]).expanduser()
    public_key = Path(f"{identity}.pub").read_text().strip()
    base = config["baseUrl"]
    gateway = urlsplit(base)
    if gateway.scheme != "https" or not gateway.hostname or gateway.username:
        sys.exit("Set baseUrl to the Mac's HTTPS LiteLLM endpoint.")
    api_key = Path(config["apiKeyFile"]).expanduser().read_text().strip()
    if not re.fullmatch(r"[a-zA-Z0-9_.:/-]+", base) or not re.fullmatch(r"[a-zA-Z0-9_.-]+", api_key):
        sys.exit("Invalid gateway URL or credential format.")

    image = build_image()
    resource = run(
        "docker",
        "run",
        "-d",
        "--name",
        name,
        "--label",
        f"{LABEL}={instance}",
        "-p",
        "127.0.0.1::22",
        "--add-host",
        f"{gateway.hostname}:host-gateway",
        "-e",
        f"ORCA_SSH_PUBLIC_KEY={public_key}",
        image,
    )
    try:
        run(
            "docker",
            "exec",
            "-i",
            resource,
            "timeout",
            "30",
            "bash",
            "-ec",
            "until test -p /run/orca-sshd; do sleep 0.1; done; cat > /run/orca-sshd",
            stdin=f"SetEnv OPENAI_BASE_URL={base} OPENAI_API_KEY={api_key}\n",
        )
        key = run("docker", "exec", resource, "cat", "/etc/ssh/ssh_host_ed25519_key.pub")
        port = int(run("docker", "port", resource, "22/tcp").split(":")[-1])
        guest = ["docker", "exec", "--user", "node", resource]
        run(*guest, "git", "clone", REPO, ROOT)
        git = [*guest, "git", "-C", ROOT]
        run(*git, "config", "credential.useHttpPath", "true")
        run(*git, "config", "credential.helper", "cache --timeout=86400")
        user = config["githubUser"]
        token = run("gh", "auth", "token", "--hostname", "github.com", "--user", user)
        run(
            "docker",
            "exec",
            "-i",
            "--user",
            "node",
            resource,
            "git",
            "-C",
            ROOT,
            "credential",
            "approve",
            stdin=f"url={REPO}\nusername={user}\npassword={token}\n\n",
        )
        record_host(port, key)
    except BaseException:
        run("docker", "rm", "-f", resource)
        raise
    return {
        "schemaVersion": 1,
        "connection": {
            "type": "ssh",
            "projectRoot": ROOT,
            "target": {
                "label": name,
                "host": "127.0.0.1",
                "port": port,
                "username": "node",
                "identityFile": str(identity),
                "identitiesOnly": True,
            },
        },
        "userData": {"resourceId": resource, "hostKey": key},
    }


def main():
    action = sys.argv[1]
    payload = {} if action == "create" else json.load(sys.stdin)
    instance = os.environ["ORCA_VM_INSTANCE_ID"] if action == "create" else payload["instanceId"]
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", instance):
        sys.exit("Invalid Orca instance ID.")
    name = f"coding-standards-orca-{instance}"
    if action == "create":
        if not CONFIG.is_file():
            sys.exit(f"Configure {CONFIG} first. See README.md.")
        return start(name, instance, json.loads(CONFIG.read_text()))

    result = payload.get("recipeResult")
    resource = run(
        "docker",
        "ps",
        "-aq",
        "--no-trunc",
        "--filter",
        f"label={LABEL}={instance}",
        "--filter",
        f"name=^/{name}$",
    )
    if resource and result and result["userData"]["resourceId"] != resource:
        sys.exit("Container does not match this Orca workspace.")
    if action == "destroy":
        if resource:
            run("docker", "rm", "-f", resource)
        if result:
            port = result["connection"]["target"]["port"]
            record_host(port, result["userData"]["hostKey"], remove=True)
        return {}
    if not resource or not result:
        sys.exit("Missing Orca workspace container or recipe result.")
    paused = run("docker", "inspect", "-f", "{{.State.Paused}}", resource) == "true"
    if action == "suspend" and not paused:
        run("docker", "pause", resource)
    elif action == "resume":
        if paused:
            run("docker", "unpause", resource)
        return result
    return {}


if __name__ == "__main__":
    print(json.dumps(main()))
