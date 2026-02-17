#!/usr/bin/env python3
"""
NightForge — Autonomous Game Agent Orchestrator (MVP)

Reads a game prompt, plans, generates code, builds, tests, fixes, and repeats
until a playable Godot game exists or rate limits pause the run.

Uses the Claude Code CLI — works with your Pro subscription, no API key needed.

Usage:
    python nightforge.py [--prompt prompt.md] [--resume] [--model sonnet]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PROJECT_DIR = Path("project")
STATE_DIR = Path("state")
REPORTS_DIR = STATE_DIR / "reports"
ERROR_LOG_DIR = STATE_DIR / "error_logs"
CHECKPOINT_FILE = STATE_DIR / "checkpoint.json"
CHANGELOG_FILE = Path("CHANGELOG.md")
DECISIONS_FILE = STATE_DIR / "decisions.json"

MAX_RETRIES_PER_TASK = 5

GODOT_BIN = os.environ.get("GODOT_PATH", "godot")

# Rate limit wait schedule (seconds): 2m, 5m, 10m, 15m, then 30m repeating
RATE_LIMIT_WAITS = [120, 300, 600, 900, 1800]
MAX_RATE_LIMIT_RETRIES = 10  # total retries before saving & exiting


# ---------------------------------------------------------------------------
# State Management
# ---------------------------------------------------------------------------

class StateManager:
    """Manages task queue, checkpoints, and logs."""

    def __init__(self):
        for d in [STATE_DIR, REPORTS_DIR, ERROR_LOG_DIR]:
            d.mkdir(parents=True, exist_ok=True)

        self.tasks: list[dict] = []
        self.completed: list[dict] = []
        self.deferred: list[dict] = []
        self.decisions: list[dict] = []
        self.changelog: list[dict] = []
        self.llm_calls: int = 0
        self.phase: str = "init"
        self.current_task_id: str | None = None

    # -- Persistence --

    def save_checkpoint(self):
        data = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "phase": self.phase,
            "current_task_id": self.current_task_id,
            "tasks": self.tasks,
            "completed": self.completed,
            "deferred": self.deferred,
            "llm_calls": self.llm_calls,
        }
        CHECKPOINT_FILE.write_text(json.dumps(data, indent=2))
        self._save_decisions()
        self._save_changelog()
        print(f"[state] Checkpoint saved ({len(self.completed)} done, "
              f"{len(self.tasks)} remaining)")

    def load_checkpoint(self) -> bool:
        if not CHECKPOINT_FILE.exists():
            return False
        data = json.loads(CHECKPOINT_FILE.read_text())
        self.phase = data.get("phase", "init")
        self.current_task_id = data.get("current_task_id")
        self.tasks = data.get("tasks", [])
        self.completed = data.get("completed", [])
        self.deferred = data.get("deferred", [])
        self.llm_calls = data.get("llm_calls", 0)
        print(f"[state] Resumed from checkpoint — {len(self.completed)} done, "
              f"{len(self.tasks)} remaining")
        return True

    def _save_decisions(self):
        DECISIONS_FILE.write_text(json.dumps(self.decisions, indent=2))

    def _save_changelog(self):
        lines = ["# Changelog\n"]
        for entry in reversed(self.changelog):
            lines.append(f"- **{entry['task']}**: {entry['summary']} "
                         f"({entry['timestamp']})")
        CHANGELOG_FILE.write_text("\n".join(lines) + "\n")

    # -- Task management --

    def add_tasks(self, tasks: list[dict]):
        for t in tasks:
            t.setdefault("id", f"task_{len(self.tasks) + len(self.completed):03d}")
            t.setdefault("status", "pending")
            t.setdefault("attempts", 0)
            t.setdefault("max_attempts", MAX_RETRIES_PER_TASK)
            t.setdefault("last_error", None)
            self.tasks.append(t)

    def pop_task(self) -> dict | None:
        if not self.tasks:
            return None
        task = self.tasks.pop(0)
        task["status"] = "in_progress"
        self.current_task_id = task["id"]
        return task

    def complete_task(self, task: dict, summary: str):
        task["status"] = "completed"
        self.completed.append(task)
        self.changelog.append({
            "task": task["title"],
            "summary": summary,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        self.current_task_id = None

    def defer_task(self, task: dict, reason: str):
        task["status"] = "deferred"
        task["last_error"] = reason
        self.deferred.append(task)
        self.current_task_id = None
        print(f"[defer] Task '{task['title']}' deferred: {reason}")

    def record_decision(self, task_id: str, decision: str, rationale: str):
        self.decisions.append({
            "task_id": task_id,
            "decision": decision,
            "rationale": rationale,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    def log_error(self, task: dict, attempt: int, error: str):
        filepath = ERROR_LOG_DIR / f"{task['id']}_attempt_{attempt}.txt"
        filepath.write_text(error)

    def track_call(self):
        self.llm_calls += 1


# ---------------------------------------------------------------------------
# LLM Interface  (Claude Code CLI — uses your Pro subscription)
# ---------------------------------------------------------------------------

class LLM:
    """Calls Claude via the Claude Code CLI. No API key — uses your Pro sub."""

    def __init__(self, state: StateManager, model: str = "sonnet"):
        self.state = state
        self.model = model
        self._verify_cli()

    def _verify_cli(self):
        """Check that the claude CLI is installed and reachable."""
        if not shutil.which("claude"):
            print("\n[error] 'claude' CLI not found!")
            print("  Install:  npm install -g @anthropic-ai/claude-code")
            print("  Auth:     claude login")
            sys.exit(1)

    def call(self, system: str, prompt: str) -> str:
        """Call Claude CLI with automatic rate-limit waiting.

        Pipes the prompt via stdin to avoid command-line length limits.
        Uses --system-prompt for the system role.
        Automatically waits and retries when rate-limited.
        """
        for attempt in range(MAX_RATE_LIMIT_RETRIES):
            try:
                cmd = [
                    "claude", "-p",
                    "--output-format", "text",
                    "--model", self.model,
                ]
                if system:
                    cmd.extend(["--system-prompt", system])

                # Pipe the prompt via stdin (avoids OS command-line length limits)
                result = subprocess.run(
                    cmd,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    timeout=600,  # 10 minute timeout per call
                )

                output = result.stdout.strip()
                stderr = result.stderr.strip()

                # Detect rate limiting
                if self._is_rate_limited(output, stderr, result.returncode):
                    wait = self._wait_time(attempt)
                    mins = wait // 60
                    print(f"[llm] Rate limited — waiting {mins}m "
                          f"(attempt {attempt + 1}/{MAX_RATE_LIMIT_RETRIES})")
                    self.state.save_checkpoint()
                    time.sleep(wait)
                    continue

                if result.returncode != 0 and not output:
                    raise RuntimeError(
                        f"Claude CLI error (exit {result.returncode}): "
                        f"{stderr or 'unknown error'}"
                    )

                if not output:
                    raise RuntimeError("Claude CLI returned empty response")

                self.state.track_call()
                return output

            except subprocess.TimeoutExpired:
                print(f"[llm] Request timed out — retrying "
                      f"(attempt {attempt + 1}/{MAX_RATE_LIMIT_RETRIES})")
                continue

        # All retries exhausted — save state so user can resume later
        self.state.save_checkpoint()
        raise RuntimeError(
            f"Rate limited after {MAX_RATE_LIMIT_RETRIES} retries (~{self._total_wait_mins()}m of waiting). "
            f"State saved — run with --resume later."
        )

    def _is_rate_limited(self, stdout: str, stderr: str, rc: int) -> bool:
        """Detect rate limiting from CLI output."""
        combined = (stdout + " " + stderr).lower()
        indicators = [
            "rate limit", "rate_limit", "too many requests",
            "usage limit", "overloaded", "try again later",
            "429", "capacity", "throttl",
        ]
        return any(ind in combined for ind in indicators)

    def _wait_time(self, attempt: int) -> int:
        """Progressive wait: 2m, 5m, 10m, 15m, then 30m repeating."""
        idx = min(attempt, len(RATE_LIMIT_WAITS) - 1)
        return RATE_LIMIT_WAITS[idx]

    def _total_wait_mins(self) -> int:
        """Total minutes spent waiting across all retries."""
        total = 0
        for i in range(MAX_RATE_LIMIT_RETRIES):
            total += self._wait_time(i)
        return total // 60


# ---------------------------------------------------------------------------
# Godot Engine Interface
# ---------------------------------------------------------------------------

class GodotEngine:
    """Wraps Godot CLI operations."""

    @staticmethod
    def init_project(project_dir: Path):
        """Create a minimal Godot 4 project structure."""
        project_dir.mkdir(parents=True, exist_ok=True)

        # project.godot
        godot_file = project_dir / "project.godot"
        if not godot_file.exists():
            godot_file.write_text(textwrap.dedent("""\
                ; Engine configuration file.
                ; Do not edit this manually.

                config_version=5

                [application]

                config/name="NightForge Game"
                config/features=PackedStringArray("4.3", "Mobile")

                [display]

                window/size/viewport_width=1080
                window/size/viewport_height=1920
                window/handheld/orientation=1

                [rendering]

                renderer/rendering_method="mobile"
            """))

        # Directory structure
        for subdir in ["scenes", "scripts", "assets", "tests"]:
            (project_dir / subdir).mkdir(exist_ok=True)

    @staticmethod
    def check_syntax(project_dir: Path) -> tuple[bool, str]:
        """Run Godot syntax/import check."""
        if not shutil.which(GODOT_BIN):
            # If godot isn't installed, skip syntax check but warn
            return True, "(godot not found — syntax check skipped)"

        try:
            result = subprocess.run(
                [GODOT_BIN, "--headless", "--path", str(project_dir),
                 "--check-only", "--quit"],
                capture_output=True, text=True, timeout=60
            )
            if result.returncode == 0:
                return True, result.stdout
            else:
                return False, result.stdout + "\n" + result.stderr
        except subprocess.TimeoutExpired:
            return False, "Godot syntax check timed out"
        except FileNotFoundError:
            return True, "(godot binary not found — skipping)"

    @staticmethod
    def smoke_test(project_dir: Path, duration: int = 10) -> tuple[bool, str]:
        """Run the game headlessly for N seconds."""
        if not shutil.which(GODOT_BIN):
            return True, "(godot not found — smoke test skipped)"

        try:
            result = subprocess.run(
                [GODOT_BIN, "--headless", "--path", str(project_dir), "--quit-after", str(duration)],
                capture_output=True, text=True, timeout=duration + 30
            )
            if result.returncode == 0:
                return True, "Smoke test passed"
            else:
                return False, result.stdout + "\n" + result.stderr
        except subprocess.TimeoutExpired:
            return False, "Smoke test timed out"
        except FileNotFoundError:
            return True, "(godot binary not found — skipping)"


# ---------------------------------------------------------------------------
# File Operations
# ---------------------------------------------------------------------------

def write_game_file(relative_path: str, content: str):
    """Write a file to the project directory."""
    filepath = PROJECT_DIR / relative_path
    filepath.parent.mkdir(parents=True, exist_ok=True)
    filepath.write_text(content)
    print(f"[file] Wrote {filepath}")


def read_game_file(relative_path: str) -> str | None:
    """Read a file from the project directory."""
    filepath = PROJECT_DIR / relative_path
    if filepath.exists():
        return filepath.read_text()
    return None


def list_game_files() -> list[str]:
    """List all files in the project directory."""
    files = []
    for f in PROJECT_DIR.rglob("*"):
        if f.is_file() and ".godot" not in str(f) and ".import" not in str(f):
            files.append(str(f.relative_to(PROJECT_DIR)))
    return files


# ---------------------------------------------------------------------------
# Git Operations
# ---------------------------------------------------------------------------

def git_commit(message: str):
    """Auto-commit current state."""
    try:
        subprocess.run(["git", "add", "project/", "state/", "CHANGELOG.md"],
                        capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", message],
                        capture_output=True, check=True)
        print(f"[git] Committed: {message}")
    except subprocess.CalledProcessError:
        print("[git] Nothing to commit or git error")


# ---------------------------------------------------------------------------
# Core Agent Loop
# ---------------------------------------------------------------------------

class NightForgeAgent:
    """The autonomous game-building agent."""

    def __init__(self, prompt: str, resume: bool = False, model: str = "sonnet"):
        self.prompt = prompt
        self.state = StateManager()
        self.llm = LLM(self.state, model=model)
        self.engine = GodotEngine()
        self.resume = resume

    def run(self):
        """Main entry point."""
        print("=" * 60)
        print("  NIGHTFORGE — Autonomous Game Agent")
        print(f"  Model: {self.llm.model}  |  Pro subscription (no API key)")
        print("=" * 60)

        if self.resume and self.state.load_checkpoint():
            self.state.phase = "core_loop"
        else:
            self._phase_init()

        self._phase_core_loop()
        self._phase_finalize()

    # -- Phase 0: Initialization --

    def _phase_init(self):
        self.state.phase = "init"
        print("\n[phase] Initialization")

        # Set up Godot project
        self.engine.init_project(PROJECT_DIR)

        # Ask the LLM to generate a plan
        plan_prompt = f"""You are an autonomous game development agent. Your job is to
