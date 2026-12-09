"""Locate the Firestone game window by finding the Battle Pass / Events icon on screen.

The game window can have any size, so each icon is template-matched at a range of scales
(coarse pass on a downscaled screenshot, then a fine pass around the best hit). The icon
sprites' transparent pixels are masked out so the button background doesn't matter.

From the icon's position and scale we also derive the game canvas (the area button positions in
the navigation config are relative to), then snap its edges to the flat page background around it.

Coordinates are physical screen pixels: the process must be per-monitor DPI aware (main.py sets
that up), otherwise screenshots and window/cursor coordinates disagree on mixed-DPI multi-monitor setups.
"""
import ctypes
import ctypes.wintypes as wt
import os
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageGrab

ICONS = {"Battle Pass": "battle_pass.png", "Events": "events.png"}
SCALES = np.geomspace(0.3, 1.6, 26)  # on-screen icon size relative to the sprite (~92 px)
COARSE = 0.5  # screenshot downscale for the coarse pass
MIN_TEMPLATE_PX = 14
# Match score (TM_CCOEFF_NORMED) needed to accept an icon. Measured on a real desktop (game in Chrome):
# in-game icons scored 0.78-0.80, best match anywhere else 0.33-0.51.
THRESHOLD = 0.65
TITLE_HINT = "firestone"  # windows whose title contains this are searched first

# Where each icon sits on the game canvas: (left, top) of the matched icon as a fraction of the canvas,
# and canvas width per unit of match scale. Measured on Kongregate (1600x900 canvas at (151, 173);
# Battle Pass matched at (441, 947) scale 1.097, Events at (577, 942) scale 0.804).
ICON_ON_CANVAS = {"Battle Pass": (0.18125, 0.86, 1458.0), "Events": (0.26625, 0.8544, 1989.3)}
CANVAS_ASPECT = 16 / 9
CANVAS_SNAP = 0.04  # search +-4% of the canvas width around each estimated edge for the page background
FLAT_PTP = 3  # max per-channel spread along a line for it to count as flat page background

user32 = ctypes.windll.user32
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
GA_ROOT = 2


@dataclass
class IconMatch:
    name: str
    score: float
    x: int  # top-left, screen coordinates
    y: int
    w: int
    h: int
    scale: float  # on-screen size relative to the sprite; a rough measure of the game's UI scale

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2


@dataclass
class GameWindow:
    hwnd: int
    title: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom (screen coordinates)
    matches: list[IconMatch] = field(default_factory=list)
    canvas: tuple[int, int, int, int] = (0, 0, 0, 0)  # game canvas, same format as rect

    def point(self, fx: float, fy: float) -> tuple[int, int]:
        """Screen coordinates of a point given as fractions of the canvas ([0, 0] top-left, [1, 1] bottom-right)."""
        l, t, r, b = self.canvas
        return round(l + fx * (r - l)), round(t + fy * (b - t))

    def fraction(self, x: int, y: int) -> tuple[float, float]:
        """Inverse of point(): screen coordinates -> fractions of the canvas."""
        l, t, r, b = self.canvas
        return (x - l) / max(1, r - l), (y - t) / max(1, b - t)


_templates: dict[str, tuple[np.ndarray, np.ndarray]] = {}


def _load(icon_dir: Path) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    if not _templates:
        for name, fn in ICONS.items():
            rgba = np.array(Image.open(icon_dir / fn).convert("RGBA"))
            bgr = cv2.cvtColor(rgba[..., :3], cv2.COLOR_RGB2BGR)
            mask = np.where(rgba[..., 3] > 128, 255, 0).astype(np.uint8)
            _templates[name] = (bgr, cv2.merge([mask, mask, mask]))
    return _templates


def _match(img: np.ndarray, tmpl: np.ndarray, mask: np.ndarray, s: float):
    h, w = tmpl.shape[:2]
    tw, th = round(w * s), round(h * s)
    if min(tw, th) < MIN_TEMPLATE_PX or tw > img.shape[1] or th > img.shape[0]:
        return None
    t = cv2.resize(tmpl, (tw, th), interpolation=cv2.INTER_AREA)
    m = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_NEAREST)
    res = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED, mask=m)
    res[~np.isfinite(res)] = -1
    _, score, _, loc = cv2.minMaxLoc(res)
    return score, loc, (tw, th)


def find_icon(screen: np.ndarray, name: str, icon_dir: Path) -> IconMatch | None:
    """Best match of one icon in a BGR screenshot (image coordinates), or None if below THRESHOLD."""
    tmpl, mask = _load(icon_dir)[name]
    small = cv2.resize(screen, None, fx=COARSE, fy=COARSE, interpolation=cv2.INTER_AREA)
    best = None
    for s in SCALES:
        r = _match(small, tmpl, mask, s * COARSE)
        if r and (best is None or r[0] > best[0]):
            best = (r[0], r[1], s)
    if best is None:
        return None
    # Fine pass at full resolution around the coarse hit.
    _, (cx, cy), s0 = best
    th, tw = tmpl.shape[:2]
    pad = round(max(tw, th) * s0 * 0.6)
    x0, y0 = max(0, round(cx / COARSE) - pad), max(0, round(cy / COARSE) - pad)
    x1 = min(screen.shape[1], round(cx / COARSE + tw * s0) + pad)
    y1 = min(screen.shape[0], round(cy / COARSE + th * s0) + pad)
    roi = screen[y0:y1, x0:x1]
    fine = None
    for s in np.linspace(s0 * 0.9, s0 * 1.1, 9):
        r = _match(roi, tmpl, mask, s)
        if r and (fine is None or r[0] > fine[0]):
            fine = (*r, s)
    if fine is None or fine[0] < THRESHOLD:
        return None
    score, (lx, ly), (w, h), s = fine
    return IconMatch(name, float(score), x0 + lx, y0 + ly, w, h, float(s))


