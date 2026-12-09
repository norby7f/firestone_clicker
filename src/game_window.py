"""Locate the Firestone game window: the Steam client's own window, or a browser tab (Kongregate).

Detection tries, in order:
1. Native (Steam) window, recognized by process / window class. Its client area *is* the game canvas,
   so no image matching is needed and it works whatever screen the game shows.
2. Browser windows whose title names the game: the canvas is the 16:9 block framed by flat page
   background (canvas_from_background; works on any game screen), else icon matching as below.
   Then other windows titled like the game, by icon only.
3. The whole multi-monitor desktop, by icon.

Icon matching: the game can have any size, so each icon is template-matched at a range of scales
(coarse pass on a downscaled screenshot, then a fine pass around the best hit). The icon sprites'
transparent pixels are masked out so the button background doesn't matter. From the icon's position
and scale the game canvas is estimated, then its edges are snapped to the flat page background.

The canvas is stored relative to the window's client area, and GameWindow.prepare() (called before
every click sequence) brings the window to the front and follows it when it moves or resizes.

Coordinates are physical screen pixels: the process must be per-monitor DPI aware (main.py sets
that up), otherwise screenshots and window/cursor coordinates disagree on mixed-DPI multi-monitor setups.
"""
import ctypes
import ctypes.wintypes as wt
import os
import time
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

