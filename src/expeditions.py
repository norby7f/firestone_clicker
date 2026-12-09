"""Guild expeditions: open the popup, read it with OCR, start the first pending expedition, close it again.

The popup (measured on the 1600x900 Kongregate canvas):
- "Expeditions will be renewed in: <time>" bar at the top
- "Current Expedition" section (only while one runs): name, countdown bar, Claim / cancel buttons
- "Pending Expeditions" list: name, "Real time <duration>", rewards, "Start expedition" button (green when
  startable, grey while another expedition runs); an empty list reads "There are no pending expeditions."

Windows OCR reads the dark text well but often skips white text (button labels, timers) on the colored game
background, so there's a second pass over a white-pixels-only mask, and timers that are still missing are
retried on their own crop with several preprocessing variants (misreads come out as garbage, not wrong digits,
so the first strict H:MM:SS match is trusted).
"""
import itertools
import re
import time
from dataclasses import dataclass

import numpy as np
import pyautogui
from PIL import Image, ImageGrab, ImageOps

import navigation
import ocr
from game_window import GameWindow

OPEN = ["guild", "expeditions"]  # from the main screen
CLOSE = ["exit", "exit"]  # popup, then the Guild screen
POPUP = (0.18, 0.02, 0.82, 0.98)  # the expeditions popup on the canvas (fractions), keeps the Guild map out of OCR
OCR_CANVAS_WIDTH = 1600  # screenshots are scaled to this canvas width; pixel sizes below are at this scale
WHITE = 215  # min channel value of the white-text mask
ICONS_X = 530  # reward icons start here (popup-crop x); expedition names / timers are left of it

