# Claude Code Reviewer — Container Image Design

**Date:** 2026-04-28
**Status:** Draft
**Owner:** drew.kirkpatrick@trustedsec.com

## Summary

A reproducible Docker image (`linux/amd64`) that bundles Claude Code, Semgrep, CodeQL with pre-cached query packs, third-party Semgrep rulesets, and the Trail of Bits Claude Code plugin marketplace — pre-registered and pre-enabled with a curated set of plugins. Used for client code-review engagements where session isolation matters: the container re-authenticates each session and discards credentials on exit.

The image is `linux/amd64` (not `linux/arm64`) because GitHub does not publish a Linux arm64 CodeQL CLI binary. On Apple Silicon hosts, Docker Desktop's Rosetta 2 emulates amd64 transparently — slightly slower for CPU-bound work like CodeQL scans, but reliable.

## Goals

- One-shot, ephemeral environment for client code reviews (no creds or session state leaks across engagements)
- Tools immediately usable: `claude`, `semgrep`, `codeql` on `PATH`; CodeQL packs pre-cached; Semgrep rulesets at known paths
- Trail of Bits plugins loaded on first launch with no per-session setup beyond `claude /login`
- Reproducible: pinned versions for the security-relevant tools (Semgrep, CodeQL, Claude Code)
- Reports produced inside the container survive container exit

## Non-goals

- Native `linux/arm64` (blocked by CodeQL not shipping arm64 — see Constraints)
- Persistent Claude Code login across runs (deliberately re-auth every session)
- Slim image — this is a heavy review tool, not an Alpine container

## Constraints

| Constraint | Source |
|---|---|
| `linux/amd64` (runs on M2-Max via Rosetta 2) | GitHub publishes no Linux arm64 CodeQL CLI binary |
| Teams account auth via OAuth device flow | Org uses Anthropic Teams |
| No host `~/.claude/` mount | Per-session isolation for client work |
| Re-auth every session | Explicit user requirement |
| Semgrep telemetry off | Client confidentiality |

## Architecture

### Base image

`ubuntu:24.04` (`linux/amd64`).

### Tools

| Tool | Version policy | Install method |
|---|---|---|
| Claude Code CLI | Pinned (e.g. version current at image build) | `npm i -g @anthropic-ai/claude-code@<pinned>` |
| Semgrep | Pinned (e.g. `1.115.0`) | `pipx install semgrep==<pinned>` |
| CodeQL CLI | Pinned (e.g. `v2.20.0`) | Release zip → `/opt/codeql` |
| Node.js + npm | apt | OS package |
| Python 3 + pipx | apt | OS package |
| `git`, `curl`, `wget`, `jq`, `ripgrep`, `unzip` | apt | OS packages |
| `build-essential`, `openjdk-21-jdk`, `golang-go` | apt | Required for CodeQL DB extraction on compiled languages |

`SEMGREP_SEND_METRICS=off` set globally via `ENV`.

### Pre-cached on disk

**CodeQL query packs** in `/home/analyst/.codeql/packages/` (downloaded via `codeql pack download` at build time):
- `codeql/python-queries`
- `codeql/javascript-queries`
- `codeql/java-queries`
- `codeql/cpp-queries`
- `codeql/csharp-queries`
- `codeql/go-queries`
- `codeql/ruby-queries`

**Third-party Semgrep rulesets** in `/opt/rulesets/`:
| Path | Source | Branch | Invocation |
|---|---|---|---|
| `tob-rules/` | `trailofbits/semgrep-rules` | `main` | `semgrep --config /opt/rulesets/tob-rules` (or registry: `p/trailofbits`) |
| `dea-rules/` | `0xdea/semgrep-rules` | `main` | `semgrep --config /opt/rulesets/dea-rules/rules` (rules live under `rules/` subdir) |
| `decurity-rules/` | `Decurity/semgrep-smart-contracts` | `master` | `semgrep --config /opt/rulesets/decurity-rules/solidity/security` |

Note: Decurity uses `master`, not `main`. Some Decurity rules require Semgrep Pro (`--pro`); without Pro those rules silently skip.

**Trail of Bits plugin marketplace** in two locations:
- `/opt/trailofbits-skills/` — full clone of `trailofbits/skills` (offline reference, pinned to a known commit)
- `/home/analyst/.claude/plugins/marketplaces/trailofbits/` — same clone (Claude Code looks here)

### Plugin pre-staging (runs at build, as `analyst` user)

After cloning the marketplace into `~/.claude/plugins/marketplaces/trailofbits/`, the build script writes five state files so `claude` launches with the curated plugins already registered, installed, and enabled.

