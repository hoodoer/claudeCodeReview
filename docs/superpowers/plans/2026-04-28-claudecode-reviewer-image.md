# Claude Code Reviewer Image Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reproducible `linux/amd64` Docker image that ships Claude Code, Semgrep, CodeQL with pre-cached query packs, third-party Semgrep rulesets, and the Trail of Bits Claude Code plugin marketplace pre-staged so a curated set of plugins is active on first launch.

**Architecture:** Single-stage Dockerfile on `ubuntu:24.04`. System tools installed via apt + npm + pipx + GitHub releases. ToB plugin marketplace cloned in two places (`/opt/trailofbits-skills` for offline reference, `~/.claude/plugins/marketplaces/trailofbits/` for live use). A small Python staging script computes per-plugin metadata (version, git SHA, timestamps) and writes Claude Code's plugin state files directly so plugins are pre-installed and pre-enabled.

**Tech Stack:** Docker (BuildKit), Bash, Python 3 (stdlib only — no third-party deps in the image; pytest used only on the host for testing the staging script), Claude Code, Semgrep, CodeQL.

**Spec reference:** `docs/superpowers/specs/2026-04-28-claudecode-reviewer-image-design.md`

**Notes for the implementing engineer:**
- Repo is **not** a git repo and the user explicitly opted out of `git init` during this iteration. **Skip all `git commit` steps.** Use the validation/checkpoint commands at the end of each task instead.
- Apple Silicon host required. The image targets `linux/amd64` only.
- Tests for the Python staging script run on the **host** (not inside the image). Install pytest with `pipx install pytest` or `python3 -m pip install --user pytest` if it isn't already available.
- Image build takes ~10–15 min on first run (CodeQL pack download is the slow phase). Use `docker build --progress=plain` so you can watch.

---

## Pre-flight

- [ ] **Step 1: Verify host environment**

Run:
```bash
docker version | head -5
uname -m
python3 --version
python3 -m pytest --version 2>/dev/null || echo "MISSING: install with 'pipx install pytest'"
```

Expected:
- Docker version 25+ (or whatever Docker Desktop ships — anything recent is fine)
- `uname -m` returns `arm64`
- Python 3.10+
- pytest 7.x or later

If pytest is missing: `pipx install pytest` (or `python3 -m pip install --user pytest`).

- [ ] **Step 2: Look up current pinned versions to use**

The Dockerfile uses build args. Pick concrete versions before building. Look up the current latest stable for each:

```bash
# Claude Code (npm)
npm view @anthropic-ai/claude-code version
# Semgrep (PyPI)
curl -s https://pypi.org/pypi/semgrep/json | jq -r '.info.version'
# CodeQL CLI (GitHub releases)
curl -s https://api.github.com/repos/github/codeql-cli-binaries/releases/latest | jq -r '.tag_name'
# trailofbits/skills HEAD commit (for pinning)
git ls-remote https://github.com/trailofbits/skills HEAD | awk '{print $1}'
```

Record the four values; you'll pass them as `--build-arg` flags in Task 18. Note them now in a scratch file or your memory:
- `CLAUDE_CODE_VERSION` = (e.g., `1.x.y`)
- `SEMGREP_VERSION` = (e.g., `1.115.0`)
- `CODEQL_VERSION` = (e.g., `v2.20.0`)
- `TOB_SKILLS_REF` = (full SHA from `ls-remote`)

---

## File Structure

The plan produces these files under `/Users/drewkirkpatrick/Downloads/claudeCodeReviewer/`:

```
claudeCodeReviewer/
├── Dockerfile
├── .dockerignore
├── README.md
├── scripts/
│   ├── stage_plugins.py        ← pre-stages ToB plugins at image build
│   ├── test_stage_plugins.py   ← pytest unit tests
│   └── conftest.py             ← adds scripts/ to sys.path for tests
└── docs/
    └── superpowers/
        ├── specs/
        │   └── 2026-04-28-claudecode-reviewer-image-design.md   (already exists)
        └── plans/
            └── 2026-04-28-claudecode-reviewer-image.md           (this file)
```

`stage_plugins.py` uses underscores (not hyphens) so it's importable as a Python module from the test file. The spec mentions `stage-plugins.py`; treat the underscore form as the canonical name.

---

## Task 1: Set up scripts/ skeleton + test fixture builder

**Files:**
- Create: `scripts/conftest.py`
- Create: `scripts/test_stage_plugins.py`
- Create: `scripts/stage_plugins.py` (empty placeholder)
- Create: `.dockerignore`

The staging script will be built up TDD-style. We start by creating an empty module, a test fixture helper that builds a fake marketplace dir on disk, and one trivial passing test to prove the scaffolding works.

- [ ] **Step 1: Create `scripts/conftest.py`** — adds `scripts/` to `sys.path` so tests can `import stage_plugins`

Create file `scripts/conftest.py` with content:
```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
```

- [ ] **Step 2: Create `scripts/stage_plugins.py`** — empty module, just needs to exist for imports

Create file `scripts/stage_plugins.py` with content:
```python
"""Pre-stage Trail of Bits Claude Code plugins for offline image use.

See docs/superpowers/specs/2026-04-28-claudecode-reviewer-image-design.md
"""
```

- [ ] **Step 3: Create `scripts/test_stage_plugins.py`** — fixture helper + smoke test

Create file `scripts/test_stage_plugins.py` with content:
```python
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
```

- [ ] **Step 4: Run the tests to verify scaffolding**

Run:
```bash
cd /Users/drewkirkpatrick/Downloads/claudeCodeReviewer
python3 -m pytest scripts/ -v
```

Expected: 2 tests pass (`test_module_importable`, `test_make_marketplace_fixture`).

