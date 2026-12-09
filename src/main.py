import ctypes
import ctypes.wintypes as wt

# Physical pixels everywhere (screenshots, window rects, cursor). Must run before pyautogui is imported:
# it would make the process only system-DPI aware, which skews coordinates on mixed-DPI multi-monitor setups.
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2

import queue
import shutil
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk

import pyautogui
from PIL import Image, ImageTk

import expeditions
import navigation
from game_window import GameLost, GameWindow, find_game

HOTKEY_MODS = 0x0002 | 0x0001 | 0x4000  # MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
# Global shortcuts: id -> (virtual key, label, event sent to the UI thread)
HOTKEYS = {
    1: (ord("W"), "Ctrl+Alt+W", "toggle"),  # toggle the clicker
    2: (ord("P"), "Ctrl+Alt+P", "capture"),  # copy the cursor position (canvas fractions) for the nav config
}
HOTKEY_LABEL = HOTKEYS[1][1]
CAPTURE_LABEL = HOTKEYS[2][1]
CLICK_INTERVAL = 1.0  # seconds between clicks while enabled
# Bundled by PyInstaller under sys._MEIPASS, otherwise next to src/.
ROOT_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
# User-editable: next to the exe when frozen (seeded from the bundled default), else the project's config/.
APP_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else ROOT_DIR
NAV_CONFIG = APP_DIR / "config" / "navigation.toml"
CURRENCIES_DIR = ROOT_DIR / "input_data" / "currencies"
ORACLE_DIR = ROOT_DIR / "input_data" / "oracle"
DETECTION_DIR = ROOT_DIR / "input_data" / "detection"
ICON_SIZE = 28
ORACLE_ITEMS = ("Harmony", "Serenity", "Obedience", "Concentration")
ALCHEMIST_OPTIONS = (
    ("dragon_blood", "Use Dragon Blood"),
    ("strange_dust", "Use Strange Dust"),
    ("exotic_coin", "Use Exotic Coin"),
)
EXPEDITION_OPTIONS = ("Shortest first", "Longest first")
TABS = ("Alchemist", "Library", "Map", "Oracle", "Expeditions")  # per-section settings go here later
MAIN_MIN_WIDTH = 384

STATUS_FINDING = "#f1c40f"  # yellow
STATUS_FOUND = "#2ecc40"  # green
STATUS_NOT_FOUND = "#e74c3c"  # red
GAME_KINDS = {"native": "Steam window", "browser": "browser"}  # GameWindow.kind -> status bar wording
STATUS_MAX_CHARS = 52  # status bar text is one line; longer messages get truncated
STATUS_TICK_MS = 250  # how often the Status section's countdowns refresh

WM_HOTKEY = 0x0312
ROUTE_COLUMNS = 3

enabled = threading.Event()
events: queue.Queue[tuple[str, object]] = queue.Queue()  # (kind, payload) for the UI thread


def hotkey_listener():
    """Register the global hotkeys and forward presses to the UI thread."""
    user32 = ctypes.windll.user32
    failed = [label for hid, (vk, label, _) in HOTKEYS.items() if not user32.RegisterHotKey(None, hid, HOTKEY_MODS, vk)]
    if failed:
        events.put(("error", failed))
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY and msg.wParam in HOTKEYS:
            events.put((HOTKEYS[msg.wParam][2], None))


def load_nav_config() -> navigation.NavConfig:
    if not NAV_CONFIG.exists():  # first run of the exe: put an editable copy next to it
        NAV_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT_DIR / "config" / "navigation.toml", NAV_CONFIG)
    return navigation.load_config(NAV_CONFIG)


def route_worker(game: GameWindow, cfg: navigation.NavConfig, route: str):
    try:
        navigation.run_route(game, cfg, route)
        events.put(("route_done", route))
    except Exception as e:  # e.g. pyautogui fail-safe (cursor thrown into a screen corner)
        events.put(("route_error", f"{route}: {e}"))


def expedition_worker(game: GameWindow, cfg: navigation.NavConfig):
    try:
        events.put(("expeditions", expeditions.check(game, cfg)))
    except Exception as e:  # fail-safe, OCR unavailable, ...
        events.put(("expeditions_error", str(e)))


def format_duration(seconds: float) -> str:
    """H:MM:SS, or M:SS under an hour (like the game's timers)."""
    s = max(0, int(seconds + 0.999))  # round up: show 0:00 only once it's actually over
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