**`~/.claude/settings.json`:**
```json
{
  "extraKnownMarketplaces": {
    "trailofbits": {
      "source": { "source": "github", "repo": "trailofbits/skills" }
    }
  },
  "enabledPlugins": {
    "audit-context-building@trailofbits": true,
    "static-analysis@trailofbits": true,
    "insecure-defaults@trailofbits": true,
    "sharp-edges@trailofbits": true,
    "variant-analysis@trailofbits": true,
    "fp-check@trailofbits": true,
    "supply-chain-risk-auditor@trailofbits": true,
    "differential-review@trailofbits": true,
    "entry-point-analyzer@trailofbits": true,
    "testing-handbook-skills@trailofbits": true,
    "semgrep-rule-creator@trailofbits": true
  }
}
```

**`~/.claude/plugins/known_marketplaces.json`** — points to local install location:
```json
{
  "trailofbits": {
    "source": { "source": "github", "repo": "trailofbits/skills" },
    "installLocation": "/home/analyst/.claude/plugins/marketplaces/trailofbits",
    "lastUpdated": "<build-time ISO-8601>"
  }
}
```

**`~/.claude/plugins/installed_plugins.json`** (v2 format) — one entry per enabled plugin. All `<...>` values are computed by the staging script at build time, not hardcoded:
```json
{
  "version": 2,
  "plugins": {
    "audit-context-building@trailofbits": [{
      "scope": "user",
      "installPath": "/home/analyst/.claude/plugins/cache/trailofbits/audit-context-building/<version>",
      "version": "<read from .claude-plugin/plugin.json>",
      "installedAt": "<build-time ISO-8601>",
      "lastUpdated": "<build-time ISO-8601>",
      "gitCommitSha": "<marketplace clone HEAD SHA>"
    }],
    ...
  }
}
```

**`~/.claude/plugins/cache/trailofbits/<plugin>/<version>/`** — populated by copying the corresponding `/home/analyst/.claude/plugins/marketplaces/trailofbits/plugins/<plugin>/` tree.

This format is empirically verified against an existing working install.

### Curated default plugin set

| Plugin | Why it's enabled |
|---|---|
| `audit-context-building` | Deep architectural context before bug-hunting |
| `static-analysis` | Wraps CodeQL + Semgrep + SARIF — the umbrella code-review plugin |
| `insecure-defaults` | Hardcoded creds, weak auth, permissive config |
| `sharp-edges` | Footgun APIs and dangerous defaults |
| `variant-analysis` | Find similar bugs across the codebase after one is found |
| `fp-check` | False-positive verification with mandatory gate review |
| `supply-chain-risk-auditor` | Dependency risk scoring |
| `differential-review` | Git-diff-based review (PRs, commits) |
| `entry-point-analyzer` | Attack-surface mapping |
| `testing-handbook-skills` | ToB AppSec testing handbook content |
| `semgrep-rule-creator` | Custom rule authoring during the engagement |

The other ~30 marketplace plugins remain available — analyst can `/plugin install <name>@trailofbits` mid-session.

### User and filesystem layout

- Non-root user `analyst`, UID 1000
- `WORKDIR /workspace`
- `ENTRYPOINT ["/bin/bash"]` — interactive shell; analyst runs tools manually
- `PATH` includes `/opt/codeql:/home/analyst/.local/bin` (pipx) for direct invocation

## Build flow

Logical phases inside the Dockerfile:

1. `FROM ubuntu:24.04`
2. `apt-get install` system dependencies
3. Install Claude Code via npm (pinned version)
4. Install Semgrep via pipx (pinned version)
5. Install CodeQL CLI (pinned release, x86_64 Linux zip → `/opt/codeql`)
6. Clone third-party Semgrep rulesets to `/opt/rulesets/` (with correct branch flags for Decurity)
7. Clone ToB marketplace to `/opt/trailofbits-skills/` (reference copy, pinned commit)
8. Create `analyst` user, switch to it
9. Pre-cache CodeQL query packs via `codeql pack download …` as `analyst`
10. Clone ToB marketplace into `~/.claude/plugins/marketplaces/trailofbits/`
11. Run a build-time staging script (Python or shell) that:
    - For each plugin in the curated set: copies its tree into `~/.claude/plugins/cache/trailofbits/<plugin>/<version>/`
    - Writes `settings.json`, `known_marketplaces.json`, `installed_plugins.json` with computed values
12. Set `ENV SEMGREP_SEND_METRICS=off` and other env
13. `WORKDIR /workspace`, `ENTRYPOINT ["/bin/bash"]`

## Runtime flow