# Window identification (process names lower-case). The Steam build is a Unity game; its exe name and
# window class haven't been verified on a real install yet.
NATIVE_EXES = {"firestone.exe"}
NATIVE_CLASS = "UnityWndClass"
BROWSER_EXES = {"chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "vivaldi.exe"}
# Kongregate tab: "Firestone Idle RPG – Play Instantly Online | Kongregate - Google Chrome". The browser
# window title only shows the active tab. Plain "firestone" would also hit e.g. Discord or GitHub pages.
BROWSER_TITLE_HINT = "firestone idle rpg"
TITLE_HINT = "firestone"  # other windows titled like this are searched before the whole desktop

# Where each icon sits on the game canvas: (left, top) of the matched icon as a fraction of the canvas,
# and canvas width per unit of match scale. Measured on Kongregate (1600x900 canvas at (151, 173);
# Battle Pass matched at (441, 947) scale 1.097, Events at (577, 942) scale 0.804).
ICON_ON_CANVAS = {"Battle Pass": (0.18125, 0.86, 1458.0), "Events": (0.26625, 0.8544, 1989.3)}
CANVAS_ASPECT = 16 / 9
ASPECT_TOLERANCE = 0.02  # native window: warn when the client area's aspect is further off 16:9 than this
CANVAS_SNAP = 0.04  # search +-4% of the canvas width around each estimated edge for the page background
FLAT_PTP = 3  # max per-channel spread along a line for it to count as flat page background
# Browser canvas by page background (canvas_from_background): the background colour must cover this share
# of the window, and the canvas be at least this tall; an edge needs BG_EDGE_RUN background pixels outside
# it; gaps up to BG_ROW_GAP rows are tolerated (an edge pixel may happen to match the background).
BG_MIN_SHARE = 0.05
BG_MIN_HEIGHT = 200
BG_EDGE_RUN = 8
BG_EDGE_CANDIDATES = 4  # strongest left/right edge columns tried in pairs
BG_EDGE_SNAP, BG_EDGE_SHARE = 4, 0.2  # final edge: outermost column within 4 px with >= 20% of the transitions
BG_ROW_GAP = 10
BG_CORNER = 20  # rounded canvas corners: the true top edge is searched this many rows above the row band

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetForegroundWindow.restype = wt.HWND
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
GA_ROOT = 2
SW_RESTORE = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

Rect = tuple[int, int, int, int]  # left, top, right, bottom


class GameLost(RuntimeError):
    """The game window is gone or can't be used right now (closed, minimized, tab switched, ...)."""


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
class WindowInfo:
    hwnd: int
    title: str
    cls: str
    exe: str  # process image name, lower-case ("" if not accessible)


@dataclass
class GameWindow:
    hwnd: int  # top-level window (0 if unknown: then the canvas is fixed screen coordinates)
    title: str
    kind: str  # "native" (Steam window), "browser", or "window" (anything else)
    client: Rect  # the window's client area in screen coordinates, as of the last refresh
    offset: Rect  # game canvas relative to the client area's top-left
    matches: list[IconMatch] = field(default_factory=list)
    icon_dir: Path | None = None  # for re-detecting after a resize (browser)

    @property
    def canvas(self) -> Rect:
        """Game canvas in screen coordinates."""
        cl, ct = self.client[:2]
        l, t, r, b = self.offset
        return l + cl, t + ct, r + cl, b + ct

    @property
    def aspect_ok(self) -> bool:
        l, t, r, b = self.offset
        return abs((r - l) / max(1, b - t) / CANVAS_ASPECT - 1) <= ASPECT_TOLERANCE

    def point(self, fx: float, fy: float) -> tuple[int, int]:
        """Screen coordinates of a point given as fractions of the canvas ([0, 0] top-left, [1, 1] bottom-right)."""
        l, t, r, b = self.canvas
        return round(l + fx * (r - l)), round(t + fy * (b - t))

    def fraction(self, x: int, y: int) -> tuple[float, float]:
        """Inverse of point(): screen coordinates -> fractions of the canvas."""
        l, t, r, b = self.canvas
        return (x - l) / max(1, r - l), (y - t) / max(1, b - t)

    def refresh(self):
        """Follow the window: a move shifts the canvas; a resize recomputes it (native) or re-detects the
        icon inside the window (otherwise; needs the game's main screen). Raises GameLost."""
        if not self.hwnd:
            return
        if not user32.IsWindow(self.hwnd):
            raise GameLost("game window was closed")
        if user32.IsIconic(self.hwnd):
            raise GameLost("game window is minimized")
        title = window_title(self.hwnd)
        if self.kind == "browser" and BROWSER_TITLE_HINT in self.title.lower() \
                and BROWSER_TITLE_HINT not in title.lower():
            raise GameLost("the Firestone tab isn't the active browser tab")
        client = client_rect(self.hwnd)
        size = client[2] - client[0], client[3] - client[1]
        old_size = self.client[2] - self.client[0], self.client[3] - self.client[1]
        if size == old_size:
            self.client = client  # at most moved
            return
        if self.kind == "native":
            self.client, self.offset = client, (0, 0, *size)
            return
        found = None
        if self.icon_dir is not None:
            screen, origin = grab_screen()
            found = _search_window(screen, origin, self.hwnd, client, self.icon_dir,
                                   background=self.kind == "browser")
        if found is None:
            raise GameLost("game window was resized: show the game's main screen and press Retry")
        self.client, self.offset, self.matches = found.client, found.offset, found.matches

    def activate(self):
        """Restore and bring the game window to the front, so clicks can't land in a window covering it."""
        if not self.hwnd or not user32.IsWindow(self.hwnd):
            return
        if user32.IsIconic(self.hwnd):
            user32.ShowWindow(self.hwnd, SW_RESTORE)
            time.sleep(0.5)  # restore animation
        if user32.GetForegroundWindow() == self.hwnd:
            return
        if not user32.SetForegroundWindow(self.hwnd):
            # Foreground lock: borrow the current foreground thread's input state, then try again.
            fg_thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
            me = kernel32.GetCurrentThreadId()
            user32.AttachThreadInput(me, fg_thread, True)
            try:
                user32.BringWindowToTop(self.hwnd)
                user32.SetForegroundWindow(self.hwnd)
            finally:
                user32.AttachThreadInput(me, fg_thread, False)
        time.sleep(0.2)  # let it repaint before we click or screenshot

    def prepare(self):
        """Call before a click sequence: bring the window up, then update the canvas. Raises GameLost."""
        self.activate()
        self.refresh()


# --- Win32 helpers -----------------------------------------------------------------------------------

def window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def client_rect(hwnd: int) -> Rect:
    r = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    p = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y, p.x + r.right, p.y + r.bottom


def process_exe(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wt.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return ""
        return buf.value.rsplit("\\", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(h)


def window_info(hwnd: int) -> WindowInfo:
    cls = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, cls, len(cls))
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return WindowInfo(hwnd, window_title(hwnd), cls.value, process_exe(pid.value))


def top_windows() -> list[WindowInfo]:
    """Visible, non-minimized, titled top-level windows of other processes, front to back."""
    hwnds = []
    pid = wt.DWORD()

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd) and user32.GetWindowTextLengthW(hwnd):
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != os.getpid():
                hwnds.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return [window_info(h) for h in hwnds]


def window_at(x: int, y: int) -> int:
    """Top-level window at a screen point (0 if none)."""
    hwnd = user32.WindowFromPoint(wt.POINT(x, y))
    if not hwnd:
        return 0
    return user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def is_native(w: WindowInfo) -> bool:
    return w.exe in NATIVE_EXES or (w.cls == NATIVE_CLASS and TITLE_HINT in w.title.lower())


def kind_of(w: WindowInfo) -> str:
    if is_native(w):
        return "native"
    return "browser" if w.exe in BROWSER_EXES else "window"


# --- Icon matching -----------------------------------------------------------------------------------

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


def find_canvas_in(screen: np.ndarray, icon_dir: Path,
                   origin: tuple[int, int] = (0, 0)) -> tuple[IconMatch, Rect] | None:
    """Search one BGR image whose top-left pixel is at screen coordinates `origin`; returns the first icon
    found (either is enough) and the game canvas, both in screen coordinates."""
    for name in ICONS:
        m = find_icon(screen, name, icon_dir)
        if m:
            m.x += origin[0]
            m.y += origin[1]
            return m, locate_canvas(screen, origin, m)
    return None


def _crop(screen: np.ndarray, origin: tuple[int, int], rect: Rect) -> tuple[np.ndarray, tuple[int, int]] | None:
    """Part of the desktop screenshot covering `rect` (screen coordinates), with its origin; None if tiny."""
    sh, sw = screen.shape[:2]
    x0, y0 = max(0, rect[0] - origin[0]), max(0, rect[1] - origin[1])
    x1, y1 = min(sw, rect[2] - origin[0]), min(sh, rect[3] - origin[1])
    if x1 - x0 <= 50 or y1 - y0 <= 50:
        return None
    return screen[y0:y1, x0:x1], (origin[0] + x0, origin[1] + y0)


def _game_from_match(m: IconMatch, canvas: Rect, icon_dir: Path, hwnd: int = 0) -> GameWindow:
    """GameWindow for an icon match; the window is the one under the icon unless given."""
    hwnd = hwnd or window_at(*m.center)
    if not hwnd:
        return GameWindow(0, "", "window", (0, 0, 0, 0), canvas, [m], icon_dir)
    info = window_info(hwnd)
    client = client_rect(hwnd)
    offset = (canvas[0] - client[0], canvas[1] - client[1], canvas[2] - client[0], canvas[3] - client[1])
    return GameWindow(hwnd, info.title, kind_of(info), client, offset, [m], icon_dir)


def canvas_from_background(img: np.ndarray, origin: tuple[int, int] = (0, 0)) -> Rect | None:
    """Game canvas in a browser page, without needing any icon (so on any game screen): the tallest band
    of rows that go from flat page background into content at the same column (left edge) and back to
    background at the same column (right edge), if it's 16:9.

    The page background is the image's most common colour. Returns screen coordinates, or None (e.g. a
    fullscreen tab, which has no page background).
    """
    ih, iw = img.shape[:2]
    packed = (img[..., 0].astype(np.int32) << 16) | (img[..., 1].astype(np.int32) << 8) | img[..., 2]
    vals, counts = np.unique(packed, return_counts=True)
    if counts.max() < BG_MIN_SHARE * packed.size or iw <= 2 * BG_EDGE_RUN:
        return None
    bg = int(vals[counts.argmax()])
    bgc = np.array([(bg >> 16) & 255, (bg >> 8) & 255, bg & 255], np.int16)
    content = (np.abs(img.astype(np.int16) - bgc).max(axis=2) > FLAT_PTP)
    left, right = _edges(content)

    def near(edges: np.ndarray, x: int) -> np.ndarray:
        return edges[:, max(0, x - 2):x + 3].any(axis=1)

    def band(l: int, r: int) -> tuple[int, int] | None:
        """Top/bottom of the longest run of rows with both edges (small gaps allowed: an edge pixel may
        happen to match the background)."""
        rows = np.flatnonzero(near(left, l) & near(right, r))
        if not len(rows):
            return None
        breaks = np.flatnonzero(np.diff(rows) > BG_ROW_GAP)
        starts, ends = np.r_[0, breaks + 1], np.r_[breaks, len(rows) - 1]
        i = int(np.argmax(rows[ends] - rows[starts]))
        return int(rows[starts[i]]), int(rows[ends[i]]) + 1

    # Other page elements (scrollbar, side panels) have edges too: try the strongest few columns on each
    # side and keep the largest 16:9 block they frame.
    lefts = np.argsort(left.sum(axis=0))[::-1][:BG_EDGE_CANDIDATES]
    rights = np.argsort(right.sum(axis=0))[::-1][:BG_EDGE_CANDIDATES]
    best = None
    for l in map(int, lefts):
        for r in map(int, rights):
            if r - l < BG_MIN_HEIGHT or not (tb := band(l, r)):
                continue
            t, b = tb
            w, h = r - l, b - t
            if h >= BG_MIN_HEIGHT and abs(w / h / CANVAS_ASPECT - 1) <= ASPECT_TOLERANCE \
                    and (best is None or w * h > (best[2] - best[0]) * (best[3] - best[1])):
                best = l, t, r, b
    if best is None:
        return None
    # The canvas has rounded corners, so that band starts/ends a few rows inside it: take the top edge from
    # the columns (middle half of the canvas) instead, and the height from the exact width, since the
    # bottom may touch other page elements (Kongregate's game bar) with no background in between.
    l, t0, r, _ = best
    # Dark game pixels along the border push some rows' edges inward; the true edge is the outermost
    # column nearby that still has a good share of the transitions.
    lc, rc = left.sum(axis=0), right.sum(axis=0)
    l = min(x for x in range(max(0, l - BG_EDGE_SNAP), l + 1) if lc[x] >= BG_EDGE_SHARE * lc[l])
    r = max(x for x in range(r, min(iw, r + BG_EDGE_SNAP + 1)) if rc[x] >= BG_EDGE_SHARE * rc[r])
    top, _ = _edges(content[:, l + (r - l) // 4:r - (r - l) // 4].T)  # top[x, y]: background above row y
    counts = top.sum(axis=0)
    lo = max(0, t0 - BG_CORNER)
    t = lo + int(counts[lo:t0 + 1].argmax()) if counts[lo:t0 + 1].any() else t0
    b = t + round((r - l) / CANVAS_ASPECT)
    return l + origin[0], t + origin[1], r + origin[0], b + origin[1]


def _edges(content: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Background/content transitions along each row of a content mask (True = not page background).
    left[y, x]: columns x-k .. x-1 are background and x is content; right[y, x]: x-1 is content and
    x .. x+k-1 are background (x is the exclusive end), with k = BG_EDGE_RUN."""
    k = BG_EDGE_RUN
    ih, iw = content.shape
    left, right = np.zeros_like(content), np.zeros_like(content)
    if iw <= k:
        return left, right
    cs = np.zeros((ih, iw + 1), np.int32)
    np.cumsum(~content, axis=1, out=cs[:, 1:])
    bg_run = cs[:, k:] - cs[:, :-k]  # bg_run[:, x] = background pixels in columns x .. x+k-1
    left[:, k:] = (bg_run[:, :iw - k] == k) & content[:, k:]
    right[:, 1:iw - k + 1] = (bg_run[:, 1:] == k) & content[:, :iw - k]
    return left, right


def _shows(hwnd: int, x: int, y: int) -> bool:
    """Whether `hwnd` is what's visible at a screen point (this app's own windows don't count as covering)."""
    top = window_at(x, y)
    if top == hwnd:
        return True
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(top, ctypes.byref(pid))
    return pid.value == os.getpid()


def _search_window(screen: np.ndarray, origin: tuple[int, int], hwnd: int, client: Rect,
                   icon_dir: Path, background: bool = False) -> GameWindow | None:
    """Look for the game inside one window's client area: first by page background (if `background`),
    then by icon. The hit must actually be in this window, not one covering it."""
    part = _crop(screen, origin, client)
    if part is None:
        return None
    if background:
        canvas = canvas_from_background(*part)
        if canvas and _shows(hwnd, (canvas[0] + canvas[2]) // 2, (canvas[1] + canvas[3]) // 2):
            info = window_info(hwnd)
            offset = (canvas[0] - client[0], canvas[1] - client[1], canvas[2] - client[0], canvas[3] - client[1])
            return GameWindow(hwnd, info.title, kind_of(info), client, offset, [], icon_dir)
    found = find_canvas_in(part[0], icon_dir, part[1])
    if found is None or not _shows(hwnd, *found[0].center):
        return None
    return _game_from_match(*found, icon_dir, hwnd)


def find_game(icon_dir: Path) -> GameWindow | None:
    """Find the game: native window first, then titled browser/other windows, then the whole desktop."""
    windows = top_windows()
    for w in windows:
        if is_native(w):
            client = client_rect(w.hwnd)
            return GameWindow(w.hwnd, w.title, "native", client,
                              (0, 0, client[2] - client[0], client[3] - client[1]))

    screen, origin = grab_screen()
    browsers = [w for w in windows if w.exe in BROWSER_EXES and BROWSER_TITLE_HINT in w.title.lower()]
    others = [w for w in windows if w not in browsers and TITLE_HINT in w.title.lower()]
    for w in browsers + others:
        game = _search_window(screen, origin, w.hwnd, client_rect(w.hwnd), icon_dir, background=w in browsers)
        if game:
            return game
    found = find_canvas_in(screen, icon_dir, origin)
    return _game_from_match(*found, icon_dir) if found else None


def locate_canvas(screen: np.ndarray, origin: tuple[int, int], m: IconMatch) -> Rect:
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