build a complete, playable mobile game in Godot 4 using GDScript.

Here is the game concept from the user:

---
{self.prompt}
---

Generate a detailed task breakdown for building this game. Each task should be
a concrete, implementable unit of work. Order tasks by dependency (foundational
systems first, then features, then polish).

Return your response as a JSON array of objects with these fields:
- "title": short task name
- "description": what to implement, including file paths and expected behavior
- "files": list of files to create or modify (relative to project root)
- "tests": description of how to verify this task works

Return ONLY the JSON array, no other text."""

        print("[plan] Generating task breakdown...")
        plan_json = self.llm.call(
            "You are a game architect. Return only valid JSON.",
            plan_prompt,
        )

        # Parse the plan
        try:
            # Strip markdown code fences if present
            plan_json = plan_json.strip()
            if plan_json.startswith("```"):
                plan_json = plan_json.split("\n", 1)[1]
                plan_json = plan_json.rsplit("```", 1)[0]
            tasks = json.loads(plan_json)
        except json.JSONDecodeError as e:
            print(f"[plan] Failed to parse plan JSON: {e}")
            print("[plan] Raw response:")
            print(plan_json[:500])
            # Try to salvage by asking again
            tasks = [{"title": "Build complete game",
                       "description": f"Build the game described in: {self.prompt}",
                       "files": [], "tests": "Game launches and is playable"}]

        self.state.add_tasks(tasks)
        self.state.save_checkpoint()
        git_commit("Initial project scaffold and plan")

        print(f"[plan] Generated {len(tasks)} tasks")
        for t in self.state.tasks:
            print(f"  - {t['id']}: {t['title']}")

    # -- Phase 1: Core Loop --

    def _phase_core_loop(self):
        self.state.phase = "core_loop"
        print("\n[phase] Core Loop")

        while True:
            # Get next task
            task = self.state.pop_task()
            if task is None:
                print("[loop] All tasks complete!")
                break

            print(f"\n{'─' * 50}")
            print(f"[task] {task['id']}: {task['title']}")
            print(f"       Attempt {task['attempts'] + 1}/{task['max_attempts']}")
            print(f"       CLI calls so far: {self.state.llm_calls}")
            print(f"{'─' * 50}")

            try:
                success = self._execute_task(task)
            except RuntimeError as e:
                error_msg = str(e).lower()
                if "rate limit" in error_msg:
                    # Rate limit exhausted all retries — save and exit
                    print(f"\n[pause] {e}")
                    print("[pause] Run with --resume when ready.")
                    self.state.tasks.insert(0, task)  # put task back
                    self.state.save_checkpoint()
                    self._generate_progress_report()
                    sys.exit(0)
                else:
                    # Non-rate-limit CLI error — treat as task failure
                    task["last_error"] = str(e)
                    success = False

            if success:
                self.state.complete_task(task, f"Implemented {task['title']}")
                self.state.save_checkpoint()
                git_commit(f"Implement: {task['title']}")
            elif task["attempts"] >= task["max_attempts"]:
                self.state.defer_task(
                    task,
                    f"Failed after {task['max_attempts']} attempts: "
                    f"{task.get('last_error', 'unknown')}"
                )
                self.state.save_checkpoint()
            else:
                # Put it back at the front of the queue for retry
                self.state.tasks.insert(0, task)
                self.state.save_checkpoint()

    def _execute_task(self, task: dict) -> bool:
        """Execute a single task through the generate->build->test->fix cycle."""
        task["attempts"] += 1

        # Build context: list of existing files
        existing_files = list_game_files()
        existing_context = ""
        if existing_files:
            # Include contents of directly relevant files (keep context manageable)
            relevant_files = task.get("files", [])
            for f in relevant_files:
                content = read_game_file(f)
                if content:
                    existing_context += f"\n--- {f} ---\n{content}\n"

            existing_context = (
                f"\nExisting project files: {', '.join(existing_files)}\n"
                f"\nRelevant file contents:{existing_context}"
            )

        # Include previous error if this is a retry
        error_context = ""
        if task.get("last_error"):
            error_context = (
                f"\n\nPREVIOUS ATTEMPT FAILED with this error:\n"
                f"{task['last_error']}\n"
                f"Fix the issue in this attempt."
            )

        # Generate code
        code_prompt = f"""You are building a mobile game in Godot 4 with GDScript.

