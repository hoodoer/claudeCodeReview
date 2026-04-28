# claudeCodeReviewer

Containerized code-review environment bundling Claude Code, Semgrep, CodeQL, and the Trail of Bits Claude Code plugin marketplace. Designed for one-shot client engagements: re-authenticate per session, no credentials persist.

## Requirements

- Apple Silicon Mac (image is `linux/amd64` — runs via Rosetta 2 emulation; native Linux arm64 isn't viable because GitHub does not publish a Linux arm64 CodeQL CLI binary)
- Docker daemon: Docker Desktop **or** Colima (verified working on both; Colima with macOS Virtualization.Framework + Rosetta enabled is the tested path)
- Anthropic Claude Code account (Teams or Pro/Max — uses OAuth device flow)

### Colima users — host path note

Colima only mounts `$HOME` from your Mac into the VM by default. Engagement directories you bind-mount into the container must live **under your home directory** (e.g. `~/engagements/<client>/`). Mounting from `/tmp` or other paths outside `$HOME` will produce empty mount points inside the container.

If you need other paths, add them to your Colima profile (`colima start --mount '/path:w'`) before launching the daemon.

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

`cd` into the directory holding the client source code (must live somewhere under `~/`) and launch the container:

```bash
cd ~/path/to/client-source
docker run --rm -it -v "$(pwd)":/workspace claudecode-reviewer:latest
```

You'll land in a bash shell at `/workspace` as the `analyst` user. The host directory is bind-mounted, so anything Claude/Semgrep/CodeQL writes under `/workspace` persists on the host after `--rm`.

> Don't add `--platform linux/amd64` to the `run` command. The image is already built for amd64 and Rosetta runs it transparently; specifying `--platform` at run time can confuse Docker into thinking the local image needs to be re-pulled from a registry.

By convention, write all output to `/workspace/tobAnalysisOutput/` so it stays separated from the client source tree:

| Path inside container | What it's for |
|---|---|
| `/workspace/tobAnalysisOutput/reports/` | Narrative findings (Markdown) |
| `/workspace/tobAnalysisOutput/scans/semgrep/` | Semgrep JSON/SARIF |
| `/workspace/tobAnalysisOutput/scans/codeql/` | CodeQL SARIF |
| `/workspace/tobAnalysisOutput/codeql-dbs/` | CodeQL databases (1–5 GB each — delete after engagement) |

When the engagement is done, zip up `tobAnalysisOutput/` and ship.

> **Heads up — bypassPermissions is baked in.** The image starts Claude Code in `bypassPermissions` mode (no permission prompts), which means Claude can write/edit/delete files anywhere under `/workspace`, including the source. That's deliberate for productivity in an ephemeral container, but if you want stronger isolation (Claude can't touch the source at all), use the **strict-mount alternative** below instead.

## Per-session workflow

Every container is fresh, so each launch needs the same three setup steps before you give Claude an audit task:

1. **Start Claude Code:** at the bash prompt, run
   ```
   claude
   ```
2. **Authenticate (`/login`):** Claude prints a URL and a short verification code. Open the URL in your host browser, sign in via Teams SSO, then paste the code back into the container terminal. Credentials live in `~/.claude/.credentials.json` for the life of the container only; `--rm` discards them on exit.
3. **Set max thinking effort:** at the Claude prompt, run
   ```
   /effort high
   ```
   (or use `/model` and pick the highest-tier setting available in your version — the syntax has shifted slightly across releases). This dramatically improves quality on the audit-context-building, fp-check, and variant-analysis phases. The mechanical scan steps don't really benefit from extra thinking, but the synthesis steps do.
