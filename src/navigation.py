"""Click through the game's screens using fixed button positions from config/navigation.toml.

Positions are fractions of the game canvas (see GameWindow.point), so no image matching is needed
per click: the canvas is located once (game detection), kept up to date by GameWindow.prepare() at the
start of each click sequence, and every button is computed from it.
"""
import threading
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pyautogui

from game_window import GameWindow

# The autoclicker and route runs share the mouse; whoever holds this owns it.
mouse_lock = threading.Lock()


@dataclass
class NavConfig:
    buttons: dict[str, tuple[float, float]]
    routes: dict[str, list[str]]
    hover: float = 0.3
    after_click: float = 2.5


def load_config(path: Path) -> NavConfig:
    """Parse and validate the config; raises ValueError with a readable message on problems."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ValueError(f"{path.name}: {e}") from e
    buttons: dict[str, tuple[float, float]] = {}
    for name, pos in data.get("buttons", {}).items():
        if not (isinstance(pos, list) and len(pos) == 2 and all(isinstance(v, (int, float)) for v in pos)):
            raise ValueError(f"{path.name}: button '{name}' must be [x, y]")
        buttons[name] = (float(pos[0]), float(pos[1]))
    routes: dict[str, list[str]] = {}
    for name, steps in data.get("routes", {}).items():
        if not (isinstance(steps, list) and steps and all(isinstance(s, str) for s in steps)):
            raise ValueError(f"{path.name}: route '{name}' must be a non-empty list of button names")
        unknown = [s for s in steps if s not in buttons]
        if unknown:
            raise ValueError(f"{path.name}: route '{name}' uses unknown button(s): {', '.join(unknown)}")
        routes[name] = steps
    timing = data.get("timing", {})
    return NavConfig(buttons, routes, float(timing.get("hover", 0.3)), float(timing.get("after_click", 2.5)))


def click_buttons(game: GameWindow, cfg: NavConfig, buttons: list[str]):
    """Hover-click each named button in order. The caller must hold mouse_lock."""
    for button in buttons:
        pyautogui.moveTo(*game.point(*cfg.buttons[button]))
        time.sleep(cfg.hover)
        pyautogui.click()
        time.sleep(cfg.after_click)


def run_route(game: GameWindow, cfg: NavConfig, route: str):
    """Click each button of `route` in order, then put the cursor back where it was."""
    with mouse_lock:
        start = pyautogui.position()
        try:
            game.prepare()  # bring it to the front and follow moves/resizes; raises GameLost
            click_buttons(game, cfg, cfg.routes[route])
        finally:
            pyautogui.moveTo(*start)