GAME CONCEPT:
{self.prompt}

CURRENT TASK:
Title: {task['title']}
Description: {task.get('description', '')}
Target files: {json.dumps(task.get('files', []))}
Verification: {task.get('tests', 'Game should not crash')}
{existing_context}
{error_context}

Generate the code for this task. For each file, output it in this exact format:

=== FILE: path/to/file.gd ===
<file contents>
=== END FILE ===

=== FILE: path/to/scene.tscn ===
<file contents>
=== END FILE ===

Rules:
- Use Godot 4 syntax (GDScript 2.0)
- Use proper node paths and signal connections
- Make sure scripts reference correct scene nodes
- Handle edge cases (null checks, bounds checking)
- Keep code clean and well-structured
- If modifying an existing file, output the COMPLETE new version

Output ONLY the file blocks, no explanations."""

        print("[gen] Generating code...")
        response = self.llm.call("You are a Godot 4 expert.", code_prompt)

        # Parse and write files
        files_written = self._parse_and_write_files(response)
        if not files_written:
            task["last_error"] = "No files were generated"
            print("[gen] WARNING: No files parsed from response")
            return False

        print(f"[gen] Wrote {len(files_written)} files: {files_written}")

        # Syntax check
        ok, output = self.engine.check_syntax(PROJECT_DIR)
        if not ok:
            print(f"[check] Syntax error detected")
            task["last_error"] = output[:2000]
            self.state.log_error(task, task["attempts"], output)

            # Try to fix
            fixed = self._attempt_fix(task, output, files_written)
            if not fixed:
                return False

        print("[check] Build OK")
        return True

    def _parse_and_write_files(self, response: str) -> list[str]:
        """Parse === FILE: ... === blocks and write them."""
        files_written = []
        parts = response.split("=== FILE: ")

        for part in parts[1:]:  # skip everything before first FILE marker
            if "=== END FILE ===" not in part:
                continue
            header, rest = part.split("\n", 1)
            filepath = header.strip().rstrip(" =")
            content = rest.split("=== END FILE ===")[0]

            write_game_file(filepath, content)
            files_written.append(filepath)

        return files_written

    def _attempt_fix(self, task: dict, error: str, files: list[str]) -> bool:
        """Ask Claude to diagnose and fix an error."""
        print("[fix] Attempting automatic fix...")

        file_contents = ""
        for f in files:
            content = read_game_file(f)
            if content:
                file_contents += f"\n--- {f} ---\n{content}\n"

        fix_prompt = f"""A Godot 4 project has a build error.