4. **Confirm plugins are active** *(optional but reassuring)*: `/plugin list`. You should see the 11 Trail of Bits plugins listed as enabled.
5. **Hand Claude the audit prompt** (see [Example audit prompt](#example-audit-prompt) below). Paste it into the Claude prompt and let it run.

### Example audit prompt

A prompt that triggers the full Trail of Bits review workflow on the source mounted at `/workspace`. Tweak the language/framework specifics for your engagement. This version is written for a Java/Spring Boot project (e.g. WebGoat):

````
This is a security audit of the source mounted at /workspace.
Run the full Trail of Bits code review workflow and write all output
under /workspace/tobAnalysisOutput/.

Phase 1 — Architecture & attack surface (no automated tools yet):
- Use the audit-context-building plugin to map the codebase: framework
  usage, authentication, session handling, persistence, HTTP entry
  points, trust boundaries, untrusted input sources. Save a written
  context summary to tobAnalysisOutput/01-architecture.md.
- Use entry-point-analyzer to enumerate HTTP endpoints, MVC controllers,
  and any deserialization/reflection paths. Save to
  tobAnalysisOutput/02-attack-surface.md.

Phase 2 — Automated static analysis (use the static-analysis plugin to
orchestrate both):
- For Java projects, build first so CodeQL can extract:
  `cd /workspace && mvn -DskipTests compile`. Fall back to
  `--build-mode=none` if the build won't run.
- CodeQL: build a database into tobAnalysisOutput/codeql-dbs/<name>-db,
  then analyze with the appropriate language pack
  (codeql/java-queries, codeql/javascript-queries, codeql/python-queries,
  etc.) plus security-and-quality + security-experimental suites if
  available. SARIF output to tobAnalysisOutput/scans/codeql/.
- Semgrep: run the bundled trailofbits and 0xdea rulesets plus the
  registry's p/<lang> and p/owasp-top-ten. SARIF output to
  tobAnalysisOutput/scans/semgrep/.

Phase 3 — Triage and verification:
- For every distinct finding (or finding cluster), use fp-check to
  verify it's a true positive: trace data flow source → sink, prove
  attacker control, build a pseudocode PoC, and run the 6-gate review.
  Document each verdict with evidence.
- Use variant-analysis on confirmed true positives to find similar bug
  patterns elsewhere in the codebase.
- Use insecure-defaults and sharp-edges for config-level and API-misuse
  issues that the dataflow tools wouldn't catch.

Phase 4 — Final report:
- Consolidate everything into tobAnalysisOutput/findings.md, organized
  by severity (Critical / High / Medium / Low / Informational). Each
  finding needs: title, severity rationale, location (file:line), root
  cause, exploitation scenario, recommended fix, and a reference to
  the underlying tool finding (CodeQL rule ID or Semgrep rule path).
- Add a "what we looked at and didn't find" section so the client
  knows the negative space.
- Add a tooling appendix with the exact commands run.

Be thorough. This is a real audit; take as many turns as you need.
fp-check is critical for filtering noise from automated tools.
````

Variations:
- **Lighter pass** (just run scans, no audit-context or fp-check): drop Phase 1 and Phase 3.
- **Diff-only review** (review a commit/PR rather than full source): replace Phase 1's wording with `differential-review` plugin and have Claude target the relevant `git` range.

## Strict-mount alternative (read-only source)

If you want Claude/tools to be unable to modify the client source at all (e.g. pristine engagement requirements), set up a per-engagement parent dir with two subdirs and use a split mount:

```bash
mkdir -p ~/engagements/<client>/code ~/engagements/<client>/output
# Copy or sync the client source into ~/engagements/<client>/code/
cd ~/engagements/<client>
docker run --rm -it \
  -v "$(pwd)/code":/workspace/code:ro \
  -v "$(pwd)/output":/workspace/output \
  claudecode-reviewer:latest
```

In this mode, source is at `/workspace/code/` (read-only) and you write all output to `/workspace/output/`.

## Common scan invocations

### Semgrep with bundled rulesets

```bash
# Trail of Bits rules (also available via registry as p/trailofbits)
semgrep --config /opt/rulesets/tob-rules /workspace

# 0xdea rules (C/C++ focused)
semgrep --config /opt/rulesets/dea-rules/rules /workspace

# Decurity smart-contract rules (Solidity/Solana/Cairo; some need --pro)
semgrep --config /opt/rulesets/decurity-rules/solidity/security /workspace

# Output SARIF for tooling
semgrep --sarif --output=/workspace/tobAnalysisOutput/scans/semgrep/findings.sarif \
        --config /opt/rulesets/tob-rules /workspace
```

### CodeQL — build a database, then run query packs

```bash
# Python example
codeql database create /workspace/tobAnalysisOutput/codeql-dbs/python-db \
  --language=python --source-root=/workspace

codeql database analyze /workspace/tobAnalysisOutput/codeql-dbs/python-db \
  --format=sarif-latest \
  --output=/workspace/tobAnalysisOutput/scans/codeql/python.sarif \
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
- **Mount appears empty inside container**: Colima only mounts `$HOME` by default. Move your engagement dir under `~/` and re-run, or extend Colima's mount config.
- **`semgrep` command behaves oddly**: the image patches a known issue in Semgrep 1.161.0 where the `semgrep` wrapper mis-routes args to `semgrep-core` directly. The fix replaces `~/.local/bin/semgrep` with a shell wrapper that calls `pysemgrep`. If you reinstall Semgrep inside the container, re-apply the wrapper or use `pysemgrep` directly.

## Updating

To pull newer versions of any tool, rebuild with the new build args. Pinning is reproducibility, not a moat — bump versions when you want.
