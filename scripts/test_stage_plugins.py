"""Tests for stage_plugins.py.

Tests build a synthetic marketplace dir on disk, run staging logic against it,
and verify the resulting Claude Code config files.
"""
import json
from pathlib import Path

import pytest

import stage_plugins


def make_marketplace(root: Path, plugins: dict[str, str]) -> Path:
    """Build a fake marketplace at `root`.

    `plugins` is {plugin_name: version}. Each plugin gets a minimal
    .claude-plugin/plugin.json plus a stub skills/ directory.
    """
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "marketplace.json").write_text(
        json.dumps({"name": "trailofbits", "owner": {"name": "Trail of Bits"}})
    )
    for name, version in plugins.items():
        plugin_dir = root / "plugins" / name
        (plugin_dir / ".claude-plugin").mkdir(parents=True)
        (plugin_dir / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": name, "version": version})
        )
        # Stub skill content so we can verify the cache copy includes subdirs
        (plugin_dir / "skills" / "demo").mkdir(parents=True)
        (plugin_dir / "skills" / "demo" / "SKILL.md").write_text(
            f"---\ndescription: demo skill in {name}\n---\nbody"
        )
    return root


def test_module_importable():
    """Scaffolding sanity check."""
    assert stage_plugins is not None


def test_make_marketplace_fixture(tmp_path):
    """Verify the fixture helper builds the expected layout."""
    mkt = make_marketplace(tmp_path / "mkt", {"plug-a": "1.0.0", "plug-b": "2.5.1"})
    assert (mkt / ".claude-plugin" / "marketplace.json").exists()
    assert (mkt / "plugins" / "plug-a" / ".claude-plugin" / "plugin.json").exists()
    manifest = json.loads(
        (mkt / "plugins" / "plug-a" / ".claude-plugin" / "plugin.json").read_text()
    )
    assert manifest["version"] == "1.0.0"
    assert (mkt / "plugins" / "plug-b" / "skills" / "demo" / "SKILL.md").exists()


def test_copy_plugin_to_cache(tmp_path):
    """copy_plugin_to_cache reads version from plugin.json and copies the tree."""
    mkt = make_marketplace(tmp_path / "mkt", {"plug-a": "1.2.3"})
    claude_dir = tmp_path / "claude"

    install_path = stage_plugins.copy_plugin_to_cache(
        marketplace_clone=mkt,
        marketplace_name="trailofbits",
        plugin_name="plug-a",
        claude_dir=claude_dir,
    )

    expected = claude_dir / "plugins" / "cache" / "trailofbits" / "plug-a" / "1.2.3"
    assert install_path == expected
    assert (expected / ".claude-plugin" / "plugin.json").exists()
    assert (expected / "skills" / "demo" / "SKILL.md").read_text().startswith("---")


def test_copy_plugin_to_cache_overwrites_existing(tmp_path):
    """Re-running the staging step replaces an existing cache entry cleanly."""
    mkt = make_marketplace(tmp_path / "mkt", {"plug-a": "1.0.0"})
    claude_dir = tmp_path / "claude"

    # First copy
    stage_plugins.copy_plugin_to_cache(
        marketplace_clone=mkt,
        marketplace_name="trailofbits",
        plugin_name="plug-a",
        claude_dir=claude_dir,
    )

    # Stale file from a previous staging run
    stale = claude_dir / "plugins" / "cache" / "trailofbits" / "plug-a" / "1.0.0" / "stale.txt"
    stale.write_text("old")
    assert stale.exists()

    # Second copy — stale.txt should be gone
    stage_plugins.copy_plugin_to_cache(
        marketplace_clone=mkt,
        marketplace_name="trailofbits",
        plugin_name="plug-a",
        claude_dir=claude_dir,
    )
    assert not stale.exists()


def test_copy_plugin_to_cache_missing_plugin_raises(tmp_path):
    mkt = make_marketplace(tmp_path / "mkt", {"plug-a": "1.0.0"})
    with pytest.raises(FileNotFoundError):
        stage_plugins.copy_plugin_to_cache(
            marketplace_clone=mkt,
            marketplace_name="trailofbits",
            plugin_name="does-not-exist",
            claude_dir=tmp_path / "claude",
        )


def test_write_known_marketplaces(tmp_path):
    """Writes ~/.claude/plugins/known_marketplaces.json with the expected schema."""
    claude_dir = tmp_path / "claude"
    install_location = tmp_path / "claude" / "plugins" / "marketplaces" / "trailofbits"
    install_location.mkdir(parents=True)

    stage_plugins.write_known_marketplaces(
        claude_dir=claude_dir,
        marketplace_name="trailofbits",
        source_repo="trailofbits/skills",
        install_location=install_location,
        last_updated="2026-04-28T12:00:00+00:00",
    )

    out = json.loads(
        (claude_dir / "plugins" / "known_marketplaces.json").read_text()
    )
    assert out == {
        "trailofbits": {
            "source": {"source": "github", "repo": "trailofbits/skills"},
            "installLocation": str(install_location),
            "lastUpdated": "2026-04-28T12:00:00+00:00",
        }
    }