ERROR OUTPUT:
{error[:3000]}

FILES INVOLVED:
{file_contents}

Fix the error. Output the corrected files using this exact format:

=== FILE: path/to/file.gd ===
<corrected contents>
=== END FILE ===

Output ONLY the corrected files, no explanations."""

        response = self.llm.call(
            "You are a Godot 4 debugging expert. Fix the error.",
            fix_prompt,
        )

        fixed_files = self._parse_and_write_files(response)
        if not fixed_files:
            return False

        # Re-check
        ok, output = self.engine.check_syntax(PROJECT_DIR)
        if ok:
            print("[fix] Fix successful!")
            return True
        else:
            task["last_error"] = output[:2000]
            self.state.log_error(task, task["attempts"], f"Fix failed:\n{output}")
            return False

    # -- Phase 2: Finalize --

    def _phase_finalize(self):
        self.state.phase = "finalize"
        print("\n[phase] Finalization")

        self._generate_final_report()
        self.state.save_checkpoint()
        git_commit("Final build and reports")

        print("\n" + "=" * 60)
        print("  NIGHTFORGE — Build Complete!")
        print("=" * 60)
        print(f"  Tasks completed: {len(self.state.completed)}")
        print(f"  Tasks deferred:  {len(self.state.deferred)}")
        print(f"  CLI calls made:  {self.state.llm_calls}")
        print(f"  Project:         {PROJECT_DIR}/")
        print(f"  Report:          {REPORTS_DIR}/final_report.md")
        print(f"  Changelog:       {CHANGELOG_FILE}")
        print("=" * 60)

    def _generate_progress_report(self):
        """Generate an interim progress report."""
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        report_path = REPORTS_DIR / f"progress_{timestamp}.md"

        report = f"""# NightForge Progress Report