- [ ] **Step 5: Create `.dockerignore`**

Create file `.dockerignore` with content:
```
docs/
.git/
.DS_Store
*.swp
__pycache__/
.pytest_cache/
README.md
```

This keeps the build context small. Only `Dockerfile` and `scripts/` need to be in the build context.

---

## Task 2: stage_plugins.py — copy plugin to cache (TDD)

**Files:**
- Modify: `scripts/stage_plugins.py`
- Modify: `scripts/test_stage_plugins.py`

The first piece of real logic: given a marketplace clone path, marketplace name, plugin name, and a target Claude config dir, copy the plugin tree into `<claude-dir>/plugins/cache/<marketplace>/<plugin>/<version>/`. Version is read from `<plugin>/.claude-plugin/plugin.json`.

- [ ] **Step 1: Write the failing test**

Add to `scripts/test_stage_plugins.py`:
```python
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
```

- [ ] **Step 2: Run the tests to confirm they fail**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py::test_copy_plugin_to_cache -v
```

Expected: FAIL with `AttributeError: module 'stage_plugins' has no attribute 'copy_plugin_to_cache'`.

- [ ] **Step 3: Implement `copy_plugin_to_cache`**

Add to `scripts/stage_plugins.py`:
```python
import json
import shutil
from pathlib import Path


def copy_plugin_to_cache(
    *,
    marketplace_clone: Path,
    marketplace_name: str,
    plugin_name: str,
    claude_dir: Path,
) -> Path:
    """Copy `<marketplace_clone>/plugins/<plugin>/` to the Claude Code cache.

    Reads the plugin's version from its plugin.json and writes to
    `<claude_dir>/plugins/cache/<marketplace_name>/<plugin>/<version>/`.

    Returns the absolute install path. Raises FileNotFoundError if the
    plugin doesn't exist in the marketplace clone.
    """
    plugin_src = Path(marketplace_clone) / "plugins" / plugin_name
    if not plugin_src.is_dir():
        raise FileNotFoundError(f"plugin not found: {plugin_src}")

    manifest = json.loads(
        (plugin_src / ".claude-plugin" / "plugin.json").read_text()
    )
    version = manifest["version"]

    dest = (
        Path(claude_dir)
        / "plugins"
        / "cache"
        / marketplace_name
        / plugin_name
        / version
    )
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(plugin_src, dest)
    return dest
```

- [ ] **Step 4: Run the tests to confirm they pass**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py -v
```

Expected: 5 tests pass (the 2 from Task 1 + 3 new ones).

---

## Task 3: stage_plugins.py — write known_marketplaces.json (TDD)

**Files:**
- Modify: `scripts/stage_plugins.py`
- Modify: `scripts/test_stage_plugins.py`

`known_marketplaces.json` is one of the persistence files Claude Code reads at launch. It maps marketplace names to their source + local install location + last-updated timestamp.

- [ ] **Step 1: Write the failing test**

Add to `scripts/test_stage_plugins.py`:
```python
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
```

- [ ] **Step 2: Run the test to confirm it fails**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py::test_write_known_marketplaces -v
```

Expected: FAIL with AttributeError on `write_known_marketplaces`.

- [ ] **Step 3: Implement `write_known_marketplaces`**

Add to `scripts/stage_plugins.py`:
```python
def write_known_marketplaces(
    *,
    claude_dir: Path,
    marketplace_name: str,
    source_repo: str,
    install_location: Path,
    last_updated: str,
) -> Path:
    """Write `<claude_dir>/plugins/known_marketplaces.json`.

    Returns the path written.
    """
    out_path = Path(claude_dir) / "plugins" / "known_marketplaces.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        marketplace_name: {
            "source": {"source": "github", "repo": source_repo},
            "installLocation": str(install_location),
            "lastUpdated": last_updated,
        }
    }
    out_path.write_text(json.dumps(payload, indent=2))
    return out_path
```

- [ ] **Step 4: Run the tests to confirm they pass**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py -v
```

Expected: 6 tests pass.

---

## Task 4: stage_plugins.py — write installed_plugins.json (TDD)

**Files:**
- Modify: `scripts/stage_plugins.py`
- Modify: `scripts/test_stage_plugins.py`

`installed_plugins.json` (v2 format) lists every installed plugin with its install path, version, timestamps, and git commit SHA. Format observed empirically in `~/.claude/plugins/installed_plugins.json` of an existing Claude Code install.

- [ ] **Step 1: Write the failing test**

Add to `scripts/test_stage_plugins.py`:
```python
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
```

- [ ] **Step 2: Run the test to confirm it fails**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py::test_write_installed_plugins -v
```

Expected: FAIL with AttributeError on `write_installed_plugins`.

- [ ] **Step 3: Implement `write_installed_plugins`**

Add to `scripts/stage_plugins.py`:
```python
def write_installed_plugins(
    *,
    claude_dir: Path,
    marketplace_name: str,
    plugin_entries: list[dict],
    git_commit_sha: str,
    timestamp: str,
) -> Path:
    """Write `<claude_dir>/plugins/installed_plugins.json` (v2 format).

    `plugin_entries` is a list of {name, version, install_path} dicts.
    """
    out_path = Path(claude_dir) / "plugins" / "installed_plugins.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 2, "plugins": {}}
    for entry in plugin_entries:
        key = f"{entry['name']}@{marketplace_name}"
        payload["plugins"][key] = [
            {
                "scope": "user",
                "installPath": str(entry["install_path"]),
                "version": entry["version"],
                "installedAt": timestamp,
                "lastUpdated": timestamp,
                "gitCommitSha": git_commit_sha,
            }
        ]
    out_path.write_text(json.dumps(payload, indent=2))
    return out_path
