"""Pre-stage Trail of Bits Claude Code plugins for offline image use.

See docs/superpowers/specs/2026-04-28-claudecode-reviewer-image-design.md
"""
import argparse
import json
import shutil
import subprocess
from datetime import datetime, timezone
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