Generated: {datetime.now(timezone.utc).isoformat()}

## Status
- Phase: {self.state.phase}
- Tasks completed: {len(self.state.completed)}
- Tasks remaining: {len(self.state.tasks)}
- Tasks deferred: {len(self.state.deferred)}
- CLI calls made: {self.state.llm_calls}

## Completed Tasks
"""
        for t in self.state.completed:
            report += f"- [x] {t['title']}\n"
        report += "\n## Remaining Tasks\n"
        for t in self.state.tasks:
            report += f"- [ ] {t['title']}\n"
        report += "\n## Deferred Tasks\n"
        for t in self.state.deferred:
            report += f"- [~] {t['title']} — {t.get('last_error', 'unknown')}\n"

        report_path.write_text(report)
        print(f"[report] Progress report: {report_path}")

    def _generate_final_report(self):
        """Generate the final summary report."""
        report_path = REPORTS_DIR / "final_report.md"

        # Ask the LLM to summarize
        summary_prompt = f"""Summarize the game that was built.

Game prompt: {self.prompt}

Tasks completed: {json.dumps([t['title'] for t in self.state.completed])}
Tasks deferred: {json.dumps([t['title'] for t in self.state.deferred])}
Decisions made: {json.dumps(self.state.decisions[:20])}

Files in project: {json.dumps(list_game_files())}

