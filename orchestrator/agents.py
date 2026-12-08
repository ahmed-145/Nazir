"""
Nazir subagent orchestration layer — Phase 8.

Four specialized roles:
  planner  — Claude -p: breaks task into steps + acceptance criteria
  coder    — Gemini CLI: writes the code (1M context, @dir/ ingestion)
  tester   — runs test suite, feeds stderr back to coder on failure
  reviewer — Claude -p: reviews diff, returns APPROVED or REVISION_NEEDED

Pipeline:
  plan → pre-flight → [code → test]* → review → commit
              ↑____________|
           (on failure, up to max_iterations)

Dependency injection: pass custom agent classes to SubagentOrchestrator
for testing without external calls (no mocks library needed).
"""
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

PROJECT_ROOT = Path(os.environ.get(
    "NAZIR_PROJECT_ROOT",
    Path(__file__).parent.parent
)).resolve()
sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_TEST_COMMAND = os.environ.get(
    "NAZIR_TEST_COMMAND",
    shlex.join([sys.executable, str(PROJECT_ROOT / "test_all_phases.py")]),
)
DEFAULT_MAX_ITERATIONS = 3
_claude_sessions: ContextVar[set[str] | None] = ContextVar("claude_sessions", default=None)


# ── Result types ──────────────────────────────────────────────────────────────

@dataclass
class AgentResult:
    role: str
    success: bool
    output: str
    data: dict = field(default_factory=dict)
    tokens_used: int = 0
    error: str = ""
    duration_s: float = 0.0


@dataclass
class PipelineResult:
    success: bool
    task: str
    plan: AgentResult | None = None
    iterations: list = field(default_factory=list)   # list of (code, test) pairs
    review: AgentResult | None = None
    committed: bool = False
    commit_hash: str = ""
    failure_reason: str = ""
    total_duration_s: float = 0.0
    dollars_saved: float = 0.0
    status: str = "failed"
    preflight: AgentResult | None = None


class AgentError(Exception):
    """Raised when an agent call fails unrecoverably."""


# ── Shared utilities ──────────────────────────────────────────────────────────

def _extract_json(text: str) -> dict:
    """
    Extract a JSON object from text that may be wrapped in markdown fences.
    Returns {} if no valid JSON found.
    """
    # Try ```json ... ``` or ``` ... ```
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    # Try bare outermost JSON object
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    return {}


def _run_claude(prompt: str, timeout: int = 120) -> str:
    """
    Call claude -p headlessly. Returns stdout text.
    Raises AgentError on CLI or authentication failure.
    """
    command = ["claude", "--dangerously-skip-permissions", "-p", prompt]
    sessions = _claude_sessions.get()
    if sessions is not None:
        session_id = str(uuid4())
        sessions.add(session_id)
        command.extend(["--session-id", session_id])
    result = subprocess.run(
        command,
        capture_output=True, text=True, timeout=timeout,
        cwd=str(PROJECT_ROOT), stdin=subprocess.DEVNULL,
    )
    out = result.stdout.strip()
    if result.returncode != 0:
        raise AgentError(
            f"claude -p exited {result.returncode}: {result.stderr[:300]}"
        )
    if re.search(
        r"(?im)^\s*(?:error:\s*)?(?:not logged in|invalid api key|authentication (?:error|failed)"
        r"|please run /login|failed to authenticate|API Error: 401)",
        out + "\n" + result.stderr,
    ):
        raise AgentError("Claude authentication failed")
    return out


def _git_diff_staged(env=None) -> str:
    return subprocess.check_output(
        ["git", "diff", "--cached", "--binary", "--full-index", "--no-ext-diff", "--no-textconv"],
        cwd=PROJECT_ROOT, env=env, text=True, errors="replace",
    )


def _git_diff_head() -> str:
    """Preview exactly what git add -A would stage, including new files."""
    index = subprocess.check_output(
        ["git", "rev-parse", "--git-path", "index"], cwd=PROJECT_ROOT, text=True,
    ).rstrip("\n")
    with tempfile.TemporaryDirectory() as scratch:
        preview = Path(scratch) / "index"
        source = PROJECT_ROOT / index
        if source.exists():
            shutil.copyfile(source, preview)
        env = {**os.environ, "GIT_INDEX_FILE": str(preview)}
        subprocess.run(["git", "add", "-A"], cwd=PROJECT_ROOT, env=env,
                       check=True, capture_output=True)
        return _git_diff_staged(env)