# OCR look-alikes inside a timer
DIGIT_FIXES = str.maketrans({"O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "|": "1", "S": "5", ".": ":"})
TIMER = r"(?:(\d+)\s*d\s*)?([\dOoDIl|S]{1,2}(?:\s*[:.]\s*[\dOoDIl|S]{2}){1,2})"
RENEW_RE = re.compile(r"renewed\s+in\s*:?\s*" + TIMER, re.IGNORECASE)
STRICT_TIMER_RE = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
# Timer-crop retries, best first: (white threshold, scale, padding). Tuned on real popup screenshots.
TIMER_VARIANTS = [(150, 1.5, 10), (215, 1.0, 30), (150, 1.5, 30)] + [
    v for v in itertools.product((150, 170, 190, 215, 130), (1.0, 1.25, 1.5, 1.75), (10, 20, 30))
    if v not in ((150, 1.5, 10), (215, 1.0, 30), (150, 1.5, 30))
]


@dataclass
class ExpeditionStatus:
    pending: bool | None  # True: expeditions listed; False: none; None: couldn't tell (popup not found)
    renew_in: int | None  # seconds until the expeditions are renewed, if it could be read
    current: bool = False  # an expedition is running ("Current Expedition" section)
    current_left: int | None = None  # its remaining seconds, if readable
    start_button: tuple[int, int] | None = None  # first green "Start expedition" (image px of the read screenshot)
    started: bool = False  # set by check() when it clicked "Start expedition"
    text: str = ""  # everything OCR read in the popup, for diagnostics


def to_seconds(parts: list[int], days: int = 0) -> int:
    seconds = 0
    for p in parts:  # M:SS or H:MM:SS
        seconds = seconds * 60 + p
    return days * 86400 + seconds


def parse_renewal(text: str) -> int | None:
    """Seconds from "...renewed in: [Nd ][H:]MM:SS", or None."""
    m = RENEW_RE.search(text)
    if not m:
        return None
    parts = re.split(r"\s*:\s*", m.group(2).translate(DIGIT_FIXES).replace(" ", ""))
    return to_seconds([int(p) for p in parts], int(m.group(1) or 0))


def parse_timer(text: str) -> int | None:
    """Seconds if `text` is exactly a [H:]MM:SS timer (after fixing 'o' for '0'), else None."""
    m = STRICT_TIMER_RE.fullmatch(text.replace(" ", "").replace("o", "0").replace("O", "0"))
    return to_seconds([int(g) for g in m.groups() if g is not None]) if m else None


def white_mask(img: Image.Image, threshold: int = WHITE) -> Image.Image:
    """White text -> black on white, everything else dropped."""
    a = np.asarray(img.convert("RGB"))
    return Image.fromarray(np.where(a.min(axis=2) > threshold, 0, 255).astype(np.uint8))


def read_timer(img: Image.Image, box: tuple[int, int, int, int]) -> int | None:
    """Read a lone white timer inside `box`, trying preprocessing variants until one gives a clean H:MM:SS."""
    crop = img.crop(box)
    for threshold, scale, pad in TIMER_VARIANTS:
        m = white_mask(crop, threshold)
        m = m.resize((round(m.width * scale), round(m.height * scale)), Image.LANCZOS)
        seconds = parse_timer("".join(line.text for line in ocr.read_lines(ImageOps.expand(m, pad, fill=255))))
        if seconds is not None:
            return seconds
    return None


def is_green(img: Image.Image, box: tuple[int, int, int, int], pad: int = 6) -> bool:
    """Is the (non-white) background around a text box green, i.e. an enabled game button?"""
    l, t, r, b = box
    px = np.asarray(img.convert("RGB").crop((l - pad, t - pad, r + pad, b + pad))).reshape(-1, 3).astype(int)
    px = px[px.min(axis=1) <= 190]
    if not len(px):
        return False
    red, green, blue = px.mean(axis=0)
    return green > red + 50 and green > blue + 50


def find(lines: list[ocr.Line], phrase: str) -> ocr.Line | None:
    return next((line for line in lines if phrase in line.text.lower()), None)


def read_popup(img: Image.Image) -> ExpeditionStatus:
    """Read a screenshot of the popup region (POPUP), scaled to OCR_CANVAS_WIDTH."""
    plain = ocr.read_lines(img)
    white = ocr.read_lines(white_mask(img))
    text = "\n".join(line.text for line in plain)
    low = text.lower()
    if "no pending expeditions" in low:
        pending = False
    elif "pending expeditions" in low:
        pending = True
    else:
        return ExpeditionStatus(None, None, text=text)
    status = ExpeditionStatus(pending, parse_renewal(text), text=text)

    renew = find(plain, "renewed in")
    if status.renew_in is None and renew:
        l, t, r, b = renew.box
        status.renew_in = read_timer(img, (r + 4, t - 10, r + 200, b + 10))

    # Current expedition: between its heading and the "Pending Expeditions" heading.
    current = find(plain, "current expedition")
    if current:
        pending_head = find(plain, "pending expeditions")
        top, bottom = current.box[3], pending_head.box[1] if pending_head else img.height
        section = sorted((ln for ln in plain + white if top < ln.center[1] < bottom and ln.box[2] < ICONS_X),
                         key=lambda ln: ln.box[1])
        name = next((ln for ln in section if parse_timer(ln.text) is None and len(ln.text) > 3), None)
        status.current = True
        status.current_left = next((s for ln in section if (s := parse_timer(ln.text)) is not None), None)
        if status.current_left is None and name:
            l, t, r, b = name.box  # the countdown bar sits under the expedition's name
            status.current_left = read_timer(img, (l - 60, b + 15, r + 60, b + 60))

    # First startable expedition: top-most green "Start expedition" button.
    buttons = sorted((ln for ln in white if "start expedition" in ln.text.lower() and is_green(img, ln.box)),
                     key=lambda ln: ln.box[1])
    if buttons:
        status.start_button = buttons[0].center
    return status


def check(game: GameWindow, cfg: navigation.NavConfig, start: bool = True) -> ExpeditionStatus:
    """Open Guild > Expeditions from the main screen and read it; with `start`, click the first green
    "Start expedition" and re-read. Closes the popup and the Guild screen again afterwards."""
    missing = [b for b in OPEN + CLOSE if b not in cfg.buttons]
    if missing:
        raise ValueError(f"navigation.toml is missing button(s): {', '.join(missing)}")
    with navigation.mouse_lock:
        cursor = pyautogui.position()
        try:
            game.prepare()  # bring it to the front and follow moves/resizes; raises GameLost
            box = game.point(*POPUP[:2]) + game.point(*POPUP[2:])  # screen coordinates
            scale = OCR_CANVAS_WIDTH / max(1, game.canvas[2] - game.canvas[0])

            def grab() -> Image.Image:
                shot = ImageGrab.grab(bbox=box, all_screens=True)  # bbox is in screen coordinates
                return shot.resize((round(shot.width * scale), round(shot.height * scale)), Image.LANCZOS)

            navigation.click_buttons(game, cfg, OPEN)
            status = read_popup(grab())
            if start and status.start_button:
                x, y = status.start_button
                pyautogui.moveTo(round(box[0] + x / scale), round(box[1] + y / scale))
                time.sleep(cfg.hover)
                pyautogui.click()
                time.sleep(cfg.after_click)
                status = read_popup(grab())
                status.started = True
            navigation.click_buttons(game, cfg, CLOSE)
        finally:
            pyautogui.moveTo(*cursor)
    return status
