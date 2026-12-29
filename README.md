# Nazir

[![CI](https://github.com/ahmed-145/Nazir/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ahmed-145/Nazir/actions/workflows/ci.yml) [![License on main](https://img.shields.io/badge/license%20on%20main-AGPL--3.0-blue)](https://github.com/ahmed-145/Nazir/blob/main/LICENSE) [![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](#install-and-verify)

**A Linux-native AI agent platform that uses Claude Code or Codex for planning and review, and Gemini CLI for execution.**

Routes large file analysis and bulk code generation to Gemini's 1M-context window. Nazir measures token usage from both sides of pipeline runs with matching local transcripts.

---

## Results and measurement

Run `python -c 'from orchestrator.metrics import cost_report, format_report; print(format_report(cost_report("all")))'` in the project environment for this checkout’s totals.

Each successful Gemini call contributes one delegation. **Estimated avoided Claude cost** assumes Claude would use the same input and output token counts as Gemini and prices those counts at the configured Claude rates. The estimate excludes Gemini charges and subscriptions. Historical databases can include duplicate coder entries and test traffic.

The report groups pipeline results by brain and divides Gemini tokens by combined Gemini and brain tokens for runs with both measurements. Brain input means all reported input, including cached context. For Claude Code, it sums `input_tokens`, `cache_read_input_tokens`, and `cache_creation_input_tokens` after deduplicating assistant blocks by `message.id`. Codex's `input_tokens` already includes cached input. Nazir uses cumulative transcript deltas within completed turns and establishes a new baseline when counters reset. When required snapshots are missing, usage is unavailable and the run is excluded from the ratio. Historical and standalone Gemini calls remain in the overall Gemini total.

On 8 December 2026, the live pipeline completed **one shipment-aggregation task**, using 240,881 Gemini tokens and 59,768 Codex tokens. The acceptance test passed after the Gemini edit, and Codex approved the diff. A paired Claude-only run on the same task is required to compare token usage or cost against Claude.

At standard API list prices, the recorded token usage would cost **$0.12153**:

| Model | Uncached / cached / output tokens | USD per million, in the same order | Token-cost estimate |
|---|---:|---:|---:|
| GPT-6.2 Sol (Codex planning and review) | 44,099 / 15,360 / 309 | $2.00 / $0.10 / $10.00 | $0.09282 |
| Gemini 3.5 Flash-Lite (Gemini coding) | 56,382 / 181,965 / 2,534 | $0.30 / $0.03 / $2.50 | $0.02871 |

For this one shipment-aggregation task, Gemini accounted for **80.1% of the tokens and 23.6% of the estimated token cost**. Gemini's lower per-token rates explain the gap in this run.

The Gemini output count includes 1,861 thinking tokens. The transcript logged `gemini-2.5-flash`, which Google routes to Gemini 3.5 Flash-Lite at the replacement model's rates. The estimate covers tokens only. Actual charges are unavailable from the run logs, which contain no itemized billing records. [OpenAI pricing](https://developers.openai.com/api/docs/models/gpt-6.2-sol) · [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) · [Gemini routing](https://aistudio.google.com/docs/deprecations#gemini-2.5-flash-deprecated-models)

The **55.8%** verification result comes from a Claude fixture with 24 Gemini tokens and 19 Claude tokens using the same cache-inclusive input definition. The cost report's avoided-Claude figure remains a separate estimate priced at Claude rates.

---

## Architecture

Set `NAZIR_BRAIN=claude` (the default) or `NAZIR_BRAIN=codex` in `.env`. An exported value takes precedence. The selected CLI handles planning and review. Each CLI needs its own sign-in and local session logs. Claude transcripts default to `~/.claude/projects` and can be redirected with `NAZIR_CLAUDE_PROJECTS`. Codex transcripts live under `$CODEX_HOME/sessions`, defaulting to `~/.codex/sessions`.

```
You (describe a task)
        ↓
Claude Code or Codex ── BRAIN
  Plans, reasons, reviews, decides.
  Never reads raw codebases itself.
        ↓
  Delegates heavy work via gemini_runner.py
        ↓
Gemini CLI --yolo ── HANDS
  @dir/ file ingestion (1M context)
  Session resume across calls
  Returns condensed summary to the selected brain
        ↓
nazir-tools MCP + DesktopCommanderMCP ── BODY
  Shell, git, search, file ops
  File tools validate requested paths against PROJECT_ROOT
        ↓
Your filesystem
```

Gemini handles bulk analysis and code generation. Nazir records the measured token counts and reports the estimated avoided Claude cost separately.

### Component Map

| Component | Role |
|-----------|------|
| Claude Code CLI or Codex CLI | Pluggable planning and review backend |
| Gemini CLI `--yolo` | Execution backend — 1M context, `@dir/` analysis, session resume |
| DesktopCommanderMCP | Terminal, file ops (stdio, AppArmor hardened) |
| nazir-tools (Python MCP) | 20+ project-specific tools, path-validated |
| `orchestrator/agents.py` | 4-role subagent pipeline: planner→coder→tester→reviewer |
| `orchestrator/metrics.py` | SQLite metrics engine — measured tokens and estimated avoided Claude cost |
| `dashboard/` | Textual TUI — live token meter, estimated avoided cost, task history |
| Heartbeat daemon | Detects stalled agent, stashes work, triggers recovery |
| systemd `--user` services | Persistence across restarts, survives logout |
| Context hooks | PreCompact + Stop → `wrapup.py` — amnesia structurally solved |

---

## Dashboard

![Nazir terminal dashboard in an idle session with no task history or active sessions](docs/dashboard.svg)

The terminal dashboard shows the active task, model token usage, delegation ratio, estimated avoided Claude cost, heartbeat, and recent sessions.

Run: `python3 dashboard/app.py`
Export snapshot: `python3 dashboard/app.py --export-html`

---

## Subagent Pipeline

```
plan → pre-flight → [code → test]* → review → commit
              ↑____________|
           (on failure, max 3 iterations)
```

Set `NAZIR_TEST_COMMAND` in the pipeline process environment to use a task-specific acceptance command. A command that passes before coding returns `spec_invalid`. A command the Tester cannot run returns `test_unavailable`.

| Agent | Engine | Responsibility |
|-------|--------|----------------|
| Planner | Selected brain | Breaks task into steps with acceptance criteria |
| Coder | Gemini CLI | Writes the code (bulk generation, 1M context) |
| Tester | subprocess | Runs test suite, feeds failures back to Coder |
| Reviewer | Selected brain | Reviews diff — APPROVED or REVISION_NEEDED |

**Mission 01.** Gemini implemented `dry_run` on its first attempt, but the acceptance test mistook the echoed command text in the dry-run preview for evidence that the command ran. The pipeline stopped after three iterations. A human changed the test to check for a filesystem side effect.

The replay ran both versions of the acceptance check through the new pre-flight using the archived implementations.

| Acceptance check | Archived implementation | Checks passed | Pre-flight | Coder calls |
|---|---|---:|---|---:|
| Reconstructed original | Before `dry_run` (`04cf717`) | 2/7 | Failed | 1 |
| Reconstructed original | With `dry_run` (`7bf6864`) | 6/7 | Failed | 1 |
| Corrected check | With `dry_run` (`7bf6864`) | 7/7 | `spec_invalid` | **0** |

The pre-flight rejects an acceptance check that already passes before coding. The corrected check returned `spec_invalid` because the replay started with `dry_run` already implemented, demonstrating the early exit with zero coder calls. Mission 01 exposed a different failure. Its original check also failed on the correct implementation, so pre-flight would have allowed coding to proceed. The iteration cap stopped the original run after three attempts, and a human fixed the assertion. The replay used a coder probe to count invocations without calling a model. [Mission report](docs/mission-01.md#pre-flight-replay)

---

## Quick Start

### Install and verify

Use Python 3.10+ with venv support and Node.js 20+. On Debian or Ubuntu, install the matching venv package if needed (for example, `python3.10-venv` for Python 3.10). Run these commands from the checkout.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock
python -c 'from mcp_server.server import mcp'

npm install -g @anthropic-ai/claude-code @google/gemini-cli @wonderwhy-er/desktop-commander
claude --version
gemini --version
claude auth login
claude auth status

cp -n .env.example .env
# Set GEMINI_API_KEY in .env before continuing.
set -a
source .env
set +a
# Live auth check. This sends a small prompt to Gemini.
gemini -p 'Reply OK'
export NAZIR_PROJECT_ROOT="$PWD"
claude mcp add nazir-tools -- "$PWD/.venv/bin/python" "$PWD/mcp_server/server.py"
# Install the confined DCM launcher. Generate the profile as your own user.
profile=$(mktemp)
python security/render_dcm_profile.py > "$profile" &&
  sudo install -m 644 "$profile" /etc/apparmor.d/nazir-desktop-cmd &&
  sudo apparmor_parser -r /etc/apparmor.d/nazir-desktop-cmd &&
  sudo install -m 755 security/dcm-node /usr/local/bin/dcm-node
rm -f "$profile"
# If upgrading an existing plain-node registration, run: claude mcp remove desktop-commander
claude mcp add desktop-commander -- /usr/local/bin/dcm-node "$(npm root -g)/@wonderwhy-er/desktop-commander/dist/index.js"
claude mcp list
```

### Install and run the optional user services

Run from the checkout. The units locate the project through a stable link. Keep authentication available to your user account and the Gemini key in the checkout’s `.env`.

```bash
mkdir -p ~/.local/share ~/.config/systemd/user
ln -sT "$PWD" ~/.local/share/nazir
install -m 644 systemd/*.service ~/.config/systemd/user/
systemctl --user import-environment PATH
systemctl --user daemon-reload
systemctl --user enable --now claude-agent.service heartbeat.service
systemctl --user status claude-agent.service heartbeat.service

# Send a task
echo "Your task here" > memory/current_task.md

# Watch it work
tail -f logs/agent.log

# Open dashboard
python3 dashboard/app.py
```

### Test

```bash
python test_all_phases.py              # offline, temporary test state
python test_all_phases.py diagnostics  # local tools and AppArmor
python test_all_phases.py live         # authenticated Gemini call
```

---

## Project Structure

```
Nazir/
  orchestrator/
    gemini_runner.py    ← Gemini CLI subprocess manager (sessions, resume, stats)
    agents.py           ← 4-role subagent pipeline (planner/coder/tester/reviewer)
    metrics.py          ← Token cost engine — SQLite, estimated avoided Claude cost per delegation
    quota_monitor.py    ← Gemini usage monitor
    task_queue.py       ← Task read/write/mark-done

  mcp_server/
    server.py           ← FastMCP server (20+ tools)
    tools/              ← shell, files, git, search, code

  dashboard/
    app.py              ← Textual TUI (2s live refresh)
    data.py             ← Data layer (heartbeat, metrics, tasks)
    export.py           ← HTML + SVG snapshot export
    widgets/            ← StatusBar, TaskPanel, CostPanel, TokenMeter, SessionPanel

  heartbeat/
    daemon.py           ← 5-min stale detection, 3-strike recovery
    rollback.py         ← git stash + RECOVERY MODE task writer
    notify.py           ← GNOME desktop notifications

  memory/
    wrapup.py           ← Checkpoint writer (PreCompact + Stop hook)
    catchup.py          ← Checkpoint restore + session UUID reload
    updater.py          ← CLAUDE.md section updater
    metrics.db          ← Live token/cost SQLite database

  security/
    validate_path.py    ← PROJECT_ROOT enforcement, symlink-safe

  systemd/
    claude-agent.service
    heartbeat.service
    run-claude.sh       ← Task-loop wrapper (not one-shot)

  docs/
    mission-01.md       ← Phase 9 real mission report (honest)

  tests/
    mission_01_test.py  ← Phase 9 acceptance tests

  test_all_phases.py    ← Offline suite, live integration, and machine diagnostics
  probe_phase0_5.py     ← Assumption verifier (re-run when upgrading tools)
  Nazir_PRD_v4.md       ← Product requirements (single source of truth)
```

---

## Build Phases

| Phase | Deliverable | Status |
|-------|-------------|--------|
| 0 | Foundation — repo, Gemini CLI headless confirmed | ✅ |
| 0.5 | Assumption probe — 6 PRD bugs caught before coding | ✅ |
| 1 | DesktopCommanderMCP + AppArmor | ✅ |
| 2 | Python MCP server — 20 tools, path validation, shell allowlist | ✅ |
| 3 | Gemini CLI orchestration — sessions, resume, stats | ✅ |
| 4 | Heartbeat daemon + systemd `--user` services | ✅ |
| 5 | Context management — wrapup/catchup hooks, amnesia solved | ✅ |
| 6 | Metrics engine — SQLite, estimated avoided Claude cost per delegation | ✅ |
| 7 | Observability dashboard — Textual TUI, SVG/HTML export | ✅ |
| 8 | Specialized subagents — 4-role pipeline, DI orchestrator | ✅ |
| 9 | First real mission — pipeline failed after three iterations, test fixed by hand | ✅ |
| 10 | Showcase & polish — README, CI, tests | ✅ |

---

## Why This Exists

Three problems that motivated this:

**1. Bulk analysis consumes context.** Gemini CLI handles large reads with its 1M-token context window. The selected brain handles planning and review.

**2. Context amnesia kills long sessions.** Claude forgets mid-task when the context window fills. Nazir's PreCompact/Stop hooks auto-save checkpoints and restore them on next session — structurally solved, not papered over.

**3. Unattended agents are dangerous without guardrails.** An agent that loops forever, makes wrong writes, or loses its place after a crash is worse than no agent. Nazir has a heartbeat daemon, git-stash rollback, and RECOVERY MODE.

---

## Security

The Python MCP `run_script` tool requires Bubblewrap (`sudo apt install bubblewrap` on Ubuntu) and permission to create Linux namespaces. It runs system Python with the checkout mounted read-only at `/project`, a private `/tmp`, and no host network. Scripts can read files in the checkout, including local configuration. The MCP pytest tool, pipeline test commands, and model CLIs execute with the permissions of their launching user. Run those on trusted code.

See [SECURITY.md](SECURITY.md) for supported versions, private reporting and the limits of these controls. The optional user services run unattended. The Claude launcher skips permission prompts and the Gemini runner uses `--yolo`.

1. `validate_path.py` rejects resolved paths outside the project for callers that use it.
2. The MCP shell tool runs `echo` with arguments or argument-free `pwd` and `ls` without a shell.
3. Desktop Commander is confined when launched through `dcm-node` with its AppArmor profile loaded and enforcing.
4. Gemini command restrictions depend on local policy. This checkout supplies no policy TOML.
5. The Gemini runner requests optional telemetry off. Prompts and selected context still go to Google.
6. `.geminiignore` limits discovery. It does not restrict file access.
7. The heartbeat daemon attempts recovery after stale heartbeats. It cannot detect every loop.
8. Git recovery stashes tracked edits when possible. Untracked files and external effects are outside its scope.
9. Secret scanning requires a separately installed hook. Review staged changes for sensitive data.

---

## What It Can't Do (Honest)

- **GUI automation** — GNOME 42 on Wayland blocks all of it
- **Truly autonomous daemon** — Claude Pro economics require human-in-loop for long runs; daemon mode exists as an optional toggle
- **Self-correct a bad test spec** — The pre-flight stops before coding if the acceptance command already passes. Incorrect tests that fail on the original tree can still require human correction.
- **Container isolation** — planned (podman), deferred — not installed on this machine
- **Remote access** — planned (Tailscale), deferred — not installed on this machine

---

## License

AGPL-3.0 — see [LICENSE](LICENSE).

---

*Pop!_OS 22.04 · GNOME 42 · Claude Code 2.1.157 · Gemini CLI 0.41.2*