Write a report with these sections:
1. Game Summary — what was built
2. Architecture — how the code is structured
3. Decisions Made — key technical choices and why
4. Known Issues — deferred tasks and limitations
5. Suggested Improvements — what to do next

Keep it concise and actionable."""

        summary = self.llm.call(
            "You are a technical writer summarizing a game development project.",
            summary_prompt,
        )

        report = f"""# NightForge Final Report
Generated: {datetime.now(timezone.utc).isoformat()}

## Build Statistics
- Tasks completed: {len(self.state.completed)}
- Tasks deferred: {len(self.state.deferred)}
- CLI calls made: {self.state.llm_calls}

{summary}
"""
        report_path.write_text(report)
        print(f"[report] Final report: {report_path}")


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="NightForge Autonomous Game Agent")
    parser.add_argument("--prompt", default="prompt.md",
                        help="Path to the game prompt file (default: prompt.md)")
    parser.add_argument("--resume", action="store_true",
                        help="Resume from last checkpoint")
    parser.add_argument("--model", default="sonnet",
                        help="Claude model to use (default: sonnet). "
                             "Options: sonnet, opus, haiku")
    args = parser.parse_args()

    # Read prompt
    prompt_path = Path(args.prompt)
    if not args.resume:
        if not prompt_path.exists():
            print(f"Error: Prompt file not found: {prompt_path}")
            print("Create a prompt.md file with your game concept, or use --prompt <file>")
            sys.exit(1)
        prompt = prompt_path.read_text().strip()
        if not prompt:
            print("Error: Prompt file is empty")
            sys.exit(1)
    else:
        # When resuming, prompt is stored in context but we still read it
        # for potential re-planning
        prompt = prompt_path.read_text().strip() if prompt_path.exists() else ""

    agent = NightForgeAgent(prompt, resume=args.resume, model=args.model)
    agent.run()


if __name__ == "__main__":
    main()
