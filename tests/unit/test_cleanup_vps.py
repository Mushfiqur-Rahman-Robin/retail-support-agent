"""Safety tests for the guarded 14-day VPS cleanup helper."""

import json
from pathlib import Path

import pytest

from scripts.cleanup_vps_retail_support import (
    assert_owned_path,
    remove_deploy_key_from_authorized_keys,
    remove_ghcr_auth,
)


def test_assert_owned_path_requires_exact_non_symlink_target(
    tmp_path: Path,
) -> None:
    owned = tmp_path / "retail-support-agent"
    owned.mkdir()
    assert_owned_path(owned, owned)
    with pytest.raises(RuntimeError, match="unexpected path"):
        assert_owned_path(tmp_path / "other", owned)
    link = tmp_path / "link"
    link.symlink_to(owned, target_is_directory=True)
    with pytest.raises(RuntimeError, match="symlink"):
        assert_owned_path(link, link)


def test_authorized_keys_removes_only_the_project_deploy_key_line(
    tmp_path: Path,
) -> None:
    keys = tmp_path / "authorized_keys"
    original = (
        "ssh-ed25519 AAAA personal@example\n"
        "ssh-ed25519 BBBB github-actions-retail-support-agent\n"
        "ssh-ed25519 CCCC github-actions-kake-dekhabo-deploy\n"
    )
    keys.write_text(original, encoding="utf-8")
    keys.chmod(0o600)

    assert remove_deploy_key_from_authorized_keys(keys, dry_run=True) == 1
    assert keys.read_text(encoding="utf-8") == original

    assert remove_deploy_key_from_authorized_keys(keys, dry_run=False) == 1
    remaining = keys.read_text(encoding="utf-8").splitlines()
    assert len(remaining) == 2
    assert any("personal@example" in line for line in remaining)
    assert any("github-actions-kake-dekhabo-deploy" in line for line in remaining)
    assert all("github-actions-retail-support-agent" not in line for line in remaining)
    assert keys.stat().st_mode & 0o777 == 0o600


def test_ghcr_auth_removal_preserves_other_registries(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "auths": {
                    "ghcr.io": {"auth": "placeholder"},
                    "registry.example.com": {"auth": "other-placeholder"},
                }
            }
        ),
        encoding="utf-8",
    )
    config.chmod(0o600)

    assert remove_ghcr_auth(config, dry_run=True) is True
    assert "ghcr.io" in json.loads(config.read_text(encoding="utf-8"))["auths"]

    assert remove_ghcr_auth(config, dry_run=False) is True
    updated = json.loads(config.read_text(encoding="utf-8"))
    assert "ghcr.io" not in updated["auths"]
    assert "registry.example.com" in updated["auths"]
    assert config.stat().st_mode & 0o777 == 0o600
    assert remove_ghcr_auth(config, dry_run=False) is False