```

- [ ] **Step 4: Run the tests to confirm they pass**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py -v
```

Expected: 7 tests pass.

---

## Task 5: stage_plugins.py — write settings.json (TDD)

**Files:**
- Modify: `scripts/stage_plugins.py`
- Modify: `scripts/test_stage_plugins.py`

`~/.claude/settings.json` is the user-facing config that declares which marketplaces are known and which plugins are enabled. Field names match what's already on disk in a working Claude Code install: `extraKnownMarketplaces` and `enabledPlugins`.

If a settings.json already exists, we must merge — not overwrite — because the analyst may have other settings (e.g., `effortLevel`).

- [ ] **Step 1: Write the failing tests**

Add to `scripts/test_stage_plugins.py`:
```python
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
```

- [ ] **Step 2: Run the tests to confirm they fail**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py -k "settings" -v
```

Expected: FAIL with AttributeError on `write_settings`.

- [ ] **Step 3: Implement `write_settings`**

Add to `scripts/stage_plugins.py`:
```python
def write_settings(
    *,
    claude_dir: Path,
    marketplace_name: str,
    source_repo: str,
    enabled_plugin_names: list[str],
) -> Path:
    """Write/merge `<claude_dir>/settings.json` with marketplace + enabled plugins."""
    claude_dir = Path(claude_dir)
    claude_dir.mkdir(parents=True, exist_ok=True)
    out_path = claude_dir / "settings.json"

    if out_path.exists():
        settings = json.loads(out_path.read_text())
    else:
        settings = {}

    settings.setdefault("extraKnownMarketplaces", {})
    settings["extraKnownMarketplaces"][marketplace_name] = {
        "source": {"source": "github", "repo": source_repo}
    }

    settings.setdefault("enabledPlugins", {})
    for name in enabled_plugin_names:
        settings["enabledPlugins"][f"{name}@{marketplace_name}"] = True

    out_path.write_text(json.dumps(settings, indent=2))
    return out_path
```

- [ ] **Step 4: Run the tests to confirm they pass**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py -v
```

Expected: 9 tests pass.

---

## Task 6: stage_plugins.py — orchestrator + CLI (TDD)

**Files:**
- Modify: `scripts/stage_plugins.py`
- Modify: `scripts/test_stage_plugins.py`

Glue the four primitives together. The orchestrator function reads the marketplace clone's git commit SHA, computes a single timestamp, copies each enabled plugin's tree to the cache, and writes all three persistence files. Then add an `argparse` CLI so the Dockerfile can invoke it.

- [ ] **Step 1: Write the failing test for the orchestrator**

Add to `scripts/test_stage_plugins.py`:
```python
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
```

- [ ] **Step 2: Run the test to confirm it fails**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py::test_stage_marketplace_end_to_end -v
```

Expected: FAIL with AttributeError on `stage_marketplace`.

- [ ] **Step 3: Implement `stage_marketplace`**

Add to `scripts/stage_plugins.py`:
```python
def stage_marketplace(
    *,
    marketplace_clone: Path,
    marketplace_name: str,
    source_repo: str,
    claude_dir: Path,
    enabled_plugin_names: list[str],
    git_commit_sha: str,
    timestamp: str,
) -> None:
    """Pre-stage the marketplace + a curated subset of plugins.

    Performs all four side-effects:
      - copy each enabled plugin's tree to the Claude Code cache
      - write known_marketplaces.json
      - write installed_plugins.json
      - write/merge settings.json
    """
    plugin_entries = []
    for name in enabled_plugin_names:
        install_path = copy_plugin_to_cache(
            marketplace_clone=marketplace_clone,
            marketplace_name=marketplace_name,
            plugin_name=name,
            claude_dir=claude_dir,
        )
        manifest = json.loads(
            (Path(marketplace_clone) / "plugins" / name / ".claude-plugin" / "plugin.json").read_text()
        )
        plugin_entries.append({
            "name": name,
            "version": manifest["version"],
            "install_path": install_path,
        })

    write_known_marketplaces(
        claude_dir=claude_dir,
        marketplace_name=marketplace_name,
        source_repo=source_repo,
        install_location=Path(marketplace_clone),
        last_updated=timestamp,
    )
    write_installed_plugins(
        claude_dir=claude_dir,
        marketplace_name=marketplace_name,
        plugin_entries=plugin_entries,
        git_commit_sha=git_commit_sha,
        timestamp=timestamp,
    )
    write_settings(
        claude_dir=claude_dir,
        marketplace_name=marketplace_name,
        source_repo=source_repo,
        enabled_plugin_names=enabled_plugin_names,
    )
```

- [ ] **Step 4: Add the CLI entry point**

Append to `scripts/stage_plugins.py`:
```python
import argparse
import subprocess
from datetime import datetime, timezone