# ── Agent roles ───────────────────────────────────────────────────────────────

class PlannerAgent:
    """
    Claude-driven planner. Breaks a task into ordered steps with
    acceptance criteria and a list of files likely to be modified.
    """

    SYSTEM = (
        "You are the Nazir planner agent. Your job is to break a software task "
        "into clear, ordered implementation steps with acceptance criteria. "
        "Always respond with ONLY a JSON object — no prose, no markdown fences.\n\n"
        "Schema:\n"
        '{"steps": ["step 1", ...], '
        '"acceptance_criteria": ["criterion 1", ...], '
        '"files_to_modify": ["relative/path", ...], '
        '"estimated_complexity": "low|medium|high"}'
    )

    def run(self, task: str, context: dict | None = None) -> AgentResult:
        t0 = time.time()
        prompt = f"{self.SYSTEM}\n\nTask: {task}"
        try:
            raw = _run_claude(prompt, timeout=90)
        except (AgentError, OSError, subprocess.TimeoutExpired) as e:
            return AgentResult("planner", False, "", {}, 0, str(e),
                               time.time() - t0)

        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        valid = (
            isinstance(data, dict)
            and bool(data.get("steps"))
            and all(isinstance(data.get(key), list)
                    and all(isinstance(item, str) and item.strip() for item in data[key])
                    for key in ("steps", "acceptance_criteria", "files_to_modify"))
            and data.get("estimated_complexity") in ("low", "medium", "high")
        )
        if not valid:
            return AgentResult("planner", False, raw, error="Invalid planner JSON or schema")
        return AgentResult(
            "planner", True, raw, data,
            len(raw) // 4, "", time.time() - t0
        )


class CoderAgent:
    """
    Gemini CLI-driven coder. Uses run_gemini() with session tracking
    so follow-up iterations (on test failure) resume in the same session.
    """

    def run(self, task: str, context: dict | None = None) -> AgentResult:
        from orchestrator.gemini_runner import run_gemini_with_usage
        context = context or {}
        t0 = time.time()

        plan   = context.get("plan", {})
        feedback = context.get("test_feedback", "")
        iteration = context.get("iteration", 0)

        steps_text = "\n".join(
            f"  {i+1}. {s}" for i, s in enumerate(plan.get("steps", []))
        )
        files_text = ", ".join(plan.get("files_to_modify", [])) or "(determine from context)"

        prompt_parts = [
            f"Task: {task}",
            "",
            "Implementation plan:",
            steps_text or "  (no plan provided — use your best judgment)",
            "",
            f"Files likely to need changes: {files_text}",
            "",
            "Implement the required changes. Write complete, working code.",
            "Use @" + str(PROJECT_ROOT) + "/ to read files as needed.",
            "Make only the changes required by the task. Do not refactor unrelated code.",
        ]
        if feedback:
            prompt_parts += [
                "",
                ("Acceptance test failed before coding." if iteration == 0
                 else f"Previous test run failed (iteration {iteration})."),
                "Fix these failures:",
                feedback[:2000],
            ]

        prompt = "\n".join(prompt_parts)
        task_key = f"coder-{task[:40].replace(' ', '-')}"

        try:
            response, tokens, dollars = run_gemini_with_usage(
                prompt, task_name=task_key, pipeline_id=context.get("pipeline_id"),
            )
            return AgentResult(
                "coder", True, response, {"dollars_saved": dollars},
                tokens, "", time.time() - t0
            )
        except Exception as e:
            return AgentResult("coder", False, "", {}, 0, str(e), time.time() - t0)


