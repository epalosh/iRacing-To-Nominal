"""One-click iRacing launch via UI automation.

iRacing has **no public launch API** (no URL scheme, no command-line session
join — confirmed). The only way to put a beginner on track with one click is to
drive the ``iRacingUI`` Electron app: bring it up, open **Test Drive**, pick the
preset car + track, and hit Drive. Once the sim loads, the telemetry engine
auto-detects the session over shared memory — the launcher only has to get the
car on track.

Electron renders its controls in Chromium, so native UIA rarely sees them. This
launcher therefore does the robust parts deterministically (find / start / focus
the UI window) and runs the brittle click path as a **calibratable recipe** of
image-anchor / coordinate steps that we capture on the user's machine (see
``scripts/test_launch.py``). Everything here is best-effort and must never affect
the telemetry loop — it runs on its own worker thread.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Config, LaunchPreset

log = logging.getLogger(__name__)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class LaunchError(Exception):
    """A launch step failed (UI not found, anchor not matched, deps missing)."""


class LaunchCancelled(Exception):
    """The launch was cancelled by the user mid-flight."""


@dataclass
class LaunchResult:
    ok: bool
    message: str


# -- Windows process / window helpers (ctypes; no extra dependency) -------


def _proc_running(image_name: str) -> bool:
    """True if a process with this executable image name is running. Windows-only.

    Process-image detection is used (not window-title matching) because an
    editor/terminal showing the project path would falsely match an "iRacing"
    title substring.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002

    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),  # ULONG_PTR (pointer-sized)
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_char * 260),
        ]

    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap in (0, -1, None):
        return False
    try:
        entry = PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
        target = image_name.lower()
        ok = kernel32.Process32First(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.decode("latin-1", "ignore").lower() == target:
                return True
            ok = kernel32.Process32Next(snap, ctypes.byref(entry))
        return False
    finally:
        kernel32.CloseHandle(snap)


def _win_find_ui() -> int | None:
    """Return the hwnd of the iRacing UI window (exact-ish title), or None.

    Matches a visible window titled "iRacing" / "iRacing UI" while excluding the
    sim window ("...Simulator") and unrelated windows that merely mention the
    path. Used only for focusing; presence is decided by :func:`_proc_running`.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        t = buf.value.lower().strip()
        if t in ("iracing", "iracing ui"):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(_cb, 0)
    return found[0] if found else None


_SW_RESTORE = 9
_SW_MAXIMIZE = 3
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOMOVE_NOSIZE = 0x0001 | 0x0002


def _win_focus(hwnd: int, *, maximize: bool = False) -> None:
    """Bring a window to the foreground reliably.

    A plain ``SetForegroundWindow`` is silently ignored by Windows when the
    caller isn't already the foreground process (foreground-lock), which is
    exactly our case. The robust path is to momentarily attach our input queue
    to the current foreground thread's, then raise + foreground the target.
    """
    if sys.platform != "win32" or not hwnd:
        return
    import ctypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.ShowWindow(hwnd, _SW_MAXIMIZE if maximize else _SW_RESTORE)

    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, 0)
    cur_thread = kernel32.GetCurrentThreadId()
    attached = False
    if fg_thread and fg_thread != cur_thread:
        attached = bool(user32.AttachThreadInput(fg_thread, cur_thread, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(fg_thread, cur_thread, False)


def _win_set_topmost(hwnd: int, on: bool) -> None:
    """Pin/unpin a window as always-on-top.

    While a recipe is running we keep the iRacing UI topmost so nothing (another
    app, a notification) can slide over it and swallow a click; we release it in
    a ``finally`` so the window behaves normally afterwards.
    """
    if sys.platform != "win32" or not hwnd:
        return
    import ctypes

    user32 = ctypes.windll.user32
    user32.SetWindowPos(
        hwnd,
        _HWND_TOPMOST if on else _HWND_NOTOPMOST,
        0, 0, 0, 0,
        _SWP_NOMOVE_NOSIZE,
    )


# -- input backend (lazily imported; optional dependency) -----------------


class _Input:
    """Thin wrapper over pyautogui, imported lazily on first use. Deferring the
    import means constructing a Launcher (and thus *starting iRacing*) never waits
    on the automation stack to load, and the app never hard-depends on it. The
    click path isn't needed until well after the iRacing window appears."""

    def __init__(self, confidence: float) -> None:
        self.confidence = confidence
        self._pg = None
        # Recipe coordinates are calibrated against a known base resolution; clicks
        # are scaled from that base to whatever the live screen reports so a recipe
        # keeps working across monitor changes. Set per-recipe via
        # ``set_base_resolution``; (1920, 1080) is the historical default.
        self._base = (1920, 1080)
        self._scale = None  # computed lazily on first click (needs pyautogui)

    def _require(self):
        if self._pg is None:
            try:
                import pyautogui

                pyautogui.FAILSAFE = False
                self._pg = pyautogui
            except Exception as exc:
                raise LaunchError(
                    "UI-automation deps missing — install pyautogui + opencv-python "
                    "to enable the click path (window focus still works without them)."
                ) from exc
        return self._pg

    @property
    def available(self) -> bool:
        """True if the pyautogui backend can be imported (deps installed)."""
        try:
            self._require()
            return True
        except LaunchError:
            return False

    def set_base_resolution(self, base: tuple[int, int]) -> None:
        """Declare the resolution a recipe's coordinates were calibrated at.

        Subsequent ``click_xy`` calls are scaled from this base to the live screen
        size, so a recipe captured at e.g. 1920x1080 still lands correctly on a
        3840x2160 monitor (and vice-versa). Resets the cached scale so the next
        click recomputes it.
        """
        self._base = base
        self._scale = None

    def _scale_factors(self) -> tuple[float, float]:
        if self._scale is None:
            w, h = self._require().size()
            bw, bh = self._base
            self._scale = (w / bw, h / bh)
            if abs(self._scale[0] - 1.0) > 1e-6 or abs(self._scale[1] - 1.0) > 1e-6:
                log.info(
                    "launch: scaling recipe coords from %dx%d base to %dx%d screen "
                    "(x%.4f, y%.4f)",
                    bw, bh, w, h, self._scale[0], self._scale[1],
                )
        return self._scale

    def click_image(self, image: Path, *, confidence: float | None = None) -> None:
        pg = self._require()
        if not image.exists():
            raise LaunchError(
                f"Anchor image not found: {image.name}. Capture it with "
                "scripts/test_launch.py to calibrate this step."
            )
        try:
            loc = pg.locateCenterOnScreen(
                str(image), confidence=confidence or self.confidence
            )
        except Exception as exc:  # opencv missing / screen read error
            raise LaunchError(f"Anchor match failed for {image.name}: {exc}") from exc
        if loc is None:
            raise LaunchError(f"Could not find '{image.name}' on screen.")
        pg.click(loc)

    def click_xy(self, x: int, y: int) -> None:
        pg = self._require()
        sx, sy = self._scale_factors()
        pg.click(round(x * sx), round(y * sy))

    def scroll(self, x: int, y: int, amount: int) -> None:
        """Scroll the mouse wheel over a (scaled) point.

        ``amount`` is in pyautogui wheel "clicks" — negative scrolls down,
        positive up. The new Test Drive dialog puts the car/track search list
        below the fold, so a recipe scrolls the result into the deterministic
        bottom-snapped position before clicking Select. The point is scaled like
        a click; the amount is not (it's a wheel delta, resolution-independent).
        """
        pg = self._require()
        sx, sy = self._scale_factors()
        pg.scroll(amount, x=round(x * sx), y=round(y * sy))

    def type_text(self, text: str) -> None:
        self._require().typewrite(text, interval=0.02)

    def press(self, *keys: str) -> None:
        pg = self._require()
        if len(keys) > 1:
            pg.hotkey(*keys)
        else:
            pg.press(keys[0])


# -- launcher -------------------------------------------------------------

_UI_PROCESS = "iRacingUI.exe"


class Launcher:
    def __init__(
        self,
        cfg: Config,
        assets_dir: Path | None = None,
        on_event=None,
        on_progress=None,
    ) -> None:
        self.cfg = cfg
        self.on_event = on_event
        # Optional structured-progress sink: receives dicts like
        # {"phase": "recipe", "message": "...", "step": 3, "total": 12}. The web
        # layer turns these into a "launch" WebSocket event that drives the
        # full-screen loading UI; logging still flows through on_event.
        self.on_progress = on_progress
        self.assets_dir = Path(assets_dir) if assets_dir else None
        self._input = _Input(cfg.launch.match_confidence)
        # Replaced per-launch with the caller's cancel predicate (see launch()).
        self._is_cancelled = lambda: False

    @property
    def enabled(self) -> bool:
        return self.cfg.launch.enabled

    def _notify(self, msg: str) -> None:
        log.info("launch: %s", msg)
        if self.on_event:
            self.on_event(msg)

    def _progress(self, phase: str, message: str, **extra) -> None:
        """Emit a structured phase update (best-effort; never raises)."""
        if not self.on_progress:
            return
        try:
            self.on_progress({"phase": phase, "message": message, **extra})
        except Exception:
            log.debug("on_progress sink raised", exc_info=True)

    def _check_cancel(self) -> None:
        """Bail out of the click path promptly if the user cancelled."""
        if self._is_cancelled():
            raise LaunchCancelled()

    # -- UI process / window ----------------------------------------------

    def is_ui_running(self) -> bool:
        return _proc_running(_UI_PROCESS)

    def ensure_ui(self) -> int | None:
        """Ensure the iRacing UI is running; return its window handle (or None).

        Starts ``iracing_ui_path`` if the process isn't running, then waits up to
        ``ready_timeout`` for its window to appear so we can focus it.
        """
        already_up = _proc_running(_UI_PROCESS)
        if not already_up:
            exe = Path(self.cfg.launch.iracing_ui_path)
            if not exe.exists():
                raise LaunchError(
                    f"iRacing UI not found at {exe}. Set [launch].iracing_ui_path."
                )
            self._notify("Starting iRacing UI…")
            self._progress("ui_starting", "Starting iRacing UI…")
            try:
                subprocess.Popen([str(exe)], creationflags=_NO_WINDOW)
            except Exception as exc:
                raise LaunchError(f"Could not start iRacing UI: {exc}") from exc
        else:
            self._progress("ui_starting", "iRacing UI already running — focusing…")

        start = time.monotonic()
        deadline = start + self.cfg.launch.ready_timeout
        last_beat = -1.0
        while time.monotonic() < deadline:
            self._check_cancel()
            hwnd = _win_find_ui()
            if hwnd:
                self._progress("ui_ready", "iRacing UI ready.")
                return hwnd
            # The iRacing Electron UI can take 30–60s to cold-boot before its window
            # appears. Heartbeat the wait so the loading screen shows real progress
            # instead of looking frozen.
            elapsed = time.monotonic() - start
            if elapsed - last_beat >= 3.0:
                last_beat = elapsed
                self._progress(
                    "ui_starting", f"Waiting for iRacing to start… {int(elapsed)}s"
                )
            time.sleep(1.0)
        # Process may be up even if we couldn't match the window title.
        if _proc_running(_UI_PROCESS):
            self._progress("ui_ready", "iRacing UI ready.")
            return None
        raise LaunchError("iRacing UI did not appear before the timeout.")

    def focus_ui(self, *, maximize: bool = False) -> None:
        hwnd = _win_find_ui()
        if hwnd:
            _win_focus(hwnd, maximize=maximize)
            time.sleep(0.5)

    # -- recipe -----------------------------------------------------------

    @staticmethod
    def _parse_resolution(value) -> tuple[int, int] | None:
        """Parse a ``"WxH"`` string (e.g. ``"3840x2160"``) into ``(w, h)``."""
        if not value:
            return None
        try:
            w, h = str(value).lower().replace(" ", "").split("x")
            return (int(w), int(h))
        except Exception:
            return None

    def _recipe_for(self, preset: LaunchPreset) -> tuple[list[dict], tuple[int, int]]:
        """Load a preset's recipe and the resolution it was calibrated at.

        Returns ``(steps, base_resolution)``; ``steps`` is ``[]`` if no recipe is
        calibrated yet. A recipe file is either:

        * the legacy **bare list** of step dicts — its base comes from
          ``[launch].base_resolution`` (default 1920x1080); or
        * an **object** ``{"base_resolution": "3840x2160", "steps": [...]}`` that
          declares the resolution its coordinates were captured at, so it scales
          itself to the live screen regardless of the config default.

        Each step is a dict like ``{"action": "click_xy", "x": 162, "y": 262}`` or
        ``{"action": "type", "text": "{car}"}`` (``{car}``/``{track}``/``{config}``
        are substituted from the preset).
        """
        default_base = self._parse_resolution(self.cfg.launch.base_resolution) or (1920, 1080)
        if not preset.recipe_file:
            return [], default_base
        path = Path(preset.recipe_file)
        if not path.is_absolute() and self.assets_dir:
            path = self.assets_dir / preset.recipe_file
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            log.exception("Could not read recipe %s", path)
            raise LaunchError(f"Launch recipe unreadable: {path}")
        if isinstance(raw, dict):
            steps = raw.get("steps", [])
            base = self._parse_resolution(raw.get("base_resolution")) or default_base
            return steps, base
        return raw, default_base

    def _resolve_image(self, name: str) -> Path:
        base = self.assets_dir / "launch" if self.assets_dir else Path("assets/launch")
        return base / name

    def _run_steps(self, steps: list[dict], preset: LaunchPreset) -> None:
        pause = self.cfg.launch.step_pause
        total = len(steps)
        for i, step in enumerate(steps, 1):
            self._check_cancel()
            action = step.get("action", "")
            desc = step.get("desc", action)
            self._notify(f"Step {i}/{total}: {desc}")
            self._progress("recipe", desc, step=i, total=total)
            if action == "wait":
                time.sleep(float(step.get("seconds", pause)))
                continue
            if action == "click_image":
                self._input.click_image(
                    self._resolve_image(step["image"]),
                    confidence=step.get("confidence"),
                )
            elif action == "click_xy":
                self._input.click_xy(int(step["x"]), int(step["y"]))
            elif action == "scroll":
                self._input.scroll(
                    int(step["x"]), int(step["y"]), int(step.get("amount", -10))
                )
            elif action == "type":
                text = str(step.get("text", "")).format(
                    car=preset.car, track=preset.track, config=preset.config
                )
                self._input.type_text(text)
            elif action == "press":
                self._input.press(*step.get("keys", []))
            elif action == "focus":
                self.focus_ui(maximize=bool(step.get("maximize", False)))
            elif action == "maximize":
                self.focus_ui(maximize=True)
            else:
                raise LaunchError(f"Unknown recipe action: {action!r}")
            time.sleep(pause)

    # -- public -----------------------------------------------------------

    def launch(self, preset: LaunchPreset, *, is_cancelled=None) -> LaunchResult:
        """Bring up iRacing and (if a recipe is calibrated) drive Test Drive.

        Runs on a worker thread. Always returns a result rather than raising, so
        the UI can show a clear message. ``is_cancelled`` is an optional predicate
        polled between steps so the user can abort the click path mid-flight.
        """
        self._is_cancelled = is_cancelled or (lambda: False)
        try:
            self.ensure_ui()
            # Maximize + foreground so the dialog geometry is deterministic and
            # nothing occludes the click targets.
            self.focus_ui(maximize=True)
            steps, base = self._recipe_for(preset)
            # Coordinates are scaled from the recipe's calibration resolution to the
            # live screen, so a recipe keeps working when the monitor changes.
            self._input.set_base_resolution(base)
            if not steps:
                msg = (
                    f"iRacing UI is up and focused. No click recipe calibrated "
                    f"for '{preset.name}' yet — run scripts/test_launch.py to "
                    f"capture the Test Drive anchors, then it's fully one-click."
                )
                # No recipe means we can't drive the car onto the track ourselves,
                # so flag it distinctly: the loading UI should stop waiting for a
                # session and tell the user to finish in iRacing manually.
                self._progress("manual", msg)
                return LaunchResult(ok=True, message=msg)
            # Keep the UI pinned on top for the duration of the click path, then
            # release it no matter what (a stuck topmost window is user-hostile).
            hwnd = _win_find_ui()
            _win_set_topmost(hwnd, True)
            try:
                self._run_steps(steps, preset)
            finally:
                _win_set_topmost(hwnd, False)
            self._progress(
                "launched",
                "Test Drive launched — car loading onto track…",
            )
            return LaunchResult(ok=True, message=f"Launched '{preset.name}'.")
        except LaunchCancelled:
            self._notify("Launch cancelled.")
            self._progress("cancelled", "Launch cancelled.", ok=False)
            return LaunchResult(ok=False, message="Launch cancelled.")
        except LaunchError as exc:
            self._progress("error", str(exc), ok=False)
            return LaunchResult(ok=False, message=str(exc))
        except Exception as exc:  # never let launch crash the app
            log.exception("Unexpected launch error")
            self._progress("error", f"Launch failed: {exc}", ok=False)
            return LaunchResult(ok=False, message=f"Launch failed: {exc}")