def _git_head_sha(repo: Path) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        text=True,
    ).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--marketplace-clone", required=True, type=Path,
                        help="Path to the cloned marketplace repo (must include .git/)")
    parser.add_argument("--marketplace-name", required=True,
                        help="Name to register the marketplace under (e.g. 'trailofbits')")
    parser.add_argument("--marketplace-source-repo", required=True,
                        help="GitHub owner/repo source (e.g. 'trailofbits/skills')")
    parser.add_argument("--claude-dir", required=True, type=Path,
                        help="Target Claude Code config dir (e.g. /home/analyst/.claude)")
    parser.add_argument("--enable", required=True, nargs="+",
                        help="Plugin names to enable")
    args = parser.parse_args()

    git_sha = _git_head_sha(args.marketplace_clone)
    timestamp = datetime.now(timezone.utc).isoformat()

    stage_marketplace(
        marketplace_clone=args.marketplace_clone,
        marketplace_name=args.marketplace_name,
        source_repo=args.marketplace_source_repo,
        claude_dir=args.claude_dir,
        enabled_plugin_names=args.enable,
        git_commit_sha=git_sha,
        timestamp=timestamp,
    )
    print(f"Staged {len(args.enable)} plugins from {args.marketplace_name} into {args.claude_dir}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Run the tests to confirm they pass**

Run:
```bash
python3 -m pytest scripts/test_stage_plugins.py -v
```

Expected: 10 tests pass.

- [ ] **Step 6: Smoke-test the CLI on a synthetic marketplace**

Run:
```bash
TMP=$(mktemp -d)
mkdir -p "$TMP/mkt/.claude-plugin"
echo '{"name":"trailofbits"}' > "$TMP/mkt/.claude-plugin/marketplace.json"
mkdir -p "$TMP/mkt/plugins/foo/.claude-plugin"
echo '{"name":"foo","version":"1.0.0"}' > "$TMP/mkt/plugins/foo/.claude-plugin/plugin.json"
mkdir -p "$TMP/mkt/plugins/foo/skills/demo"
echo "skill" > "$TMP/mkt/plugins/foo/skills/demo/SKILL.md"
git -C "$TMP/mkt" init -q
git -C "$TMP/mkt" -c user.email=t@t -c user.name=t add -A
git -C "$TMP/mkt" -c user.email=t@t -c user.name=t commit -q -m init

python3 scripts/stage_plugins.py \
  --marketplace-clone "$TMP/mkt" \
  --marketplace-name trailofbits \
  --marketplace-source-repo trailofbits/skills \
  --claude-dir "$TMP/claude" \
  --enable foo

cat "$TMP/claude/settings.json"
ls "$TMP/claude/plugins/cache/trailofbits/foo/1.0.0/"
rm -rf "$TMP"
```

Expected:
- `settings.json` contains `extraKnownMarketplaces.trailofbits` and `enabledPlugins["foo@trailofbits"] == true`
- The cache dir contains `.claude-plugin/`, `skills/`, etc.
- Output line: `Staged 1 plugins from trailofbits into <tmp>/claude`

---

## Task 7: Dockerfile — base layer + system dependencies

**Files:**
- Create: `Dockerfile`

Establish the base image and apt packages. We build incrementally and verify each layer with an interactive shell.

- [ ] **Step 1: Create the initial Dockerfile**

Create file `Dockerfile` with content:
```dockerfile
# syntax=docker/dockerfile:1.7
# Claude Code Reviewer image — see docs/superpowers/specs/2026-04-28-claudecode-reviewer-image-design.md
FROM ubuntu:24.04

ARG CLAUDE_CODE_VERSION
ARG SEMGREP_VERSION
ARG CODEQL_VERSION
ARG TOB_SKILLS_REF

ENV DEBIAN_FRONTEND=noninteractive

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl wget git unzip jq ripgrep ca-certificates \
        python3 python3-pip python3-venv pipx \
        nodejs npm \
        build-essential \
        openjdk-21-jdk-headless \
        golang-go \
    && rm -rf /var/lib/apt/lists/*
```

- [ ] **Step 2: Build to this point and verify**

Run:
```bash
cd /Users/drewkirkpatrick/Downloads/claudeCodeReviewer
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=placeholder \
  --build-arg SEMGREP_VERSION=placeholder \
  --build-arg CODEQL_VERSION=placeholder \
  --build-arg TOB_SKILLS_REF=placeholder \
  --progress=plain \
  -t claudecode-reviewer:wip .
```

Expected: build succeeds.

Run a smoke test:
```bash
docker run --rm --platform linux/amd64 claudecode-reviewer:wip /bin/bash -c \
  "git --version && python3 --version && node --version && jq --version && rg --version | head -1 && javac --version && go version"
```

Expected: all commands print versions cleanly. Java is OpenJDK 21, Go is 1.22+, Node 20+, Python 3.12+, ripgrep 14+ (versions depend on Ubuntu 24.04 archive).

---

## Task 8: Dockerfile — install Claude Code

**Files:**
- Modify: `Dockerfile`

Install pinned Claude Code via npm.

- [ ] **Step 1: Append the Claude Code install layer**

Add to `Dockerfile` after the apt install block:
```dockerfile
# Claude Code (pinned)
RUN npm install -g @anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}
```

- [ ] **Step 2: Build with the real Claude Code version from Pre-flight Step 2**

Run (substitute the actual version you recorded):
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<the version> \
  --build-arg SEMGREP_VERSION=placeholder \
  --build-arg CODEQL_VERSION=placeholder \
  --build-arg TOB_SKILLS_REF=placeholder \
  -t claudecode-reviewer:wip .
```

Expected: build succeeds.

Run smoke test:
```bash
docker run --rm --platform linux/amd64 claudecode-reviewer:wip claude --version
```

Expected: prints the pinned Claude Code version.

---

## Task 9: Dockerfile — install Semgrep + telemetry off

**Files:**
- Modify: `Dockerfile`

Semgrep installs as the analyst user via pipx. Note: this layer must come **after** we create the analyst user. So we'll defer the actual install but set the env var now.

- [ ] **Step 1: Add the env var early in the Dockerfile**

Insert after the `ENV DEBIAN_FRONTEND=noninteractive` line:
```dockerfile
# Semgrep telemetry off — required for client work
ENV SEMGREP_SEND_METRICS=off
```

(The actual `pipx install semgrep` call comes later in Task 14, after the analyst user is created.)

- [ ] **Step 2: Verify env var is in the image**

Build (re-uses cached layers):
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=placeholder \
  --build-arg CODEQL_VERSION=placeholder \
  --build-arg TOB_SKILLS_REF=placeholder \
  -t claudecode-reviewer:wip .

docker run --rm --platform linux/amd64 claudecode-reviewer:wip env | grep SEMGREP
```

Expected: `SEMGREP_SEND_METRICS=off`.

---

## Task 10: Dockerfile — install CodeQL CLI

**Files:**
- Modify: `Dockerfile`

CodeQL ships only an x86_64 Linux zip (no native arm64 build). The image is `linux/amd64` so this works directly; on Apple Silicon hosts it runs via Rosetta 2.

- [ ] **Step 1: Append the CodeQL install layer**

Add to `Dockerfile` after the Claude Code install:
```dockerfile
# CodeQL CLI (pinned)
RUN wget -q https://github.com/github/codeql-cli-binaries/releases/download/${CODEQL_VERSION}/codeql-linux64.zip -O /tmp/codeql.zip \
    && unzip -q /tmp/codeql.zip -d /opt \
    && rm /tmp/codeql.zip
ENV PATH="/opt/codeql:${PATH}"
```

- [ ] **Step 2: Build with the real CodeQL version**

Run (substitute the actual `v2.x.y` tag):
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=placeholder \
  --build-arg CODEQL_VERSION=<the codeql version, e.g. v2.20.0> \
  --build-arg TOB_SKILLS_REF=placeholder \
  -t claudecode-reviewer:wip .
```

Expected: build succeeds. (CodeQL zip is ~500 MB, this layer takes a minute or two.)

Smoke test:
```bash
docker run --rm --platform linux/amd64 claudecode-reviewer:wip codeql --version
```

Expected: prints the pinned CodeQL version.

---

## Task 11: Dockerfile — clone third-party Semgrep rulesets

**Files:**
- Modify: `Dockerfile`

Three rulesets cloned to `/opt/rulesets/`. Important: Decurity uses the `master` branch, not `main`.

- [ ] **Step 1: Append the rulesets clone layer**

Add to `Dockerfile` after the CodeQL install:
```dockerfile
# Third-party Semgrep rulesets
RUN mkdir -p /opt/rulesets \
    && git clone --depth 1 https://github.com/trailofbits/semgrep-rules /opt/rulesets/tob-rules \
    && git clone --depth 1 https://github.com/0xdea/semgrep-rules /opt/rulesets/dea-rules \
    && git clone --depth 1 -b master https://github.com/Decurity/semgrep-smart-contracts /opt/rulesets/decurity-rules
```

- [ ] **Step 2: Build and verify**

Run:
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=placeholder \
  --build-arg CODEQL_VERSION=<version> \
  --build-arg TOB_SKILLS_REF=placeholder \
  -t claudecode-reviewer:wip .

docker run --rm --platform linux/amd64 claudecode-reviewer:wip ls /opt/rulesets/
```

Expected: three directories — `tob-rules/`, `dea-rules/`, `decurity-rules/`.

Verify Decurity is on master (sanity check that we got the right branch):
```bash
docker run --rm --platform linux/amd64 claudecode-reviewer:wip \
  ls /opt/rulesets/decurity-rules/solidity
```

Expected: `security/` subdir exists (where the actual rules live).

---

## Task 12: Dockerfile — clone ToB skills (offline reference)

**Files:**
- Modify: `Dockerfile`

Clone `trailofbits/skills` to `/opt/trailofbits-skills`, pinned to `TOB_SKILLS_REF` (a specific commit SHA) for reproducibility.

- [ ] **Step 1: Append the ToB skills clone layer**

Add to `Dockerfile` after the rulesets clones:
```dockerfile
# Trail of Bits Claude Code plugin marketplace (pinned to specific commit)
RUN git clone https://github.com/trailofbits/skills /opt/trailofbits-skills \
    && cd /opt/trailofbits-skills \
    && git checkout ${TOB_SKILLS_REF} \
    && git submodule update --init --recursive 2>/dev/null || true
```

(The submodule update is defensive — at the time of writing the repo has no submodules, but if they add any in the future this avoids a silent miss.)

- [ ] **Step 2: Build with the real TOB_SKILLS_REF**

Run (substitute the SHA from Pre-flight Step 2):
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=placeholder \
  --build-arg CODEQL_VERSION=<version> \
  --build-arg TOB_SKILLS_REF=<the SHA from ls-remote> \
  -t claudecode-reviewer:wip .

docker run --rm --platform linux/amd64 claudecode-reviewer:wip \
  bash -c 'ls /opt/trailofbits-skills/plugins/ | head -10 && echo --- && cd /opt/trailofbits-skills && git rev-parse HEAD'
```

Expected:
- `plugins/` lists ~40 plugin dirs (audit-context-building, etc.)
- `git rev-parse HEAD` matches the SHA you passed

---

## Task 13: Dockerfile — non-root user + ~/.claude marketplace clone

**Files:**
- Modify: `Dockerfile`

Create the `analyst` user (UID 1000), switch to it, set its PATH, then copy the ToB marketplace into `~/.claude/plugins/marketplaces/trailofbits/` (Claude Code looks here at launch).

- [ ] **Step 1: Append user creation and marketplace copy**

Add to `Dockerfile` after the ToB clone:
```dockerfile
# Non-root user
RUN useradd -m -u 1000 -s /bin/bash analyst
USER analyst
ENV PATH="/opt/codeql:/home/analyst/.local/bin:${PATH}"

# Copy marketplace into the location Claude Code reads from at launch.
# We copy (not symlink) so /opt/trailofbits-skills can be removed/updated
# without breaking Claude Code's view of the marketplace.
RUN mkdir -p /home/analyst/.claude/plugins/marketplaces \
    && cp -r /opt/trailofbits-skills /home/analyst/.claude/plugins/marketplaces/trailofbits
```

- [ ] **Step 2: Build and verify**

Run:
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=placeholder \
  --build-arg CODEQL_VERSION=<version> \
  --build-arg TOB_SKILLS_REF=<sha> \
  -t claudecode-reviewer:wip .

docker run --rm --platform linux/amd64 claudecode-reviewer:wip \
  bash -c 'whoami && id && ls /home/analyst/.claude/plugins/marketplaces/trailofbits/plugins/ | wc -l'
```

Expected:
- `whoami` prints `analyst`
- `id` shows `uid=1000(analyst) gid=1000(analyst)`
- The plugins dir has ~40 entries

---

## Task 14: Dockerfile — install Semgrep (as analyst)

**Files:**
- Modify: `Dockerfile`

Install pinned Semgrep via pipx as the analyst user.

- [ ] **Step 1: Append the Semgrep install layer**

Add to `Dockerfile` after the marketplace copy:
```dockerfile
# Semgrep (pinned, installed in analyst's pipx env)
RUN pipx install semgrep==${SEMGREP_VERSION}
```

- [ ] **Step 2: Build with the real Semgrep version**

Run:
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=<the semgrep version> \
  --build-arg CODEQL_VERSION=<version> \
  --build-arg TOB_SKILLS_REF=<sha> \
  -t claudecode-reviewer:wip .

docker run --rm --platform linux/amd64 claudecode-reviewer:wip \
  bash -c 'semgrep --version && env | grep SEMGREP'
```

Expected:
- semgrep prints the pinned version
- `SEMGREP_SEND_METRICS=off` is in the env

---

## Task 15: Dockerfile — pre-cache CodeQL query packs

**Files:**
- Modify: `Dockerfile`

`codeql pack download` fetches and caches the seven language packs the spec lists. This is the slowest layer (~1–3 GB downloaded), but it means scans run instantly offline.

- [ ] **Step 1: Append the pack-download layer**

Add to `Dockerfile` after the Semgrep install:
```dockerfile
# Pre-cache CodeQL query packs (large download — slow first build, fast scans afterward)
RUN codeql pack download \
        codeql/python-queries \
        codeql/javascript-queries \
        codeql/java-queries \
        codeql/cpp-queries \
        codeql/csharp-queries \
        codeql/go-queries \
        codeql/ruby-queries
```

- [ ] **Step 2: Build (this is the slow one — ~5–10 min)**

Run:
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=<version> \
  --build-arg CODEQL_VERSION=<version> \
  --build-arg TOB_SKILLS_REF=<sha> \
  --progress=plain \
  -t claudecode-reviewer:wip .

# Verify packs are present
docker run --rm --platform linux/amd64 claudecode-reviewer:wip \
  codeql pack ls
```

Expected: lists at least the 7 query packs. (Output is multi-column; just verify e.g. `codeql/python-queries` appears.)

---

## Task 16: Dockerfile — pre-stage ToB plugins

**Files:**
- Modify: `Dockerfile`

Copy the staging script into the image and run it. After this layer, `~/.claude/settings.json`, `~/.claude/plugins/known_marketplaces.json`, `~/.claude/plugins/installed_plugins.json`, and `~/.claude/plugins/cache/trailofbits/...` all exist and are populated.

- [ ] **Step 1: Append the staging step**

Add to `Dockerfile` after the CodeQL pack download:
```dockerfile
# Pre-stage curated ToB plugins so they're enabled on first claude launch
COPY --chown=analyst:analyst scripts/stage_plugins.py /usr/local/bin/stage_plugins.py
RUN python3 /usr/local/bin/stage_plugins.py \
        --marketplace-clone /home/analyst/.claude/plugins/marketplaces/trailofbits \
        --marketplace-name trailofbits \
        --marketplace-source-repo trailofbits/skills \
        --claude-dir /home/analyst/.claude \
        --enable \
            audit-context-building \
            static-analysis \
            insecure-defaults \
            sharp-edges \
            variant-analysis \
            fp-check \
            supply-chain-risk-auditor \
            differential-review \
            entry-point-analyzer \
            testing-handbook-skills \
            semgrep-rule-creator
```

- [ ] **Step 2: Build and verify staging worked**

Run:
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=<version> \
  --build-arg CODEQL_VERSION=<version> \
  --build-arg TOB_SKILLS_REF=<sha> \
  -t claudecode-reviewer:wip .

docker run --rm --platform linux/amd64 claudecode-reviewer:wip \
  bash -c '
    echo "=== settings.json ===" && cat /home/analyst/.claude/settings.json &&
    echo "=== known_marketplaces.json ===" && cat /home/analyst/.claude/plugins/known_marketplaces.json &&
    echo "=== installed_plugins.json (first 50 lines) ===" && head -50 /home/analyst/.claude/plugins/installed_plugins.json &&
    echo "=== cache dirs ===" && ls /home/analyst/.claude/plugins/cache/trailofbits/
  '
```

Expected:
- `settings.json` has `extraKnownMarketplaces.trailofbits` and 11 entries under `enabledPlugins`
- `known_marketplaces.json` has the trailofbits entry with `installLocation` `/home/analyst/.claude/plugins/marketplaces/trailofbits` and a real ISO-8601 timestamp
- `installed_plugins.json` is v2 format with 11 plugin entries, each with a real `gitCommitSha` (matches `TOB_SKILLS_REF`)
- 11 plugin dirs in the cache: `audit-context-building`, `static-analysis`, ..., `semgrep-rule-creator`

---

## Task 17: Dockerfile — final config (WORKDIR + ENTRYPOINT)

**Files:**
- Modify: `Dockerfile`

Set the working directory and entrypoint. Image is now complete.

- [ ] **Step 1: Append final config**

Add to the bottom of `Dockerfile`:
```dockerfile
WORKDIR /workspace
ENTRYPOINT ["/bin/bash"]
```

- [ ] **Step 2: Final build, tag as `:latest`**

Run:
```bash
docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION=<version> \
  --build-arg SEMGREP_VERSION=<version> \
  --build-arg CODEQL_VERSION=<version> \
  --build-arg TOB_SKILLS_REF=<sha> \
  -t claudecode-reviewer:latest .

docker images claudecode-reviewer:latest
```

Expected: image exists; size ~5–7 GB.

---

## Task 18: Smoke test the full image

**Files:** none (this is verification only)

Run the image as it'll actually be used and verify the integrated experience.

- [ ] **Step 1: Set up a per-engagement directory layout on the host**

```bash
mkdir -p /tmp/test-engagement/code /tmp/test-engagement/output
echo 'def hello(): return "hi"' > /tmp/test-engagement/code/sample.py
```

- [ ] **Step 2: Launch the image with the documented invocation**

```bash
docker run --rm -it --platform linux/amd64 \
  -v /tmp/test-engagement/code:/workspace/code:ro \
  -v /tmp/test-engagement/output:/workspace/output \
  claudecode-reviewer:latest
```

Expected: drops you into a bash shell at `/workspace` as `analyst`.

- [ ] **Step 3: Inside the container, verify all tools are on PATH and work**

In the container shell, run:
```bash
which claude semgrep codeql
claude --version
semgrep --version
codeql --version
ls /workspace/code/
```

Expected: all three `which` lines resolve; versions print; `sample.py` listed.

- [ ] **Step 4: Inside the container, verify the ToB plugins are enabled**

In the container shell:
```bash
claude --print "/plugin list"
```

Expected: lists 11 ToB plugins as enabled (`audit-context-building`, `static-analysis`, etc.).

If `--print` doesn't accept slash commands directly, instead run `claude` interactively and type `/plugin list` — same result expected. If neither works, fall back to inspecting the config files: `cat ~/.claude/settings.json` should show the enabledPlugins entries.

- [ ] **Step 5: Inside the container, verify `claude /login` works (manual)**

Run `claude` interactively. Trigger `/login`. Expected behavior:
- Claude Code prints a URL and a short verification code
- Open the URL on your host browser, authenticate via TrustedSec Teams SSO
- The browser shows a code; paste it back into the container terminal
- Claude reports successful login

Once logged in, ask Claude something simple (e.g., "list files in /workspace/code") to verify the connection.

If the login fails or hangs, document the actual behavior — the auth flow is the main thing the rest of the design hinges on.

- [ ] **Step 6: Inside the container, run a Semgrep scan against the sample**

```bash
semgrep --config /opt/rulesets/tob-rules /workspace/code
```

Expected: scan completes (the sample is trivial so likely 0 findings — but the run should not error).

- [ ] **Step 7: Inside the container, write a sample report to /workspace/output**

```bash
mkdir -p /workspace/output/reports
echo "# Test report" > /workspace/output/reports/test.md
exit
```

- [ ] **Step 8: Verify the report persisted on the host**

Back on the host:
```bash
cat /tmp/test-engagement/output/reports/test.md
```

Expected: prints `# Test report`. (This proves the bind mount + ephemeral container model works.)

- [ ] **Step 9: Cleanup**

```bash
rm -rf /tmp/test-engagement
```

---

## Task 19: README.md

**Files:**
- Create: `README.md`

Final piece — analyst-facing documentation: build, run, auth, common workflows.

- [ ] **Step 1: Create `README.md`**

Create file `README.md` with content:
````markdown
# claudeCodeReviewer

Containerized code-review environment bundling Claude Code, Semgrep, CodeQL, and the Trail of Bits Claude Code plugin marketplace. Designed for one-shot client engagements: re-authenticate per session, no credentials persist.

## Requirements

- Apple Silicon Mac (image is `linux/amd64` only)
- Docker Desktop 25+
- Anthropic Claude Code account (Teams or Pro/Max — uses OAuth device flow)

## Build

```bash
# Look up current pinned versions:
CLAUDE_CODE_VERSION=$(npm view @anthropic-ai/claude-code version)
SEMGREP_VERSION=$(curl -s https://pypi.org/pypi/semgrep/json | jq -r '.info.version')
CODEQL_VERSION=$(curl -s https://api.github.com/repos/github/codeql-cli-binaries/releases/latest | jq -r '.tag_name')
TOB_SKILLS_REF=$(git ls-remote https://github.com/trailofbits/skills HEAD | awk '{print $1}')

docker build --platform linux/amd64 \
  --build-arg CLAUDE_CODE_VERSION="$CLAUDE_CODE_VERSION" \
  --build-arg SEMGREP_VERSION="$SEMGREP_VERSION" \
  --build-arg CODEQL_VERSION="$CODEQL_VERSION" \
  --build-arg TOB_SKILLS_REF="$TOB_SKILLS_REF" \
  -t claudecode-reviewer:latest .
```

First build is ~10–15 min (CodeQL pack download dominates). Re-builds after small changes use cached layers and are seconds.

## Run

Per-engagement on-host layout:

```
~/engagements/<client-name>/
├── code/        # client source (mount as read-only)
└── output/      # reports, scan results, CodeQL DBs (mount writable)
```

Launch:

```bash
cd ~/engagements/<client-name>
mkdir -p code output  # if not already present
docker run --rm -it --platform linux/amd64 \
  -v "$(pwd)/code":/workspace/code:ro \
  -v "$(pwd)/output":/workspace/output \
  claudecode-reviewer:latest
```

You'll land in a bash shell at `/workspace` as the `analyst` user.

## First-session checklist

1. **Authenticate Claude Code:** run `claude` and follow `/login`. The OAuth device flow prints a URL and a short code — open the URL in your host browser, authenticate via Teams SSO, paste the code back. Credentials are stored in `~/.claude/.credentials.json` for the life of the container only; `--rm` discards them on exit.
2. **Verify plugins are loaded:** run `/plugin list` inside Claude. You should see 11 Trail of Bits plugins as enabled.
3. **Sanity-check the tools:** `semgrep --version`, `codeql --version`. Both should print pinned versions.

## Reports must go in `/workspace/output/`

Anything in `/workspace/output/` survives the container exit (it's a bind mount to your host directory). Anything elsewhere — including `~/.claude/` — is destroyed by `--rm`. Conventions:

| Path inside container | What it's for |
|---|---|
| `/workspace/output/reports/` | Narrative findings (Markdown) |
| `/workspace/output/scans/semgrep/` | Semgrep JSON/SARIF |
| `/workspace/output/scans/codeql/` | CodeQL SARIF |
| `/workspace/output/codeql-dbs/` | CodeQL databases (1–5 GB each — delete after engagement) |

When the engagement is done, zip up `output/` and ship.

## Common scan invocations

### Semgrep with bundled rulesets

```bash
# Trail of Bits rules (also available via registry as p/trailofbits)
semgrep --config /opt/rulesets/tob-rules /workspace/code

# 0xdea rules (C/C++ focused)
semgrep --config /opt/rulesets/dea-rules/rules /workspace/code

# Decurity smart-contract rules (Solidity/Solana/Cairo; some need --pro)
semgrep --config /opt/rulesets/decurity-rules/solidity/security /workspace/code

# Output SARIF for tooling
semgrep --sarif --output=/workspace/output/scans/semgrep/findings.sarif \
        --config /opt/rulesets/tob-rules /workspace/code
```

### CodeQL — build a database, then run query packs

```bash
# Python example
codeql database create /workspace/output/codeql-dbs/python-db \
  --language=python --source-root=/workspace/code

codeql database analyze /workspace/output/codeql-dbs/python-db \
  --format=sarif-latest \
  --output=/workspace/output/scans/codeql/python.sarif \
  codeql/python-queries

# Other supported languages: javascript, java, cpp, csharp, go, ruby
```

### Claude with Trail of Bits plugins

The 11 pre-enabled plugins activate automatically inside `claude`. Notable ones:

- `static-analysis` — orchestrates CodeQL + Semgrep + SARIF parsing in one workflow
- `audit-context-building` — deep architectural pass before bug-hunting
- `differential-review` — git-diff-aware review (point it at a commit/PR diff)
- `variant-analysis` — once you find a bug, find similar ones across the codebase
- `fp-check` — false-positive verification with documented gates
- `supply-chain-risk-auditor` — dependency risk scoring
- `entry-point-analyzer` — attack-surface mapping
- `insecure-defaults`, `sharp-edges` — config and API footgun checks
- `testing-handbook-skills` — ToB AppSec testing handbook
- `semgrep-rule-creator` — author custom rules during the engagement

Run `/plugin list` to see all enabled. Run `/plugin install <name>@trailofbits` mid-session to add others from the marketplace (e.g., `building-secure-contracts`, `entry-point-analyzer`, `yara-authoring`).

## Troubleshooting

- **`/plugin list` shows nothing or errors**: pre-staging may be out of sync with this Claude Code version. Inspect `~/.claude/settings.json` and `~/.claude/plugins/installed_plugins.json` — they should match the format documented in the design doc. Rebuild the image to pick up format changes.
- **Decurity rules emit `--pro` warnings**: expected. Those rules require Semgrep Pro; without it they silently skip. Ignore.
- **CodeQL DB build fails on Java/Go**: ensure the source you mounted has the build files (`pom.xml`, `go.mod`, etc.). CodeQL extracts from a working build.
- **`claude /login` fails**: confirm you're pasting the right code — the verification code is short and case-sensitive. The URL must be opened on the host (your Mac) where you can complete Teams SSO.

## Updating

To pull newer versions of any tool, rebuild with the new build args. Pinning is reproducibility, not a moat — bump versions when you want.
````

- [ ] **Step 2: Verify the README renders correctly**

Run:
```bash
cat /Users/drewkirkpatrick/Downloads/claudeCodeReviewer/README.md | head -50
```

Expected: clean Markdown, no broken fences, no placeholder text.

---

## Final checkpoint

- [ ] **All tasks complete.** The repo now has:
  - `Dockerfile` — the image definition
  - `.dockerignore`
  - `scripts/stage_plugins.py` + tests
  - `README.md` — analyst docs
  - `docs/superpowers/specs/2026-04-28-claudecode-reviewer-image-design.md` — design
  - `docs/superpowers/plans/2026-04-28-claudecode-reviewer-image.md` — this plan

- [ ] **Re-run the host-side test suite once more for safety:**

```bash
cd /Users/drewkirkpatrick/Downloads/claudeCodeReviewer
python3 -m pytest scripts/ -v
```

Expected: 10 tests pass.

- [ ] **Re-run the full Docker build from cold cache (optional, validates reproducibility):**

```bash
docker builder prune -af
# Then re-build with the same build args from Task 17.
```

Expected: succeeds in ~10–15 min, identical image content.

- [ ] **Hand off to user for first interactive use:**

Tell the user the image is built as `claudecode-reviewer:latest` and reference the README. Note any quirks observed during smoke testing in Task 18 — especially the `claude /login` step, since that's the human-in-the-loop gating point.