def test_write_installed_plugins(tmp_path):
    claude_dir = tmp_path / "claude"

    stage_plugins.write_installed_plugins(
        claude_dir=claude_dir,
        marketplace_name="trailofbits",
        plugin_entries=[
            {
                "name": "plug-a",
                "version": "1.2.3",
                "install_path": tmp_path / "ip" / "plug-a" / "1.2.3",
            },
            {
                "name": "plug-b",
                "version": "0.1.0",
                "install_path": tmp_path / "ip" / "plug-b" / "0.1.0",
            },
        ],
        git_commit_sha="abcdef1234567890abcdef1234567890abcdef12",
        timestamp="2026-04-28T12:00:00+00:00",
    )

    out = json.loads(
        (claude_dir / "plugins" / "installed_plugins.json").read_text()
    )
    assert out["version"] == 2
    assert "plug-a@trailofbits" in out["plugins"]
    entry = out["plugins"]["plug-a@trailofbits"][0]
    assert entry["scope"] == "user"
    assert entry["version"] == "1.2.3"
    assert entry["installPath"] == str(tmp_path / "ip" / "plug-a" / "1.2.3")
    assert entry["installedAt"] == "2026-04-28T12:00:00+00:00"
    assert entry["lastUpdated"] == "2026-04-28T12:00:00+00:00"
    assert entry["gitCommitSha"] == "abcdef1234567890abcdef1234567890abcdef12"
    assert "plug-b@trailofbits" in out["plugins"]


def test_write_settings_creates_new_file(tmp_path):
    claude_dir = tmp_path / "claude"
    stage_plugins.write_settings(
        claude_dir=claude_dir,
        marketplace_name="trailofbits",
        source_repo="trailofbits/skills",
        enabled_plugin_names=["plug-a", "plug-b"],
    )

    out = json.loads((claude_dir / "settings.json").read_text())
    assert out["extraKnownMarketplaces"] == {
        "trailofbits": {
            "source": {"source": "github", "repo": "trailofbits/skills"}
        }
    }
    assert out["enabledPlugins"] == {
        "plug-a@trailofbits": True,
        "plug-b@trailofbits": True,
    }


def test_write_settings_merges_with_existing(tmp_path):
    """Existing keys (like effortLevel) are preserved; our keys are added/replaced."""
    claude_dir = tmp_path / "claude"
    claude_dir.mkdir()
    (claude_dir / "settings.json").write_text(
        json.dumps({"effortLevel": "high", "enabledPlugins": {"old@somewhere": True}})
    )

    stage_plugins.write_settings(
        claude_dir=claude_dir,
        marketplace_name="trailofbits",
        source_repo="trailofbits/skills",
        enabled_plugin_names=["plug-a"],
    )

    out = json.loads((claude_dir / "settings.json").read_text())
    assert out["effortLevel"] == "high"
    # Existing enabledPlugins keys preserved, ours added
    assert out["enabledPlugins"]["old@somewhere"] is True
    assert out["enabledPlugins"]["plug-a@trailofbits"] is True
    assert out["extraKnownMarketplaces"]["trailofbits"]["source"]["repo"] == "trailofbits/skills"


def test_stage_marketplace_end_to_end(tmp_path):
    """Full happy-path run produces all four artifacts in the expected layout."""
    mkt = make_marketplace(
        tmp_path / "mkt",
        {"plug-a": "1.2.3", "plug-b": "0.1.0", "plug-c": "9.0.0"},
    )
    claude_dir = tmp_path / "claude"

    stage_plugins.stage_marketplace(
        marketplace_clone=mkt,
        marketplace_name="trailofbits",
        source_repo="trailofbits/skills",
        claude_dir=claude_dir,
        enabled_plugin_names=["plug-a", "plug-b"],  # plug-c not enabled
        git_commit_sha="deadbeef" * 5,
        timestamp="2026-04-28T12:00:00+00:00",
    )

    # Cache populated for enabled plugins only
    assert (claude_dir / "plugins" / "cache" / "trailofbits" / "plug-a" / "1.2.3" / "skills" / "demo" / "SKILL.md").exists()
    assert (claude_dir / "plugins" / "cache" / "trailofbits" / "plug-b" / "0.1.0" / "skills" / "demo" / "SKILL.md").exists()
    assert not (claude_dir / "plugins" / "cache" / "trailofbits" / "plug-c").exists()

    # All three state files exist
    assert (claude_dir / "settings.json").exists()
    assert (claude_dir / "plugins" / "known_marketplaces.json").exists()
    assert (claude_dir / "plugins" / "installed_plugins.json").exists()

    # Settings has both enabled plugins
    settings = json.loads((claude_dir / "settings.json").read_text())
    assert settings["enabledPlugins"] == {
        "plug-a@trailofbits": True,
        "plug-b@trailofbits": True,
    }

    # installed_plugins.json has correct install paths
    installed = json.loads((claude_dir / "plugins" / "installed_plugins.json").read_text())
    plug_a_path = installed["plugins"]["plug-a@trailofbits"][0]["installPath"]
    assert plug_a_path == str(claude_dir / "plugins" / "cache" / "trailofbits" / "plug-a" / "1.2.3")