class TesterAgent:
    """
    Runs the project test suite and reports pass/fail + stderr for feedback.
    """

    def __init__(self, test_command: str | None = None):
        self.test_command = DEFAULT_TEST_COMMAND if test_command is None else test_command

    def run(self, task: str, context: dict | None = None) -> AgentResult:
        t0 = time.time()
        if not self.test_command.strip():
            return AgentResult("tester", False, "", error="No test command configured")
        try:
            result = subprocess.run(
                self.test_command,
                shell=True, capture_output=True, text=True,
                timeout=300, cwd=str(PROJECT_ROOT),
            )
            passed = result.returncode == 0
            output = result.stdout + result.stderr
            unavailable = result.returncode < 0 or result.returncode in (126, 127)
            if context and context.get("preflight") and result.returncode in (2, 3, 4, 5):
                # Pytest reserves these codes for interruption, errors or no collected tests.
                argv = shlex.split(self.test_command)
                executable = Path(argv[0]).name
                is_pytest = executable == "pytest" or (
                    executable.startswith("python")
                    and (argv[1:3] == ["-m", "pytest"]
                         or len(argv) > 1 and Path(argv[1]).name == "test_all_phases.py")
                )
                unavailable = unavailable or is_pytest

            # Extract failure summary (lines with FAIL keyword)
            fail_lines = [
                line for line in output.splitlines()
                if re.search(r"\bFAIL\b", line, re.IGNORECASE)
            ]
            feedback = "\n".join(fail_lines[:20]) if fail_lines else output[-1000:]

            return AgentResult(
                "tester", passed, output,
                {"passed": passed, "feedback": feedback,
                 "returncode": result.returncode, "stderr": result.stderr, "unavailable": unavailable},
                0, "" if passed else feedback, time.time() - t0
            )
        except subprocess.TimeoutExpired:
            return AgentResult(
                "tester", False, "", {}, 0, "test suite timed out (300s)",
                time.time() - t0
            )
        except Exception as e:
            return AgentResult("tester", False, "", {}, 0, str(e), time.time() - t0)


class ReviewerAgent:
    """
    Claude-driven reviewer. Receives the task description + git diff,
    returns APPROVED or REVISION_NEEDED with feedback.
    """

    SYSTEM = (
        "You are the Nazir reviewer agent. Review a git diff for correctness. "
        "Check: does it implement the task? any obvious bugs? any unintended changes?\n\n"
        "Respond with ONLY a JSON object:\n"
        '{"decision": "APPROVED" | "REVISION_NEEDED", '
        '"feedback": "one paragraph", '
        '"issues": ["issue 1", ...]}'
    )

    def run(self, task: str, context: dict | None = None) -> AgentResult:
        context = context or {}
        t0 = time.time()

        try:
            diff = context["diff"] if "diff" in context else _git_diff_head()
        except (OSError, subprocess.CalledProcessError) as exc:
            return AgentResult("reviewer", False, "", error=f"Cannot collect diff: {exc}")

        reason = ""
        if not diff.strip():
            reason = "No changes to review"
        elif len(diff.encode()) > 100_000:
            reason = "Diff exceeds the review prompt limit. Split the change for review."
        if reason:
            data: dict = {"decision": "REVISION_NEEDED", "feedback": reason, "issues": [reason]}
            return AgentResult("reviewer", False, "", data, error=reason)

        prompt = f"{self.SYSTEM}\n\nTask implemented: {task}\n\nGit diff:\n{diff}"

        try:
            raw = _run_claude(prompt, timeout=90)
        except (AgentError, OSError, subprocess.TimeoutExpired) as e:
            return AgentResult("reviewer", False, "", {}, 0, str(e), time.time() - t0)

        data = _extract_json(raw)
        approved = data.get("decision") == "APPROVED"
        return AgentResult(
            "reviewer", approved, raw, data,
            len(raw) // 4, "" if approved else data.get("feedback", ""),
            time.time() - t0
        )


# ── Orchestrator ──────────────────────────────────────────────────────────────

