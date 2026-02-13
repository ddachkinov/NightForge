# NightForge: Autonomous Game Agent Architecture

## Vision

A system where you provide a high-level game prompt and wake up to a playable mobile game build, a changelog, a decision log, and a list of suggested improvements. No supervision, no approvals, no interruptions.

---

## 1. Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│                    NIGHTFORGE ORCHESTRATOR               │
│                                                          │
│  ┌──────────┐   ┌──────────┐   ┌──────────┐            │
│  │  PLANNER  │──▶│ EXECUTOR │──▶│  CRITIC  │            │
│  └────▲─────┘   └──────────┘   └────┬─────┘            │
│       │                              │                   │
│       │         ┌──────────┐         │                   │
│       └─────────│   FIXER  │◀────────┘                   │
│                 └──────────┘                             │
│                                                          │
│  ┌──────────────────────────────────────────────────┐   │
│  │              STATE MANAGER                        │   │
│  │  • Task queue     • Decision log                  │   │
│  │  • Build state    • Token budget tracker          │   │
│  │  • Checkpoint     • Changelog                     │   │
│  └──────────────────────────────────────────────────┘   │
│                                                          │
│  ┌──────────────────────────────────────────────────┐   │
│  │              TOOL LAYER                           │   │
│  │  • File I/O       • Shell execution               │   │
│  │  • Godot CLI      • Test runner                   │   │
│  │  • Git operations  • Screenshot/validation        │   │
│  └──────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────┘
```

### Core Loop (The "Ralph Wiggum" Pattern)

Named for its cheerful persistence — the agent keeps trying no matter how
many times it falls down. The loop never gives up; it just circles back
with more context each time.

```
PROMPT ──▶ PLAN ──▶ EXECUTE ──▶ BUILD ──▶ TEST ──▶ VALIDATE
              ▲                                        │
              │         FAIL? ◀────────────────────────┘
              │           │
              │     ┌─────▼─────┐
              │     │  DIAGNOSE  │
              │     │  + PATCH   │
              │     └─────┬─────┘
              │           │
              └───────────┘
                (max N retries per task, then escalate/skip)
```

**Key properties of the Ralph Wiggum loop:**
- **Cheerful retry**: On failure, the agent doesn't panic — it captures the
  error, adds it to context, and retries with a revised approach.
- **Bounded stubbornness**: Each task gets a retry budget (default: 5). After
  exhaustion, the task is marked `deferred` and the agent moves on.
- **Context accumulation**: Each retry carries forward *what was tried and why
  it failed*, preventing infinite loops of the same mistake.
- **Graceful degradation**: If a feature can't be built, the agent stubs it
  out, logs the issue, and continues building the rest of the game.

---

## 2. Minimal Toolchain

| Component | Choice | Why |
|-----------|--------|-----|
| **Game Engine** | **Godot 4.x** | GDScript is text-based (LLM-friendly), no binary scene files required, CLI build support, cross-platform export (iOS/Android), MIT licensed, tiny footprint |
| **AI Model** | **Claude Opus 4** via API | Best code generation quality, large context window (200K), tool use support |
| **Agent Framework** | **Claude Code SDK** or custom Python orchestrator | Minimal dependencies, native tool use, easy to extend |
| **Language** | **Python 3.12+** for orchestrator, **GDScript** for game code | Python for glue/orchestration, GDScript for game logic |
| **State Persistence** | **SQLite + JSON files** | Zero infrastructure, survives restarts, easy to inspect |
| **Build System** | **Godot CLI** (`godot --headless --export-all`) | Single binary, no IDE needed |
| **Testing** | **Godot GUT** (unit) + **screenshot validation** (integration) | GUT is the standard Godot test framework |
| **Version Control** | **Git** | Automatic commits at each successful milestone |

### Why Godot over Unity/Flutter/React Native?

1. **Text-native**: GDScript files, `.tscn` scene files, and `.tres` resource files are all text-based. LLMs can read and write them directly. Unity uses binary serialization.
2. **CLI-first**: `godot --headless` runs without a display. Perfect for overnight builds.
3. **Single binary**: No SDK installs, no Xcode/Android Studio dependency for initial development. Export templates are separate downloads.
4. **MIT License**: No licensing constraints.
5. **Small context**: GDScript is a tight language — less tokens per feature than C# or Dart.

---

## 3. Recommended Models & Reasoning

| Role | Model | Reasoning |
|------|-------|-----------|
| **Primary code generation** | Claude Opus 4 | Highest quality for complex multi-file code generation, strong GDScript knowledge |
| **Planning & architecture** | Claude Opus 4 | Needs deep reasoning for game system design |
| **Error diagnosis** | Claude Sonnet 4 | Fast, cheap, good enough for "read this error, suggest fix" |
| **Code review / critique** | Claude Sonnet 4 | Cost-effective for validation passes |
| **Fallback** | Claude Haiku | If token budget is critical, use for simple file operations and boilerplate |

**Cost optimization strategy**: Use Opus for planning and complex generation. Drop to Sonnet for diagnosis/fix cycles. Use Haiku for mechanical tasks (renaming, formatting, simple file edits).

---

## 4. Agent Loop Design — Step by Step

### Phase 0: Initialization
```
1. Parse user prompt (game concept, mechanics, art direction)
2. Create project scaffold (Godot project structure)
3. Initialize state database
4. Generate master plan:
   - Game design document (GDD)
   - Technical architecture
   - Task breakdown into milestones
   - Dependency graph between tasks
