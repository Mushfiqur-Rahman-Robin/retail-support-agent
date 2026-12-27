#!/usr/bin/env python3
"""Guarded removal of only the Retail Support Agent production footprint.

Default mode is dry-run. Passing ``--yes --confirm-name retail-support-agent``
runs only as root on the known VPS hostname and removes only fixed names owned
by this project. It never runs global Docker prune, never edits other nginx
sites, never removes other SSH keys and never touches another project's data.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

EXPECTED_HOSTNAMES: frozenset[str] = frozenset(
    {"vmi2682957", "vmi2682957.contaboserver.net"}
)
CONFIRM_NAME = "retail-support-agent"
DEPLOY_PATH = Path("/home/mushfiq/retail-support-agent")
NGINX_PREP_PATH = Path("/home/mushfiq/retail-support-agent-nginx")
NGINX_SITE_AVAILABLE = Path("/etc/nginx/sites-available/retail-support-agent.conf")
NGINX_SITE_ENABLED = Path("/etc/nginx/sites-enabled/retail-support-agent.conf")
NGINX_RATE_LIMIT = Path("/etc/nginx/conf.d/retail-support-agent-rate-limit.conf")
CERT_NAME = "assignment.mushfiqurrahmanrobin.com"
CONTAINERS = (
    "rsa-prod-app",
    "rsa-prod-payments",
    "rsa-prod-redis",
    "rsa-prod-db",
)
NETWORK = "retail-support-agent-internal"
VOLUMES = (
    "retail-support-agent-postgres-data",
    "retail-support-agent-redis-data",
)
IMAGE_REPOSITORY = "ghcr.io/mushfiqur-rahman-robin/retail-support-agent"
SSH_DIR = Path("/home/mushfiq/.ssh")
AUTHORIZED_KEYS = SSH_DIR / "authorized_keys"
DEPLOY_KEY_COMMENT = "github-actions-retail-support-agent"
VPS_REPO_KEYS = (
    SSH_DIR / "rsa_repo_deploy_ed25519",
    SSH_DIR / "rsa_repo_deploy_ed25519.pub",
)
DOCKER_CONFIG = Path("/home/mushfiq/.docker/config.json")
SYSTEMD_UNITS = (
    Path("/etc/systemd/system/retail-support-agent-cleanup.timer"),
    Path("/etc/systemd/system/retail-support-agent-cleanup.service"),
)
GITHUB_DEPLOY_KEY_REMINDER = (
    "Run from your local machine: gh api -X DELETE "
    "repos/Mushfiqur-Rahman-Robin/retail-support-agent/keys/174622169"  # pragma: allowlist secret
)


def _log(message: str) -> None:
    """Print one safe action line without secret values."""
    sys.stdout.write(f"[cleanup] {message}\n")


def _run(command: list[str], dry_run: bool) -> None:
    """Run one exact command, or print it in dry-run mode."""
    rendered = " ".join(command)
    if dry_run:
        _log(f"would run: {rendered}")
        return
    _log(f"running: {rendered}")
    result = subprocess.run(  # noqa: S603 - fixed internal allowlisted commands
        command, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"command failed ({result.returncode}): {rendered}: "
            f"{result.stderr.strip()[:500]}"
        )


def _docker_object_exists(kind: str, name: str) -> bool:
    """Return whether one exact Docker object exists."""
    result = subprocess.run(  # noqa: S603 - fixed allowlisted docker inspect
        ["docker", kind, "inspect", name],  # noqa: S607 - server docker path
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def assert_owned_path(path: Path, expected_root: Path) -> None:
    """Refuse any path that is not the exact fixed owned target."""
    if path != expected_root:
        raise RuntimeError(f"refusing unexpected path: {path}")
    if len(path.parts) < 4 or path == Path("/"):
        raise RuntimeError(f"refusing shallow path: {path}")
    if path.is_symlink():
        raise RuntimeError(f"refusing symlink: {path}")
    if path.exists():
        resolved = path.resolve(strict=True)
        if resolved != path:
            raise RuntimeError(f"refusing non canonical path: {path}")


def remove_owned_path(path: Path, expected_root: Path, dry_run: bool) -> None:
    """Remove one exact owned directory or file after validating it."""
    assert_owned_path(path, expected_root)
    if not path.exists() and not path.is_symlink():
        _log(f"absent: {path}")
        return
    if dry_run:
        _log(f"would remove: {path}")
        return
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    _log(f"removed: {path}")


def remove_deploy_key_from_authorized_keys(path: Path, dry_run: bool) -> int:
    """Remove only the key line whose comment is our deploy key comment."""
    if not path.is_file():
        _log(f"authorized_keys absent: {path}")
        return 0
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept: list[str] = []
    removed = 0
    for line in lines:
        fields = line.split()
        if len(fields) >= 3 and fields[2] == DEPLOY_KEY_COMMENT:
            removed += 1
        else:
            kept.append(line)
    if removed == 0:
        _log("no retail-support-agent key line found in authorized_keys")
        return 0
    if dry_run:
        _log(f"would remove {removed} authorized_keys line for {DEPLOY_KEY_COMMENT}")
        return removed
    mode = path.stat().st_mode & 0o777
    temp = path.with_name(f".{path.name}.retail-support-agent.tmp")
    temp.write_text("".join(kept), encoding="utf-8")
    os.chmod(temp, mode)
    os.replace(temp, path)
    _log(f"removed {removed} authorized_keys line for {DEPLOY_KEY_COMMENT}")
    return removed


def remove_ghcr_auth(path: Path, dry_run: bool) -> bool:
    """Remove only the ghcr.io auth entry while preserving other registries."""
    if not path.is_file():
        _log(f"docker config absent: {path}")
        return False
    data = json.loads(path.read_text(encoding="utf-8"))
    auths = data.get("auths")
    if not isinstance(auths, dict) or "ghcr.io" not in auths:
        _log("no ghcr.io entry in docker config")
        return False
    if dry_run:
        _log(f"would remove ghcr.io entry from {path}")
        return True
    del auths["ghcr.io"]
    mode = path.stat().st_mode & 0o777
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(path, mode)
    _log(f"removed ghcr.io entry from {path}")
    return True


def _remove_container(name: str, dry_run: bool) -> None:
    """Stop and remove one exact project container."""
    if dry_run:
        _log(f"would remove container if present: {name}")
        return
    if not _docker_object_exists("container", name):
        _log(f"container absent: {name}")
        return
    _run(["docker", "rm", "-f", name], dry_run)


def _remove_volume(name: str, dry_run: bool) -> None:
    """Remove one exact project named volume."""
    if dry_run:
        _log(f"would remove volume if present: {name}")
        return
    if not _docker_object_exists("volume", name):
        _log(f"volume absent: {name}")
        return
    _run(["docker", "volume", "rm", name], dry_run)


def _remove_project_images(dry_run: bool) -> None:
    """Remove only images from this project's exact GHCR repository."""
    if dry_run:
        _log(f"would remove images from repository: {IMAGE_REPOSITORY}")
        return
    result = subprocess.run(
        ["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker image ls failed: {result.stderr.strip()[:300]}")
    references = sorted(
        {
            reference
            for reference in result.stdout.splitlines()
            if reference.startswith(f"{IMAGE_REPOSITORY}:")
        }
    )
    if not references:
        _log("no project images found")
        return
    _run(["docker", "image", "rm", *references], dry_run)


def _remove_nginx_and_cert(dry_run: bool) -> None:
    """Disable only our nginx site, remove our rate zone and delete our cert."""
    if NGINX_SITE_ENABLED.is_symlink():
        target = Path(os.readlink(NGINX_SITE_ENABLED))
        if target != NGINX_SITE_AVAILABLE:
            raise RuntimeError(f"refusing unexpected nginx symlink target: {target}")
    if dry_run:
        _log(f"would disable nginx site: {NGINX_SITE_ENABLED}")
        _log(f"would remove nginx file: {NGINX_SITE_AVAILABLE}")
        _log(f"would remove nginx rate limit: {NGINX_RATE_LIMIT}")
        _log(f"would delete certbot certificate only: {CERT_NAME}")
        _run(["nginx", "-t"], dry_run=True)
        _run(["systemctl", "reload", "nginx"], dry_run=True)
        _run(
            ["certbot", "delete", "--cert-name", CERT_NAME, "--non-interactive"],
            dry_run=True,
        )
        return
    if NGINX_SITE_ENABLED.is_symlink():
        NGINX_SITE_ENABLED.unlink()
        _log(f"removed nginx enabled symlink: {NGINX_SITE_ENABLED}")
    elif NGINX_SITE_ENABLED.exists():
        raise RuntimeError(f"refusing unexpected non symlink: {NGINX_SITE_ENABLED}")
    _run(["nginx", "-t"], dry_run=False)
    _run(["systemctl", "reload", "nginx"], dry_run=False)
    for path in (NGINX_SITE_AVAILABLE, NGINX_RATE_LIMIT):
        if path.is_symlink():
            raise RuntimeError(f"refusing symlink: {path}")
        if path.exists():
            path.unlink()
            _log(f"removed nginx file: {path}")
    _run(["nginx", "-t"], dry_run=False)
    cert_live = Path("/etc/letsencrypt/live") / CERT_NAME
    if cert_live.exists():
        _run(
            ["certbot", "delete", "--cert-name", CERT_NAME, "--non-interactive"],
            dry_run=False,
        )
    else:
        _log(f"certificate absent: {CERT_NAME}")


def _remove_systemd_units(dry_run: bool) -> None:
    """Disable and remove only the cleanup timer/service unit files."""
    units_present = any(unit.exists() or unit.is_symlink() for unit in SYSTEMD_UNITS)
    if dry_run:
        _log("would disable retail-support-agent-cleanup.timer if present")
        for unit in SYSTEMD_UNITS:
            _log(f"would remove systemd unit: {unit}")
        _run(["systemctl", "daemon-reload"], dry_run=True)
        return
    if units_present:
        _run(
            ["systemctl", "disable", "--now", "retail-support-agent-cleanup.timer"],
            dry_run=False,
        )
    for unit in SYSTEMD_UNITS:
        if unit.is_symlink():
            raise RuntimeError(f"refusing symlink unit: {unit}")
        if unit.exists():
            unit.unlink()
            _log(f"removed systemd unit: {unit}")
    if units_present:
        _run(["systemctl", "daemon-reload"], dry_run=False)


def cleanup(dry_run: bool) -> None:
    """Execute the fixed allowlisted server cleanup sequence."""
    _log("target project: retail-support-agent only")
    _log("other projects, containers, volumes, nginx sites and SSH keys are untouched")
    for container in CONTAINERS:
        _remove_container(container, dry_run)
    if not dry_run and _docker_object_exists("network", NETWORK):
        _run(["docker", "network", "rm", NETWORK], dry_run=False)
    else:
        _log(f"would remove network if present: {NETWORK}")
    for volume in VOLUMES:
        _remove_volume(volume, dry_run)
    _remove_project_images(dry_run)
    _remove_nginx_and_cert(dry_run)
    removed_keys = remove_deploy_key_from_authorized_keys(AUTHORIZED_KEYS, dry_run)
    _log(f"deploy access key lines to remove: {removed_keys}")
    for key_path in VPS_REPO_KEYS:
        remove_owned_path(key_path, key_path, dry_run)
    remove_ghcr_auth(DOCKER_CONFIG, dry_run)
    remove_owned_path(NGINX_PREP_PATH, NGINX_PREP_PATH, dry_run)
    _remove_systemd_units(dry_run)
    remove_owned_path(DEPLOY_PATH, DEPLOY_PATH, dry_run)
    _log(f"manual reminder: {GITHUB_DEPLOY_KEY_REMINDER}")
    _log(
        "manual reminder: delete the Namecheap A record for assignment.mushfiqurrahmanrobin.com"
    )
    _log(
        "manual reminder: delete local ~/.ssh/rsa_deploy_ed25519 and rsa_repo_deploy_ed25519 if no longer needed"
    )


def main() -> None:
    """Parse guarded flags, enforce host/root checks and run cleanup or dry-run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--yes",
        action="store_true",
        help="execute mutations; without this flag the script only prints the plan",
    )
    parser.add_argument(
        "--confirm-name",
        default="",
        help=f"must equal {CONFIRM_NAME} when --yes is used",
    )
    args = parser.parse_args()
    dry_run = not args.yes
    if not dry_run:
        if args.confirm_name != CONFIRM_NAME:
            raise SystemExit(f"--yes requires --confirm-name {CONFIRM_NAME}")
        if os.geteuid() != 0:
            raise SystemExit("--yes must run as root")
        if socket.gethostname() not in EXPECTED_HOSTNAMES:
            raise SystemExit(
                f"refusing host {socket.gethostname()!r}; expected {sorted(EXPECTED_HOSTNAMES)}"
            )
    _log("dry-run mode; no changes will be made" if dry_run else "executing cleanup")
    cleanup(dry_run=dry_run)


if __name__ == "__main__":
    main()