class SubagentOrchestrator:
    """
    Runs the full plan → pre-flight → [code → test]* → review → commit pipeline.

    Dependency injection: pass custom agent classes for testing.
    """

    def __init__(
        self,
        planner_cls: type | None = None,
        coder_cls: type | None = None,
        tester_cls: type | None = None,
        reviewer_cls: type | None = None,
        test_command: str | None = None,
    ):
        self.planner_cls  = planner_cls  or PlannerAgent
        self.coder_cls    = coder_cls    or CoderAgent
        self.tester_cls   = tester_cls   or TesterAgent
        self.reviewer_cls = reviewer_cls or ReviewerAgent
        self.test_command = test_command

    def _make_tester(self) -> TesterAgent:
        # Always pass test_command via constructor so subclasses can record it
        return self.tester_cls(test_command=self.test_command)

    def run_pipeline(
        self,
        task: str,
        dry_run: bool = False,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
    ) -> PipelineResult:
        """
        Execute the full subagent pipeline.

        dry_run=True: runs planning, pre-flight, coding, testing and review, then skips the commit.
        Returns PipelineResult describing what happened at each stage.
        """
        from orchestrator.claude_usage import DEFAULT_PROJECTS, usage_for_window
        from orchestrator.metrics import attach_claude_usage

        pipeline_id = str(uuid4())
        started = datetime.now(timezone.utc)
        sessions: set[str] = set()
        token = _claude_sessions.set(sessions)
        try:
            return self._execute_pipeline(task, dry_run, max_iterations, pipeline_id)
        finally:
            _claude_sessions.reset(token)
            try:
                projects = Path(os.environ.get("NAZIR_CLAUDE_PROJECTS", DEFAULT_PROJECTS)).expanduser()
                usage = usage_for_window(started, datetime.now(timezone.utc), sessions, projects)
                if usage is not None:
                    attach_claude_usage(pipeline_id, usage)
            except (OSError, sqlite3.Error) as exc:
                logging.getLogger(__name__).warning("Could not record Claude usage: %s", exc)

    def _execute_pipeline(
        self, task: str, dry_run: bool, max_iterations: int, pipeline_id: str,
    ) -> PipelineResult:
        t0 = time.time()
        result = PipelineResult(success=False, task=task)

        # ── 1. Plan ──────────────────────────────────────────────────────────
        planner = self.planner_cls()
        result.plan = planner.run(task)
        if not result.plan.success:
            result.failure_reason = f"planner failed: {result.plan.error}"
            result.total_duration_s = time.time() - t0
            return result

        # ── 2. Code → Test loop ───────────────────────────────────────────────
        tester = self._make_tester()
        command = DEFAULT_TEST_COMMAND if self.test_command is None else self.test_command
        result.preflight = preflight = tester.run(task, context={"preflight": True})
        returncode = preflight.data.get("returncode")
        if preflight.success:
            result.status = "spec_invalid"
            result.failure_reason = f"Acceptance command {command!r} passed before any code change"
        elif returncode is None or returncode < 0 or returncode in (126, 127) or preflight.data.get("unavailable"):
            result.status = "test_unavailable"
            result.failure_reason = f"Cannot run acceptance command {command!r}: {preflight.error}"
        if result.failure_reason:
            result.total_duration_s = time.time() - t0
            return result

        coder = self.coder_cls()
        test_feedback = preflight.data.get("stderr") or preflight.output or preflight.error

        for i in range(max_iterations):
            code_result = coder.run(task, context={
                "plan":          result.plan.data,
                "test_feedback": test_feedback,
                "iteration":     i,
                "pipeline_id":   pipeline_id,
            })
            if i == 0:
                code_result.data["preflight_output"] = preflight.output
            if code_result.success:
                test_result = tester.run(task, context={"iteration": i})
            else:
                test_result = AgentResult("tester", False, "", error="Skipped after coder failure")
            result.iterations.append((code_result, test_result))
            if code_result.success and test_result.success:
                break
            test_feedback = (test_result.data.get("feedback", test_result.error)
                             if code_result.success else code_result.error)
        else:
            stage = "tests" if result.iterations and result.iterations[-1][0].success else "coder"
            result.failure_reason = f"{stage} failed after {len(result.iterations)} iterations: {test_feedback[:200]}"
            result.total_duration_s = time.time() - t0
            return result

        # ── 3. Review ─────────────────────────────────────────────────────────
        reviewer = self.reviewer_cls()
        try:
            reviewed_diff = _git_diff_head()
        except (OSError, subprocess.CalledProcessError) as exc:
            result.failure_reason = f"Cannot collect review diff: {exc}"
            result.total_duration_s = time.time() - t0
            return result
        result.review = reviewer.run(task, context={"diff": reviewed_diff})

        if not result.review.success:
            result.failure_reason = (
                f"review rejected: {result.review.data.get('feedback', result.review.error)[:300]}"
            )
            result.total_duration_s = time.time() - t0
            return result

        # ── 4. Commit ─────────────────────────────────────────────────────────
        if not dry_run:
            try:
                subprocess.run(
                    ["git", "add", "-A"],
                    cwd=str(PROJECT_ROOT), check=True, capture_output=True
                )
                if _git_diff_staged() != reviewed_diff:
                    result.failure_reason = "Staged changes differ from the reviewed diff"
                    result.total_duration_s = time.time() - t0
                    return result
                commit_msg = f"agent: {task[:72]}"
                subprocess.run(
                    ["git", "commit", "-m", commit_msg],
                    cwd=str(PROJECT_ROOT), check=True, capture_output=True
                )
                r = subprocess.run(
                    ["git", "rev-parse", "--short", "HEAD"],
                    cwd=str(PROJECT_ROOT), capture_output=True, text=True
                )
                result.commit_hash = r.stdout.strip()
                result.committed = True
            except subprocess.CalledProcessError as e:
                result.failure_reason = f"git commit failed: {(e.stderr or b'').decode(errors='replace')[:200]}"
                result.total_duration_s = time.time() - t0
                return result
        else:
            result.committed = False  # dry run: review passed, commit skipped

        # Sum dollars saved from coder delegations
        result.dollars_saved = sum(
            cr.data.get("dollars_saved", 0.0)
            for cr, _ in result.iterations
        )

        result.success = True
        result.status = "success"
        result.total_duration_s = time.time() - t0
        return result