5. Commit: "Initial project scaffold and plan"
```

### Phase 1: Core Loop (per task)
```
1. POP next task from queue (priority-ordered)
2. PLAN: Generate implementation approach
   - What files to create/modify
   - What the expected behavior is
   - What tests to write
3. EXECUTE: Write code
   - Create/modify GDScript files
   - Create/modify scene files (.tscn)
   - Create/modify resource files (.tres)
4. BUILD: Run `godot --headless --check-only` (syntax validation)
   - If build fails → DIAGNOSE → PATCH → retry (up to 5x)
5. TEST: Run GUT tests
   - If tests fail → DIAGNOSE → PATCH → retry (up to 5x)
6. VALIDATE: Run game for N seconds, capture screenshot
   - Verify no crash
   - Optionally: send screenshot to vision model for sanity check
7. COMMIT: Auto-commit with descriptive message
8. UPDATE STATE: Mark task complete, update changelog
9. LOOP to step 1
```

### Phase 2: Integration & Polish
```
1. Run full game build (all platforms)
2. Smoke test: launch → play 30 seconds → no crash
3. Generate summary report:
   - Decisions made and rationale
   - Changelog
   - Known issues
   - Improvement suggestions
4. Final commit + tag release
```

### Error Handling at Each Step

| Error Type | Response |
|------------|----------|
| Syntax error | Parse error message, fix the specific line, retry |
| Runtime crash | Read stack trace, identify root cause, patch, retry |
| Test failure | Read assertion output, adjust implementation, retry |
| Import/dependency error | Check file paths, fix references, retry |
| Retry budget exhausted | Stub the feature, log as `deferred`, continue |
| Token limit approaching | Checkpoint state, pause gracefully |
| API rate limit | Exponential backoff (2s, 4s, 8s, 16s, 32s) |

---

## 5. Token Exhaustion & Resumption

### The Pause/Resume Protocol

```python
# Simplified pseudocode
class TokenBudgetManager:
    def __init__(self, daily_limit, reserve=0.10):
        self.daily_limit = daily_limit
        self.reserve = reserve  # keep 10% for saving state
        self.used = 0

    def can_continue(self):
        return self.used < self.daily_limit * (1 - self.reserve)

    def on_rate_limit(self):
        self.save_checkpoint()
        self.wait_until_refresh()  # sleep until token window resets
        self.load_checkpoint()
        self.resume()
