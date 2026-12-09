# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Windows auto-clicker (`pyautogui`) for the Firestone game. `src/main.py` is a Tk UI (global hotkey Ctrl+Alt+W toggles clicking; per-feature settings tabs). On startup it locates the game window via `src/game_window.py`: multi-scale, alpha-masked OpenCV template matching of the Battle Pass / Events icons (`input_data/detection/`), searching windows titled "Firestone" first, then the whole multi-monitor desktop; the containing window comes from `WindowFromPoint`. Threshold 0.65 was tuned on the real game in Chrome (in-game ≈0.78–0.80, elsewhere ≤0.51). No tests or linter yet. Git repo: public, `github.com/norby7f/firestone_clicker`.

The process is per-monitor DPI aware (set at the top of `main.py`, before importing pyautogui); without it, screenshot vs. cursor/window coordinates disagree on mixed-DPI multi-monitor setups. Detection also yields the game **canvas** (`GameWindow.canvas`: estimated from the icon's position/scale via `ICON_ON_CANVAS`, then snapped to the flat page background).

Navigation (`src/navigation.py`) clicks fixed positions from `config/navigation.toml`: `[buttons]` are `[x, y]` fractions of the canvas, `[routes]` are button sequences shown as buttons in the main window. Ctrl+Alt+P copies the cursor's canvas fraction to the clipboard for adding buttons. Game quirks: clicks only register after hovering first (`timing.hover`); the shared Exit (X) spot is the Settings gear on the main screen, so a route with one Exit too many opens Settings. The frozen exe reads `config/navigation.toml` next to itself (copied from the bundled default on first run).

The main window's **Status** section (`App.set_status(key, text, seconds=None, done_text=None)`) lists entries, optionally with a live countdown. Toggling the clicker on runs `src/expeditions.py`: opens Guild > Expeditions, reads the popup with Windows' built-in OCR (`src/ocr.py`, `winrt` packages, needs an English OCR language in Windows), clicks the top-most green "Start expedition" (grey = disabled while one runs) and re-reads, then closes. Status shows the running expedition's countdown and, when nothing is pending, an "Expeditions reset in" countdown. Windows OCR often skips white game text (buttons, timers), hence the white-pixel mask pass and the per-timer retry variants; its misreads are garbage rather than wrong digits, so the first strict `H:MM:SS` match is trusted.

## Commands (PowerShell)

- Run from source: `.\run.ps1` (args are forwarded to `src\main.py`)
- Build single-file exe: `.\build.ps1` → `dist\firestone_clicker.exe` (PyInstaller; build/spec files go to `.tools\build`)
- Add a dependency: `. .\env.ps1; uv add <pkg>` (dev deps: `uv add --group dev <pkg>`)

## Game data

- `input_data/<category>/` (library, alchemist, oracle, expeditions, map, heroes, guardians, war_machines, currencies): PNG icons + `<category>.md` (readable) + `<category>.json` (structured). Some PNGs (e.g. `library/fist_fight.png`, `oracle/*.png`, the original 5 currencies + `currencies.md`) are hand-made in-game screenshot crops, not game sprites.
- `raw_data/game_extract/`: **local only, gitignored** (public repo; it's the publisher's assets) except `scripts/`. Full dump from the (since uninstalled) game client — all ~4.4k sprites, English localization (`localization_en.json`), hero/ability data, and the extraction scripts (`scripts/build_input_data.py` regenerates `input_data` from this archive). Stats/progression values are server-side and not in the client.
- `input_data/library/firestone_trees.{md,json}`: Firestone research trees 1–21 + cyclic A/B/C (columns, max levels, effects, unlock rules, durations), from the fandom wiki (raw wikitext in `raw_data/game_extract/wiki/`, rebuilt by `scripts/build_library_trees.py`). Wiki uses some old research names; they're mapped to current game names (`wiki_name` keeps the original).

## Toolchain layout

Everything is self-contained in the project folder so nothing touches the global system. `env.ps1` (dot-sourced by `run.ps1`/`build.ps1`) points uv at:
- `.tools\` — the bundled `uv.exe` plus the managed Python (3.13) install dir and uv cache
- `.venv\` — project virtualenv

`uv` is not expected on PATH; always dot-source `env.ps1` first (`. .\env.ps1`) before running `uv` directly. `.tools/`, `.venv/`, and `dist/` are gitignored. Python is pinned `>=3.12,<3.14` in `pyproject.toml`; the project is `package = false` (scripts, not an installable package).