@dataclass
class StatusEntry:
    label: ttk.Label
    text: str
    deadline: float | None = None  # time.monotonic() the countdown ends at; shown after the text
    done_text: str | None = None  # replaces text + countdown once the deadline has passed


def detect_game():
    """Look for the game window (Battle Pass / Events icon) and report back to the UI thread."""
    try:
        events.put(("game", find_game(DETECTION_DIR)))
    except Exception as e:  # screenshot/matching failure shouldn't kill the app
        events.put(("game_error", str(e)))


def clicker():
    """Click at the current cursor position while enabled."""
    while True:
        enabled.wait()
        with navigation.mouse_lock:  # don't click into the middle of a route run
            if enabled.is_set():
                pyautogui.click()
        time.sleep(CLICK_INTERVAL)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Firestone Clicker")
        root.resizable(False, False)
        root.attributes("-topmost", True)

        self.canvas = tk.Canvas(root, width=24, height=24, highlightthickness=0)
        self.canvas.grid(row=0, column=0, padx=(16, 8), pady=16)
        self.dot = self.canvas.create_oval(2, 2, 22, 22, fill="gray", outline="")

        self.status = tk.Label(root, font=("Segoe UI", 14, "bold"), width=9, anchor="w")
        self.status.grid(row=0, column=1, padx=(0, 16))

        root.columnconfigure(1, weight=1)
        root.minsize(MAIN_MIN_WIDTH, 0)  # status bar text varies; keep the window from jumping in width

        buttons = ttk.Frame(root)
        buttons.grid(row=0, column=2, padx=(0, 16))
        self.nav_button = ttk.Button(buttons, text="Navigate...", command=self.open_routes)
        self.nav_button.pack(side="left", padx=(0, 6))
        self.settings_button = ttk.Button(buttons, text="Settings...", command=self.open_settings)
        self.settings_button.pack(side="left")

        self.hint = tk.Label(root, text=f"Toggle: {HOTKEY_LABEL}    Copy position: {CAPTURE_LABEL}", fg="gray")
        self.hint.grid(row=1, column=0, columnspan=3, pady=(0, 8))

        self.game: GameWindow | None = None
        self.running_route: str | None = None
        self.build_status_section(row=2)
        self.build_status_bar(row=3)
        self.build_routes()
        self.build_settings()

        self.render()
        self.poll()
        self.tick_statuses()
        self.find_game()

    def make_dialog(self, title: str) -> tk.Toplevel:
        """Hidden modal dialog; built once and hidden/shown so its widgets and Tk variables persist."""
        dlg = tk.Toplevel(self.root)
        dlg.withdraw()
        dlg.title(title)
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.attributes("-topmost", True)  # main window is topmost; keep the dialog above it
        dlg.protocol("WM_DELETE_WINDOW", lambda: self.close_dialog(dlg))
        dlg.bind("<Escape>", lambda _e: self.close_dialog(dlg))
        return dlg

    def open_dialog(self, dlg: tk.Toplevel, anchor: ttk.Button):
        dlg.update_idletasks()
        # Drop down from the anchor button, right edges aligned, overlapping the main window.
        x = anchor.winfo_rootx() + anchor.winfo_width() - dlg.winfo_reqwidth()
        y = anchor.winfo_rooty() + anchor.winfo_height() + 4
        dlg.deiconify()
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")  # after deiconify: Windows may ignore it on a withdrawn window
        dlg.lift()
        dlg.focus_set()
        dlg.grab_set()  # modal: block the main window until closed

    @staticmethod
    def close_dialog(dlg: tk.Toplevel):
        dlg.grab_release()
        dlg.withdraw()

    def build_settings(self):
        """Modal Settings dialog holding the per-feature tabs."""
        dlg = self.settings = self.make_dialog("Settings")

        self.icons: dict[str, ImageTk.PhotoImage] = {}  # keep refs so Tk doesn't drop them
        self.tabs = ttk.Notebook(dlg)
        self.tabs.pack(padx=12, pady=(12, 8))
        for name in TABS:
            frame = ttk.Frame(self.tabs, width=360, height=200)
            frame.pack_propagate(False)
            self.tabs.add(frame, text=name)
            if name == "Alchemist":
                self.build_alchemist(frame)
            elif name == "Oracle":
                self.build_oracle(frame)
            elif name == "Expeditions":
                self.build_expeditions(frame)

        ttk.Button(dlg, text="Close", command=lambda: self.close_dialog(dlg)).pack(anchor="e", padx=12, pady=(0, 12))

    def open_settings(self):
        self.open_dialog(self.settings, self.settings_button)

    def build_routes(self):
        """Modal Navigate dialog: one button per route from the navigation config (enabled once the game is found)."""
        dlg = self.routes = self.make_dialog("Navigate")
        box = ttk.Frame(dlg, padding=(10, 12, 10, 8))
        box.pack(fill="x")
        self.route_buttons: list[ttk.Button] = []
        try:
            self.nav = load_nav_config()
        except (ValueError, OSError) as e:
            self.nav = None
            ttk.Label(box, text=str(e), foreground="red", wraplength=340).grid(row=0, column=0, sticky="w")
        else:
            for c in range(ROUTE_COLUMNS):
                box.columnconfigure(c, weight=1, uniform="route")
            for i, name in enumerate(self.nav.routes):
                btn = ttk.Button(box, text=name, command=lambda n=name: self.run_route(n))
                btn.grid(row=i // ROUTE_COLUMNS, column=i % ROUTE_COLUMNS, sticky="we", padx=2, pady=2)
                self.route_buttons.append(btn)
            self.update_route_buttons()
        ttk.Button(dlg, text="Close", command=lambda: self.close_dialog(dlg)).pack(anchor="e", padx=12, pady=(0, 12))

    def open_routes(self):
        self.open_dialog(self.routes, self.nav_button)

    def update_route_buttons(self):
        ready = self.game is not None and self.running_route is None
        for btn in self.route_buttons:
            btn.state(["!disabled"] if ready else ["disabled"])

    def run_route(self, name: str):
        if self.game is None or self.nav is None or self.running_route:
            return
        self.close_dialog(self.routes)  # get it out of the way: the route clicks into the game window
        self.running_route = name
        self.update_route_buttons()
        self.set_game_status(STATUS_FINDING, f"Running {name}...")
        threading.Thread(target=route_worker, args=(self.game, self.nav, name), daemon=True).start()

    def route_finished(self, text: str, ok: bool):
        self.running_route = None
        self.update_route_buttons()
        self.set_game_status(STATUS_FOUND if ok else STATUS_NOT_FOUND, text)

    def capture_position(self):
        """Ctrl+Alt+P: copy the cursor position as canvas fractions, ready to paste into the nav config."""
        if self.game is None:
            self.set_game_status(STATUS_NOT_FOUND, "Position: game not found yet")
            return
        try:
            self.game.refresh()  # the window may have moved since detection
        except GameLost as e:
            self.set_game_status(STATUS_NOT_FOUND, f"Position: {e}")
            return
        fx, fy = self.game.fraction(*pyautogui.position())
        text = f"[{fx:.3f}, {fy:.3f}]"
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.set_game_status(STATUS_FOUND, f"Copied position {text}")

    def build_status_section(self, row: int):
        """'Status' section: a list of entries (set_status), each optionally counting down."""
        box = ttk.LabelFrame(self.root, text="Status", padding=(8, 2, 8, 6))
        box.grid(row=row, column=0, columnspan=3, sticky="we", padx=12, pady=(0, 10))
        self.status_box = box
        self.status_empty = ttk.Label(box, text="Nothing to show yet", foreground="gray")
        self.status_empty.pack(anchor="w")
        self.statuses: dict[str, StatusEntry] = {}

    def set_status(self, key: str, text: str, seconds: float | None = None, done_text: str | None = None):
        """Add or replace the entry `key`; with `seconds`, a countdown is shown after `text`."""
        entry = self.statuses.get(key)
        if entry is None:
            self.status_empty.pack_forget()
            entry = self.statuses[key] = StatusEntry(ttk.Label(self.status_box, anchor="w"), text)
            entry.label.pack(anchor="w", fill="x")
        entry.text = text
        entry.deadline = None if seconds is None else time.monotonic() + seconds
        entry.done_text = done_text
        self.render_status(entry)

    def remove_status(self, key: str):
        entry = self.statuses.pop(key, None)
        if entry:
            entry.label.destroy()
        if not self.statuses:
            self.status_empty.pack(anchor="w")

    @staticmethod
    def render_status(entry: StatusEntry):
        if entry.deadline is None:
            text = entry.text
        else:
            left = entry.deadline - time.monotonic()
            text = entry.done_text if left <= 0 and entry.done_text else f"{entry.text} {format_duration(left)}"
        if entry.label.cget("text") != text:
            entry.label.config(text=text)

    def tick_statuses(self):
        for entry in self.statuses.values():
            if entry.deadline is not None:
                self.render_status(entry)
        self.root.after(STATUS_TICK_MS, self.tick_statuses)

    def check_expeditions(self):
        """Open Guild > Expeditions and, if nothing is pending, count down to the renewal."""
        if self.game is None or self.nav is None:
            self.set_status("expeditions", "Expeditions: not checked (game not found)")
            return
        if self.running_route:
            self.set_status("expeditions", f"Expeditions: not checked (busy with {self.running_route})")
            return
        self.running_route = "Expeditions check"
        self.update_route_buttons()
        self.set_game_status(STATUS_FINDING, "Checking expeditions...")
        threading.Thread(target=expedition_worker, args=(self.game, self.nav), daemon=True).start()

    def expeditions_checked(self, result: expeditions.ExpeditionStatus):
        if result.pending is None:
            self.set_status("expeditions", "Expeditions: couldn't read the expeditions popup")
            self.route_finished("Expeditions check: popup not recognized", ok=False)
            return
        # Running expedition (possibly the one just started), counting down to Claim.
        if result.current:
            if result.current_left is None:
                self.set_status("expedition_current", "Expedition running (time unreadable)")
            else:
                self.set_status("expedition_current", "Expedition done in", result.current_left,
                                done_text="Expedition ready to claim")
        else:
            self.remove_status("expedition_current")
        # Renewal countdown, only while nothing is pending.
        ok = True
        if result.pending:
            self.remove_status("expeditions")
        elif result.renew_in is None:
            self.set_status("expeditions", "Expeditions reset in: couldn't read the timer")
            ok = False
        else:
            self.set_status("expeditions", "Expeditions reset in", result.renew_in, done_text="Expeditions have reset")
        if result.started:
            text = "Started expedition"
            if not result.current:  # popup didn't switch to "Current Expedition": the click didn't take
                text, ok = "Clicked Start expedition, but it didn't start", False
        elif result.pending and not result.current:
            text, ok = "Expeditions pending, but no Start button found", False
        else:
            text = "Expeditions checked"
        self.route_finished(text, ok)

    def build_status_bar(self, row: int):
        """Bottom bar: game-detection status dot + message + Retry button."""
        ttk.Separator(self.root).grid(row=row, column=0, columnspan=3, sticky="we")
        bar = ttk.Frame(self.root, padding=(8, 4))
        bar.grid(row=row + 1, column=0, columnspan=3, sticky="we")
        bar.columnconfigure(1, weight=1)
        self.game_canvas = tk.Canvas(bar, width=12, height=12, highlightthickness=0)
        self.game_canvas.grid(row=0, column=0, padx=(4, 6))
        self.game_dot = self.game_canvas.create_oval(1, 1, 11, 11, fill="gray", outline="")
        self.game_status = ttk.Label(bar, anchor="w")
        self.game_status.grid(row=0, column=1, sticky="we")
        self.retry_button = ttk.Button(bar, text="Retry", width=7, command=self.find_game)
        self.retry_button.grid(row=0, column=2, padx=(6, 0))

    def set_game_status(self, color: str, text: str):
        self.game_canvas.itemconfig(self.game_dot, fill=color)
        self.game_status.config(text=text if len(text) <= STATUS_MAX_CHARS else text[:STATUS_MAX_CHARS - 1] + "…")

    def find_game(self):
        self.game = None
        self.update_route_buttons()
        self.retry_button.state(["disabled"])
        self.set_game_status(STATUS_FINDING, "Finding game...")
        threading.Thread(target=detect_game, daemon=True).start()

    def show_game(self, game: GameWindow | None, error: str | None = None):
        self.game = game
        self.retry_button.state(["!disabled"])
        self.update_route_buttons()
        if error:
            self.set_game_status(STATUS_NOT_FOUND, f"Search failed: {error}")
        elif game is None:
            self.set_game_status(STATUS_NOT_FOUND, "Game not found (Battle Pass/Events icon hidden?)")
        else:
            l, t, r, b = game.canvas
            where = GAME_KINDS.get(game.kind, "window")
            if game.kind == "native" and not game.aspect_ok:  # button positions assume 16:9
                self.set_game_status(STATUS_FINDING, f"Found {where}, but {r - l}x{b - t} isn't 16:9")
            else:
                self.set_game_status(STATUS_FOUND, f"Found in {where}: {r - l}x{b - t} at ({l}, {t})")

    def build_alchemist(self, frame: ttk.Frame):
        self.alchemist: dict[str, tk.BooleanVar] = {}
        for key, label in ALCHEMIST_OPTIONS:
            img = Image.open(CURRENCIES_DIR / f"{key}.png").resize((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
            self.icons[key] = ImageTk.PhotoImage(img)
            self.alchemist[key] = tk.BooleanVar(value=True)
            ttk.Checkbutton(
                frame, text=f" {label}", image=self.icons[key], compound="left",
                variable=self.alchemist[key],
            ).pack(anchor="w", padx=12, pady=(10, 0))

    def build_expeditions(self, frame: ttk.Frame):
        self.expedition_order = tk.StringVar(value=EXPEDITION_OPTIONS[0])
        for option in EXPEDITION_OPTIONS:
            ttk.Radiobutton(
                frame, text=option, value=option, variable=self.expedition_order,
            ).pack(anchor="w", padx=12, pady=(10, 0))

    def build_oracle(self, frame: ttk.Frame):
        """Drag-and-drop sortable list; self.oracle_order holds the current order."""
        ttk.Label(frame, text="Drag to reorder", foreground="gray").pack(anchor="w", padx=12, pady=(8, 0))
        self.oracle_box = ttk.Frame(frame)
        self.oracle_box.pack(fill="x", padx=12, pady=4)
        self.oracle_rows: list[tk.Widget] = []
        self.oracle_names: dict[tk.Widget, str] = {}
        for name in ORACLE_ITEMS:
            img = Image.open(ORACLE_DIR / f"{name.lower()}.png").resize((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
            self.icons[name] = ImageTk.PhotoImage(img)
            row = tk.Label(
                self.oracle_box, text=f" {name}", image=self.icons[name], compound="left",
                anchor="w", relief="groove", padx=6, pady=2, cursor="fleur",
            )
            row.bind("<B1-Motion>", self.oracle_drag)
            self.oracle_rows.append(row)
            self.oracle_names[row] = name
        self.oracle_layout()

    @property
    def oracle_order(self) -> list[str]:
        return [self.oracle_names[r] for r in self.oracle_rows]

    def oracle_layout(self):
        for row in self.oracle_rows:
            row.pack_forget()
        for row in self.oracle_rows:
            row.pack(fill="x", pady=1)

    def oracle_drag(self, event: tk.Event):
        row = event.widget
        y = event.y_root - self.oracle_box.winfo_rooty()
        target = max(0, min(len(self.oracle_rows) - 1, y // max(1, row.winfo_height() + 2)))
        if self.oracle_rows.index(row) != target:
            self.oracle_rows.remove(row)
            self.oracle_rows.insert(target, row)
            self.oracle_layout()

    def render(self):
        on = enabled.is_set()
        self.canvas.itemconfig(self.dot, fill="#2ecc40" if on else "#e74c3c")
        self.status.config(text="Enabled" if on else "Disabled")

    def poll(self):
        while not events.empty():
            event, payload = events.get_nowait()
            if event == "game":
                self.show_game(payload)
            elif event == "game_error":
                self.show_game(None, str(payload))
            elif event == "toggle":
                if enabled.is_set():
                    enabled.clear()
                else:
                    enabled.set()
                    self.check_expeditions()
                self.render()
            elif event == "capture":
                self.capture_position()
            elif event == "route_done":
                self.route_finished(f"Done: {payload}", ok=True)
            elif event == "route_error":
                self.route_finished(f"Failed: {payload}", ok=False)
            elif event == "expeditions":
                self.expeditions_checked(payload)
            elif event == "expeditions_error":
                self.set_status("expeditions", "Expeditions: check failed")
                self.route_finished(f"Expeditions check failed: {payload}", ok=False)
            elif event == "error":
                self.hint.config(text=f"{' / '.join(payload)} already in use", fg="red")
        self.root.after(50, self.poll)


def main():
    threading.Thread(target=hotkey_listener, daemon=True).start()
    threading.Thread(target=clicker, daemon=True).start()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