```

### Checkpoint Contents (saved to `state/checkpoint.json`)
```json
{
  "timestamp": "2026-02-13T03:42:00Z",
  "current_task_id": "task_017",
  "task_queue": ["task_018", "task_019", "..."],
  "completed_tasks": ["task_001", "..."],
  "deferred_tasks": ["task_012"],
  "retry_counts": {"task_017": 2},
  "last_commit_sha": "abc123f",
  "token_usage": {"opus": 142000, "sonnet": 89000, "haiku": 12000},
  "phase": "core_loop",
  "resume_instructions": "Continue implementing player movement system. Last attempt failed on collision detection — see error_log/task_017_attempt_2.txt"
}
```

### Resumption Flow
```
1. Agent starts
2. Check for state/checkpoint.json
3. If exists:
   a. Load checkpoint
   b. Read resume_instructions
   c. Load relevant error logs
   d. Continue from where it left off
4. If not:
   a. Start fresh from user prompt
```

### Handling Pro Tier Token Limits

For Anthropic API Pro tier limits:
- Track token usage per model tier
- When usage hits 90% of estimated daily budget:
  1. Finish current atomic task (or roll back)
  2. Save checkpoint
  3. Write progress report to `reports/progress_<timestamp>.md`
  4. Sleep with a watcher that polls token availability every 5 minutes
  5. On token refresh: load checkpoint, resume

---

## 6. Memory & State Management

### Three Layers of Memory

#### Layer 1: Working Memory (in-context)
- Current task description
- Relevant file contents
- Recent error messages
- Last 3 decisions with rationale

#### Layer 2: Session Memory (SQLite)
```sql
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    title TEXT,
    status TEXT,  -- pending, in_progress, completed, deferred
    priority INTEGER,
    description TEXT,
    dependencies TEXT,  -- JSON array of task IDs
    attempts INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 5,
    last_error TEXT,
    created_at TIMESTAMP,
    completed_at TIMESTAMP
);

CREATE TABLE decisions (
    id INTEGER PRIMARY KEY,
    task_id TEXT,
    decision TEXT,
    rationale TEXT,
    timestamp TIMESTAMP
);

CREATE TABLE changelog (
    id INTEGER PRIMARY KEY,
    task_id TEXT,
    summary TEXT,
    files_changed TEXT,  -- JSON array
    commit_sha TEXT,
    timestamp TIMESTAMP
);

CREATE TABLE errors (
    id INTEGER PRIMARY KEY,
    task_id TEXT,
    attempt INTEGER,
    error_type TEXT,
    error_message TEXT,
    fix_applied TEXT,
    timestamp TIMESTAMP
);
```

#### Layer 3: Persistent Memory (filesystem)
```
state/
├── checkpoint.json          # Resume point
├── nightforge.db            # SQLite database
├── game_design_doc.md       # Living GDD
├── error_logs/              # Full error traces
│   ├── task_012_attempt_1.txt
│   └── task_012_attempt_2.txt
└── reports/
    ├── progress_2026-02-13_0342.md
    └── final_report.md
```

### Context Window Management

The agent must be surgical about what goes into the context window:

1. **Always include**: Current task, relevant file contents, last error (if retrying)
2. **Summarize**: Previous tasks (just titles + status)
3. **Exclude**: Completed task details, old error logs, unchanged files
4. **Retrieve on demand**: Pull specific files/errors only when the agent asks for them via tool use

---

## 7. Validation Strategy

### Level 1: Static Validation
- GDScript syntax check (`godot --headless --check-only`)
- Scene file structure validation (parse `.tscn` files)
- Resource reference validation (all paths resolve)

### Level 2: Unit Tests (GUT)
```gdscript
# Example: test_player.gd
extends GutTest

func test_player_moves_right():
    var player = Player.new()
    player.move(Vector2.RIGHT, 1.0)
    assert_eq(player.position.x, player.speed, "Player should move right")

func test_player_health_not_negative():
    var player = Player.new()
    player.take_damage(9999)
    assert_gte(player.health, 0, "Health should not go below 0")
