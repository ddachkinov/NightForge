# Cubetris — NightForge Game Prompt

## Game Identity

**Cubetris** is a 3D physics-based puzzle game that combines Tetris-style lane
launching with match-3 cluster mechanics. The player launches colored cubes down
discrete tracks toward a wall. When 3+ cubes of the same color are adjacent,
they explode. An advancing wall continuously shrinks the play area, creating
escalating pressure.

**Genre**: 3D Puzzle / Physics / Match-3 Hybrid
**Perspective**: Fixed isometric camera looking down at ~40 degrees
**Platform**: Mobile (portrait orientation, 1080x1920)

---

## Core Gameplay Loop

1. **Spawn**: A colored cube appears at the player's spawn area (z = -10),
   hovering on one of N discrete lanes/tracks.
2. **Aim**: Player uses left/right swipe (or tap sides) to slide the cube
   laterally between tracks. Movement is smooth-lerped.
3. **Launch**: Player taps a launch button or swipes up. The cube is given
   forward velocity (+Z direction, force = 15) toward the wall.
4. **Physics Stacking**: The cube travels forward, collides with the wall or
   other resting cubes, and settles via physics (gravity = -20 on Y axis).
5. **Rest Detection**: After 0.5s post-launch, if velocity drops below 0.1,
   the cube is declared "at rest." It snaps to the nearest integer grid
   position and registers in the match detection grid.
6. **Match Detection**: 0.2s after registration, a flood-fill algorithm runs
   from the cube's grid position. It searches 4-directionally (up/down/left/right
   on a 2D X,Y grid) for connected cubes of the same color. If 3+ are found,
   they form a "cluster."
7. **Explosion**: Each cube in a matched cluster explodes — unregisters from
   grid, spawns a voxel explosion effect (20 small cubes with physics impulses
   + particle burst), and returns to the object pool.
8. **Scoring**: Points = basePoints(10) * clusterSize * 1.5^(clusterSize - 3).
   Larger clusters score exponentially more.
9. **Chain Reactions**: After a match, re-check all remaining grid positions
   for new matches (0.3s delay), enabling cascading combos.
10. **Wall Advance**: The wall continuously moves toward the player at
    `currentSpeed`, which ramps up over time. This compresses the play area.
11. **Game Over**: If the wall reaches the spawn area (z = -10) or player
    loses all 3 lives.
12. **Level Complete**: When score reaches the level's target points.

---

## Controls (Mobile)

| Input | Action |
|-------|--------|
| Tap left side / swipe left | Move cube one track left |
| Tap right side / swipe right | Move cube one track right |
| Tap center / swipe up | Launch current cube |
| Pause button (UI) | Toggle pause |

For keyboard fallback (testing):
- A/D or Left/Right arrows: move between tracks
- Space: launch
- ESC: pause

---

## Visual Style & Art Direction

- **Clean, minimalist 3D** with solid-colored geometric primitives
- **Cubes**: Unit cubes (1x1x1) in 5 flat colors: Red, Blue, Green, Yellow, Magenta
- **Voxel Explosions**: Each matched cube shatters into 20 tiny cubes (0.12 scale)
  that fly outward with physics impulses, fade in alpha and scale over 2 seconds
- **Sparkle Particles**: Burst particle system (20-30 particles, 0.5-1s lifetime,
  fade-out) accompanies each explosion
- **Wall**: Large flat box (scale 20x10x1) that lerps from gray to red as it
  approaches the game-over line (warning distance = 5 units)
- **Playfield**: Simple plane as ground reference
- **Camera**: Fixed at (0, 10, -10), rotation (40, 0, 0), FOV 60
- **Lighting**: Single directional light at rotation (50, -30, 0), white, soft shadows
- **Overall look**: Colorful, blocky, voxel-style — clean geometric shapes with
  no textures, flat color, and particle effects for visual appeal

---

## Game States & Flow

```
MENU  --[Start]--> PLAYING --[Score >= Target]--> LEVEL_COMPLETE --[Next Level]--> PLAYING
                      |                                              |
                      +--[Pause]---> PAUSED --[Resume]--> PLAYING   +--[Restart]--> PLAYING
                      |
                      +--[Wall reaches spawn / Lives=0]--> GAME_OVER --[Restart]--> PLAYING
```

---

## UI Layout