# ── Convenience helpers (for MCP tools + CLI) ─────────────────────────────────

def run_agent(role: str, task: str, context: dict | None = None) -> AgentResult:
    """
    Run a single named agent role.
    role: "planner" | "coder" | "tester" | "reviewer"
    """
    agents: dict[str, type[PlannerAgent | CoderAgent | TesterAgent | ReviewerAgent]] = {
        "planner":  PlannerAgent,
        "coder":    CoderAgent,
        "tester":   TesterAgent,
        "reviewer": ReviewerAgent,
    }
    if role not in agents:
        raise AgentError(f"Unknown role '{role}'. Valid: {list(agents)}")
    return agents[role]().run(task, context or {})


def pipeline_summary(result: PipelineResult) -> str:
    """Human-readable summary of a PipelineResult."""
    status = "✓ SUCCESS" if result.success else "✗ FAILED"
    lines = [
        f"Pipeline {status}: {result.task[:60]}",
        f"  Duration: {result.total_duration_s:.1f}s",
        f"  Iterations: {len(result.iterations)}",
    ]
    if result.preflight is not None:
        outcome = {
            "spec_invalid": "passed before coding",
            "test_unavailable": "could not run",
        }.get(result.status, "failed before coding as expected")
        lines.append(f"  Pre-flight: {outcome}")
        if result.preflight.output.strip():
            lines.append(f"  Pre-flight output: {result.preflight.output.strip()[-1000:]}")
    if result.plan:
        steps = result.plan.data.get("steps", [])
        lines.append(f"  Plan: {len(steps)} steps")
    for i, (cr, tr) in enumerate(result.iterations):
        t = "✓" if tr.success else "✗"
        lines.append(f"  Iteration {i+1}: coder={cr.success} tester={t}")
    if result.review:
        decision = result.review.data.get("decision", "?")
        lines.append(f"  Review: {decision}")
    if result.committed:
        lines.append(f"  Committed: {result.commit_hash}")
    if not result.success:
        lines.append(f"  Reason: {result.failure_reason}")
    if result.dollars_saved:
        lines.append(f"  Estimated avoided Claude cost: ${result.dollars_saved:.4f}")
    return "\n".join(lines)