```

The agent writes tests BEFORE or alongside implementation. Each task includes
expected test cases in its plan.

### Level 3: Smoke Test (Headless Run)
```bash
# Run the game headlessly for 10 seconds, check exit code
timeout 10 godot --headless --path ./project -- --run-smoke-test
echo $?  # 0 = no crash
```

The game includes a `smoke_test.gd` autoload that:
- Simulates basic input
- Checks scene transitions work
- Verifies no null reference errors
- Exits cleanly after N seconds

### Level 4: Visual Validation (Optional)
- Capture screenshot via Godot's `get_viewport().get_texture().get_image()`
- Send to Claude with vision: "Does this look like a game? Is the UI visible?"
- This is a sanity check, not a pixel-perfect test

### Level 5: Playability Heuristic
A checklist the agent verifies before marking the game "complete":
- [ ] Game launches without crash
- [ ] Main menu is functional
- [ ] Core gameplay loop works (can play for 30+ seconds)
- [ ] Score/progress is tracked
- [ ] Game can be won or lost
- [ ] No infinite loops or softlocks detected
- [ ] Performance is acceptable (>30 FPS in headless profiling)

---

## 8. Cost Estimation

### Token Usage Per Game (rough estimates)

| Phase | Model | Tokens (est.) | Cost (est.) |
|-------|-------|---------------|-------------|
| Planning | Opus | ~50K in + 10K out | ~$1.50 |
| Code generation (20 tasks) | Opus | ~400K in + 200K out | ~$18.00 |
| Error diagnosis (30 cycles) | Sonnet | ~150K in + 50K out | ~$1.20 |
| Testing & validation | Sonnet | ~100K in + 30K out | ~$0.70 |
| Reports & summaries | Haiku | ~30K in + 10K out | ~$0.05 |
| **Total estimate** | | | **~$21** |

### Variables That Affect Cost
- Game complexity (more features = more tasks = more tokens)
- Error rate (more retries = more diagnostic tokens)
- How much the agent needs to "think" vs. write boilerplate
- Context window size (larger files = more input tokens per call)

### Budget Controls
- Set a hard cap per session (e.g., $30)
- Track cumulative spend in `state/checkpoint.json`
- Alert at 70%, pause at 90%, hard stop at 100%

---

## 9. The Absolute Simplest Version That Works

### "Tonight" Version — MVP

**What you need:**
1. Python 3.12+
2. Godot 4.3+ (headless binary)
3. Anthropic API key
4. This repository

**What it does:**
- Single Python script (`nightforge.py`) that:
  1. Reads your prompt from `prompt.md`
  2. Calls Claude to generate a plan
  3. Iterates through the plan, generating code files
  4. Runs `godot --headless --check-only` after each file
  5. Fixes errors automatically
  6. Saves state to JSON files
  7. Writes a report when done or when tokens run out

**What it doesn't do (yet):**
- No visual validation
- No multi-model routing (just uses one model)
- No GUT tests (relies on syntax checks + headless smoke test)
- No advanced memory (just reads recent files)
- No sophisticated task dependency resolution

**Lines of code: ~500**

This is the "get something running tonight" version.

---

## 10. Roadmap to Scale

### Phase 1: Tonight (MVP)
- Single-file orchestrator
- Godot project generation
- Basic plan → execute → check → fix loop
- JSON state persistence
- Manual prompt input

### Phase 2: This Week (Robust)
- SQLite state management
- Multi-model routing (Opus/Sonnet/Haiku)
- GUT test generation and execution
- Token budget tracking with auto-pause/resume
- Git auto-commits at milestones
- Structured decision log and changelog
- Proper error log accumulation

### Phase 3: This Month (Polished)
- Visual validation via screenshots + vision model
- Asset generation pipeline (placeholder → AI-generated)
- Level editor integration
- Multi-session memory (remember past games built)
- Web dashboard for monitoring progress
- Export to APK/IPA via Godot export templates

### Phase 4: Future (Platform)
- Plugin architecture for different game engines
- Template library (platformer, RPG, puzzle, etc.)
- Community sharing of game templates
- Collaborative mode (multiple agents working on different systems)
- Fine-tuned models for GDScript generation

---

## 11. Reusability & Modularization

### Core Abstractions

```
nightforge/
├── core/
│   ├── orchestrator.py      # The main loop — engine-agnostic
│   ├── planner.py           # Task decomposition
│   ├── executor.py          # Code generation
│   ├── critic.py            # Validation + error detection
│   ├── fixer.py             # Error diagnosis + patching
│   └── state.py             # Checkpoint/resume management
├── engines/
│   ├── base.py              # Abstract engine interface
│   ├── godot.py             # Godot-specific: build, test, export
│   ├── unity.py             # (future) Unity-specific
│   └── flutter.py           # (future) Flutter-specific
├── models/
│   ├── router.py            # Model selection logic
│   ├── anthropic.py         # Claude API wrapper
│   └── budget.py            # Token tracking
├── memory/
│   ├── context.py           # Working memory management
│   ├── database.py          # SQLite session memory
│   └── filesystem.py        # File-based persistence
└── cli.py                   # Entry point
```

### What Makes It Reusable

1. **Engine interface**: `engines/base.py` defines `build()`, `test()`, `export()`, `validate()`. Any engine that implements this interface plugs in.
2. **Orchestrator is game-agnostic**: The plan→execute→critique→fix loop works for any code generation task, not just games.
3. **Model router is swappable**: Replace Anthropic with OpenAI, local models, or any LLM provider.
4. **State manager is generic**: Checkpoint/resume works for any long-running agent task.

### CLI Interface (future)
```bash
# Generate a game from a prompt
nightforge create --prompt "A 2D platformer with gravity mechanics" --engine godot