def grab_screen() -> tuple[np.ndarray, tuple[int, int]]:
    """Screenshot of all monitors as BGR, plus the screen coordinates of its top-left pixel."""
    img = ImageGrab.grab(all_screens=True).convert("RGB")
    origin = (user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR), origin


def window_at(x: int, y: int) -> tuple[int, str, tuple[int, int, int, int]] | None:
    hwnd = user32.WindowFromPoint(wt.POINT(x, y))
    if not hwnd:
        return None
    hwnd = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, len(buf))
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return hwnd, buf.value, (r.left, r.top, r.right, r.bottom)


def titled_windows(hint: str = TITLE_HINT) -> list[tuple[int, int, int, int]]:
    """Rects of visible top-level windows whose title contains `hint` (excluding this process's windows)."""
    rects = []
    pid = wt.DWORD()

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, len(buf))
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if hint in buf.value.lower() and pid.value != os.getpid():
                r = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                rects.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumWindows(cb, 0)
    return rects


def find_game(icon_dir: Path) -> GameWindow | None:
    """Find the game by its Battle Pass / Events icon; returns the window containing it, or None.

    Windows titled like the game are searched first (fast); then the whole desktop.
    """
    screen, origin = grab_screen()
    sh, sw = screen.shape[:2]
    regions = []
    for l, t, r, b in titled_windows():
        x0, y0 = max(0, l - origin[0]), max(0, t - origin[1])
        x1, y1 = min(sw, r - origin[0]), min(sh, b - origin[1])
        if x1 - x0 > 50 and y1 - y0 > 50:
            regions.append((x0, y0, x1, y1))
    regions.append((0, 0, sw, sh))
    for x0, y0, x1, y1 in regions:
        game = find_game_in(screen[y0:y1, x0:x1], icon_dir, (origin[0] + x0, origin[1] + y0))
        if game:
            return game
    return None


def find_game_in(screen: np.ndarray, icon_dir: Path, origin: tuple[int, int] = (0, 0)) -> GameWindow | None:
    """Search one BGR image whose top-left pixel is at screen coordinates `origin`."""
    matches = []
    for name in ICONS:  # either icon is enough; stop at the first one found
        m = find_icon(screen, name, icon_dir)
        if m:
            m.x += origin[0]
            m.y += origin[1]
            matches.append(m)
            break
    if not matches:
        return None
    canvas = locate_canvas(screen, origin, matches[0])
    win = window_at(*matches[0].center)
    if win is None:
        return GameWindow(0, "", (0, 0, 0, 0), matches, canvas)
    return GameWindow(*win, matches, canvas)


def locate_canvas(screen: np.ndarray, origin: tuple[int, int], m: IconMatch) -> tuple[int, int, int, int]:
    """Game canvas (screen coordinates): estimated from the icon match, then snapped to the page background.

    Edges that can't be snapped (e.g. fullscreen, where the canvas runs into the screen edge) keep the estimate.
    """
    fx, fy, w_per_scale = ICON_ON_CANVAS[m.name]
    w = m.scale * w_per_scale
    h = w / CANVAS_ASPECT
    l, t = m.x - fx * w, m.y - fy * h
    est = [round(l), round(t), round(l + w), round(t + h)]
    # Snap in image coordinates.
    ox, oy = origin
    l, t, r, b = est[0] - ox, est[1] - oy, est[2] - ox, est[3] - oy
    ih, iw = screen.shape[:2]
    pad = max(4, round((r - l) * CANVAS_SNAP))
    mid_y = slice(max(0, t + (b - t) // 4), min(ih, b - (b - t) // 4))
    mid_x = slice(max(0, l + (r - l) // 4), min(iw, r - (r - l) // 4))

    def flat_col(x: int) -> bool:
        return 0 <= x < iw and int(np.ptp(screen[mid_y, x], axis=0).max()) <= FLAT_PTP

    def flat_row(y: int) -> bool:
        return 0 <= y < ih and int(np.ptp(screen[y, mid_x], axis=0).max()) <= FLAT_PTP

    def snap(edge: int, flat, start: bool) -> int | None:
        """Boundary nearest to `edge` between flat background (outside) and the canvas (inside)."""
        for v in sorted(range(edge - pad, edge + pad + 1), key=lambda v: abs(v - edge)):
            outside, inside = (v - 1, v) if start else (v, v - 1)
            if flat(outside) and not flat(inside):
                return v
        return None

    sl, sr = snap(l, flat_col, True), snap(r, flat_col, False)
    st, sb = snap(t, flat_row, True), snap(b, flat_row, False)
    if sl is not None and sr is not None:
        l, r = sl, sr
    if st is not None and sb is not None:
        t, b = st, sb
    elif sl is not None and sr is not None:  # width is exact now; derive height from it, keeping the icon's row
        h = (r - l) / CANVAS_ASPECT
        t = round(m.y - oy - fy * h)
        b = round(t + h)
    return l + ox, t + oy, r + ox, b + oy