### Invocation

```bash
docker run --rm -it \
  -v "$(pwd)/code":/workspace/code:ro \
  -v "$(pwd)/output":/workspace/output \
  claudecode-reviewer:latest
```

- Per-engagement host directory has `code/` (client source, read-only mount) and `output/` (reports, scan results, CodeQL DBs — writable mount)
- `--rm` destroys container on exit; `~/.claude/.credentials.json` and any in-session history vanish
- `output/` survives because it's a bind mount to the host filesystem

### Auth

1. Analyst types `claude` (or `claude /login`)
2. Claude Code's OAuth device flow prints a URL and a short code
3. Analyst opens URL in host browser → TrustedSec Teams SSO
4. Browser displays a code → analyst pastes it into the container terminal
5. Token saved to `/home/analyst/.claude/.credentials.json` for the life of the container

Device flow works inside Docker without port forwarding because there's no localhost callback — just URL + code paste.

### Output / report persistence

All reports must be written under `/workspace/output/` to survive container exit. Conventions for analysts:
- `/workspace/output/reports/` — narrative findings (Markdown)
- `/workspace/output/scans/semgrep/` — Semgrep JSON/SARIF
- `/workspace/output/scans/codeql/` — CodeQL SARIF
- `/workspace/output/codeql-dbs/` — CodeQL databases (1–5 GB each, can be deleted post-engagement)

When the engagement is done, zip up `output/` and ship to the client.

## Tradeoffs / sharp edges

| Concern | Trade-off | Mitigation |
|---|---|---|
| Image size ~5–7 GB | JDK + Go + CodeQL + cached query packs are bulky | Accept; this is a heavy review tool |
| Pre-staged plugin format could drift | Claude Code internal formats may change | Pin Claude Code version; document rebuild signal |
| Plugins frozen at image build | Mid-engagement ToB plugin updates require image rebuild | Acceptable trade for per-engagement reproducibility |
| `amd64` only (no native arm64) | CodeQL CLI ships no Linux arm64 binary; on Apple Silicon hosts the image runs via Rosetta 2 with ~1.5–2× CPU-bound slowdown | Accept; revisit if GitHub publishes arm64 CodeQL |
| Re-auth every session | OAuth dance per launch | Explicit user requirement; device flow keeps it short |
| `~/.claude/` ephemeral | History/projects gone on `--rm` | That's the security property |
| Decurity branch | `master`, not `main` | Use `git clone -b master --depth 1 …` |
| `0xdea` rules path | Rules under `rules/` subdir | Document `--config /opt/rulesets/dea-rules/rules` |
| Smart-contract Pro rules | Some require `--pro` | Document; non-Pro users skip those rules silently |
| Workspace UID mismatch | Host UID vs container UID 1000 | Docker Desktop on Mac transparently bridges; flag if it bites in practice |
| CodeQL DB size | 1–5 GB per DB; can fill disk | Document; clean `output/codeql-dbs/` between engagements |

## Open questions / to verify during implementation

- **Plugin staging fidelity:** the empirically observed format of `installed_plugins.json` and `known_marketplaces.json` is documented above, but the staging script needs to be tested end-to-end (write the files → launch `claude` → verify `/plugin list` shows the curated plugins as enabled, no errors). If pre-staging proves fragile, fall back to the `--plugin-dir` approach (wrapper script invokes `claude --plugin-dir /opt/trailofbits-skills/plugins/<each>`).
- **Specific pinned versions:** Claude Code, Semgrep, and CodeQL versions to pin will be picked at implementation time based on the latest stable releases; the Dockerfile will use build args so they can be bumped without rewriting the file.
- **CodeQL pack download cost:** ~1–3 GB total. Needs to happen during build; means longer build but faster scans.

## Out of scope (future work)

- Native `linux/arm64` support (blocked on upstream CodeQL arm64 binaries)
- Pre-built CodeQL databases for common open-source dependencies
- Additional language coverage (Swift, Kotlin via CodeQL community packs)
- A wrapper script (`review.sh`) that automates common workflows (e.g., "scan all + summary report")
- Image distribution (private registry vs build-from-source)
- CI/CD integration (this is an interactive tool first; CI is a separate problem)

## Repository layout (target)

```
claudeCodeReviewer/
├── Dockerfile
├── docs/
│   └── superpowers/
│       └── specs/
│           └── 2026-04-28-claudecode-reviewer-image-design.md   ← this doc
├── scripts/
│   └── stage-plugins.py      (runs at build to pre-stage ToB plugins; Python for JSON + version reads)
└── README.md                 (build/run instructions for analysts)
```