# Resume a paused session
nightforge resume --session latest

# Get status
nightforge status

# Apply feedback
nightforge feedback "Make the jump feel floatier, add double-jump"
```

### Open-Source Potential
The core orchestrator (plan→execute→critique→fix with state persistence and token budgeting) is valuable **independent of game development**. It could be extracted as:
- `autonomous-coder`: A general-purpose autonomous coding agent framework
- `nightforge`: The game-specific layer built on top

---

## 12. Known Limitations & Honest Assessment

1. **Art assets**: The agent can generate placeholder graphics (colored rectangles, basic shapes) but not production art. Integration with image generation APIs (DALL-E, Stable Diffusion) is a Phase 3 concern.

2. **Sound**: Same as art. Placeholder beeps can be generated programmatically; real audio is a future integration.

3. **Complex game mechanics**: An LLM can build a solid platformer or puzzle game. It will struggle with complex physics simulations, advanced AI opponents, or networking/multiplayer.

4. **iOS builds**: Require macOS + Xcode. Android builds are more automatable. For "tonight," target Android or desktop.

5. **Context window limits**: A complex game with many files will exceed what fits in a single context window. The agent must be selective about what it loads. This is solvable but requires careful engineering.

6. **Non-determinism**: LLMs don't produce identical output on identical input. The same prompt may produce different game structures on different runs. This is a feature (variety) and a bug (reproducibility).

7. **"Playable" is subjective**: The validation strategy can verify "doesn't crash" and "basic mechanics work," but "fun" requires human judgment. The agent optimizes for functional completeness, not game feel.

---

## Quick Start

```bash
# 1. Clone this repo
git clone <repo-url> && cd NightForge

# 2. Install Python dependencies
pip install anthropic sqlite-utils

# 3. Install Godot 4 headless
# Linux: download from https://godotengine.org/download
# Place godot binary in PATH or set GODOT_PATH env var

# 4. Set your API key
export ANTHROPIC_API_KEY="sk-ant-..."

# 5. Write your game prompt
cat > prompt.md << 'EOF'
A 2D space shooter where the player controls a ship that can move
in all directions. Enemies spawn from the top of the screen in waves.
The player has a basic laser weapon. Destroyed enemies drop power-ups.
3 levels with increasing difficulty. Simple pixel-art style with
bright colors on a dark background.
EOF

# 6. Run NightForge
python nightforge.py

# 7. Wake up to a playable game in ./project/
```