- **Main Menu Panel**: Title "CUBETRIS" (large), Start Game button, Quit button
- **HUD Panel** (visible during gameplay):
  - Score text (top-left)
  - Lives text (top-left below score)
  - Level text (top-right, "Level X/20")
  - Target score text (top-center)
  - Next Cube Preview (top-right, colored square showing next cube's color)
- **Pause Menu Panel**: Resume, Restart, Quit to Menu buttons
- **Game Over Panel**: "GAME OVER" title, Final Score display, Restart button
- **Level Complete Panel**: "LEVEL COMPLETE!" title, Score display, Next Level button

---

## Level Structure (20 Levels)

Data-driven level configuration. Key parameters per level:

| Level | Tracks | Wall Speed | Speed Ramp | Target Pts | Obstacle% | Special% | Spawn Rate |
|-------|--------|-----------|------------|------------|-----------|----------|------------|
| 1     | 6      | 0.020     | 0.0000     | 100        | 0%        | 0%       | 2.5s       |
| 2     | 6      | 0.025     | 0.0001     | 200        | 0%        | 0%       | 2.3s       |
| 3     | 8      | 0.030     | 0.0002     | 350        | 1%        | 0%       | 2.2s       |
| 4     | 8      | 0.035     | 0.0003     | 500        | 2%        | 1%       | 2.0s       |
| 5     | 8      | 0.040     | 0.0005     | 700        | 3%        | 1%       | 1.9s       |
| 6     | 10     | 0.045     | 0.0006     | 900        | 4%        | 2%       | 1.8s       |
| 7     | 10     | 0.050     | 0.0008     | 1100       | 5%        | 2%       | 1.7s       |
| 8     | 10     | 0.055     | 0.0010     | 1400       | 6%        | 3%       | 1.6s       |
| 9     | 10     | 0.060     | 0.0012     | 1700       | 7%        | 3%       | 1.5s       |
| 10    | 12     | 0.065     | 0.0015     | 2000       | 8%        | 4%       | 1.5s       |
| 11    | 12     | 0.070     | 0.0018     | 2400       | 9%        | 4%       | 1.4s       |
| 12    | 12     | 0.075     | 0.0020     | 2800       | 10%       | 5%       | 1.3s       |
| 13    | 12     | 0.080     | 0.0022     | 3200       | 11%       | 5%       | 1.3s       |
| 14    | 14     | 0.085     | 0.0025     | 3700       | 12%       | 6%       | 1.2s       |
| 15    | 14     | 0.090     | 0.0030     | 4200       | 13%       | 6%       | 1.2s       |
| 16    | 14     | 0.095     | 0.0035     | 4800       | 14%       | 7%       | 1.1s       |
| 17    | 14     | 0.100     | 0.0040     | 5500       | 15%       | 7%       | 1.1s       |
| 18    | 16     | 0.110     | 0.0045     | 6300       | 16%       | 8%       | 1.0s       |
| 19    | 16     | 0.120     | 0.0050     | 7200       | 17%       | 8%       | 1.0s       |
| 20    | 16     | 0.130     | 0.0060     | 8000       | 18%       | 10%      | 0.9s       |

**Difficulty phases:**
- Levels 1-5: Tutorial/easy — learn basics, slow wall, 6-8 tracks
- Levels 6-10: Medium — obstacles appear, 10-12 tracks, faster wall
- Levels 11-15: Hard — faster spawns, more obstacles, 12-14 tracks
- Levels 16-20: Maximum — 14-16 tracks, very fast wall, high obstacle density

---

## Physics Configuration

- **Gravity**: (0, -20, 0) — doubled from default for snappier settling
- **Cube Rigidbody**: Mass 1, drag 0.1, angular drag 0.5, continuous collision
- **Cube Physics Material**: Friction 0.6, bounciness 0
- **Voxel Rigidbody**: Mass 0.1, drag 0.5, angular drag 0.5
- **Wall**: Kinematic (moved via script, not physics)

---

## Obstacles & Enemies

### Obstacles (appear from level 3)
- Cylindrical objects that appear on random tracks
- Warning phase: yellow color for 2 seconds
- Blocking phase: red color, blocks the track
- Deactivate after a duration

### Enemy Drones (appear in later levels)
- Red-tinted objects that zigzag forward (sinusoidal movement, amplitude 2, frequency 1)
- Rotate visually at 100 deg/sec
- Destroy cubes on contact
- Cause life loss if they reach the spawn area
- Self-destruct after 10 seconds

---

## Scoring System

```
points = basePointsPerCube(10) * clusterSize * 1.5^(clusterSize - 3)
```

| Cluster Size | Points |
|-------------|--------|
| 3 (minimum) | 45     |
| 4           | 90     |
| 5           | 168    |
| 6           | 304    |
| 8           | 972    |
| 10          | 3,844  |

Chain reactions (cascading matches) each score independently.

---

## Architecture Requirements (Godot 4 Specifics)

### Singletons (Autoloads)
- `GameManager` — central state machine, score, lives, events
- `MatchDetector` — grid dictionary, flood-fill matching
- `ObjectPool` — cube and voxel pooling
- `ExplosionEffect` — voxel explosion spawning

### Signal-Driven Communication
Use Godot signals for all cross-system events:
- `score_changed(score: int)`
- `lives_changed(lives: int)`
- `game_state_changed(state: GameState)`
- `game_over`
- `level_complete`

### Object Pooling
- Pre-instantiate 50 cubes and 100 voxels
- Show/hide instead of instantiate/free
- Track active objects, enforce max limits (200 cubes, 500 voxels)

### Data-Driven Levels
- Store all 20 level configs in a JSON resource file
- Load via `FileAccess` or `JSON.parse_string()`
- Each level config drives: track count, wall speed, target score, obstacle
  probability, special cube chance, spawn rate

---

## Audio (Placeholder OK)

No audio files needed for MVP. If audio is straightforward to add:
- Cube launch: short whoosh
- Cube land: soft thud
- Match/explosion: satisfying boom
- All can be generated programmatically or left as stubs

---

## Unique Mechanics Summary

1. **Track-based aiming**: Discrete lanes, not free movement — strategic lane choice matters
2. **Physics stacking**: Real physics with grid-snap at rest for deterministic matching
3. **Advancing wall**: Continuous pressure — play area shrinks over time
4. **Exponential scoring**: Massive reward for larger clusters (1.5^n multiplier)
5. **Chain reactions**: Cascading matches after explosions
6. **Voxel explosions**: Satisfying physics-driven destruction feedback
7. **GPU particle fallback**: Degrade gracefully when too many voxels active (>200)
8. **20-level progression**: Carefully tuned difficulty curve across all parameters
