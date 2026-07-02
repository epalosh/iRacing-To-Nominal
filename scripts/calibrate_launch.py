"""Recalibrate the one-click iRacing launch recipes for the CURRENT monitor.

iRacing has no launch API, so the launcher drives the iRacingUI Electron app by
clicking fixed screen positions (see ``iracing_nominal/launcher.py``). Those
positions are resolution-specific. When you change monitors you must re-capture
them — that's what this does.

The Test Drive flow is the same for every preset (only the car/track/config TEXT
differs, which the recipe substitutes), so you capture each click target ONCE
here and this writes ALL three recipe JSONs at the resolution you captured at
(embedding a ``base_resolution`` field so the launcher scales them correctly even
if the monitor changes again).

How capture works (no extra deps, works even though iRacing is maximized):
  1. Read the on-screen prompt for the next target.
  2. Alt+Tab to iRacing and navigate so that target is visible; hover the mouse
     EXACTLY on it.
  3. Alt+Tab BACK to this console using the KEYBOARD (don't move the mouse), and
     press ENTER. The mouse position is captured at that instant.
  4. Confirm or redo.

Run it:
    .venv\\Scripts\\python.exe scripts\\calibrate_launch.py
    .venv\\Scripts\\python.exe scripts\\calibrate_launch.py --dry-run   # print, don't write

Tip: while calibrating, drive the flow with a car/track that mirrors a preset —
e.g. search "MX-5" for the car and a MULTI-CONFIG track like "Okayama" so the
config dropdown (Full Course / Short) appears for the config_item capture.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iracing_nominal.config import load_config  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


# Each click target, in the order you reach it walking the Test Drive flow. The
# hint says what UI state must be on screen so the target is visible to hover.
ANCHORS = [
    ("home", "the HOME icon in the LEFT NAV bar",
     "Visible on every screen — the left nav is always there."),
    ("test_drive", "the green 'TEST DRIVE' quick-action on the Home dashboard",
     "Click Home first so the dashboard Quick Actions show."),
    ("car_card", "the CAR card/tile (box showing the selected car)",
     "Click the Test Drive quick action so the car + track picker shows."),
    ("search_box", "the SEARCH text box inside the car picker",
     "Click the car card so the car list + its search box is open. "
     "(The track picker reuses this same box.)"),
    ("car_select", "the 'SELECT' button on the FIRST car search result row",
     "In the car search type a car (e.g. 'MX-5') so one result row shows; "
     "hover that row's Select button."),
    ("track_card", "the TRACK card/tile",
     "A car is now selected and the picker shows the track card."),
    ("track_select", "the 'SELECT' button on the FIRST track result row",
     "Click the track card, search a MULTI-CONFIG track (e.g. 'Okayama'); "
     "hover the first row's Select (it opens the config menu)."),
    ("config_item", "the FIRST item in the track CONFIG dropdown",
     "Click that Select so the config menu (Full Course / Short) drops open; "
     "hover its first item."),
    ("green_test_drive", "the big green 'TEST DRIVE' launch button (lower area)",
     "With car+track+config chosen, RE-OPEN the car card so the dialog is at full "
     "height (deterministic), then hover the green Test Drive button."),
    ("launch_sim", "the 'LAUNCH SIM' button on the Sim Display Mode (Monitor/VR) dialog",
     "If that dialog never appears, just hover near screen CENTER — this click is "
     "harmless when the dialog isn't shown."),
]


def capture(pg, label: str, hint: str) -> dict:
    """Capture one (x, y) by reading the mouse position when the user hits ENTER."""
    while True:
        print(f"\n>>> Target: {label}")
        print(f"    State : {hint}")
        print("    Hover the mouse on it, Alt+Tab back here WITHOUT moving the mouse,")
        ans = input("    then press ENTER to capture (or 's' to skip): ").strip().lower()
        x, y = pg.position()
        if ans == "s":
            print("    skipped.")
            return {}
        print(f"    captured -> ({x}, {y})")
        keep = input("    keep this? [Y/n/r=retry] ").strip().lower()
        if keep in ("", "y", "yes"):
            return {"x": int(x), "y": int(y)}
        # anything else -> loop and re-capture


def build_steps(a: dict, preset) -> list[dict]:
    """The shared Test Drive recipe, filled with captured coords + this preset's
    config label. {car}/{track}/{config} are substituted at launch time."""
    cfg_label = preset.config or "first menu item"

    def click(key, desc):
        pt = a.get(key)
        if not pt:  # skipped during capture — keep a placeholder so it's obvious
            return {"action": "click_xy", "x": 0, "y": 0, "desc": f"[UNCALIBRATED] {desc}"}
        return {"action": "click_xy", "x": pt["x"], "y": pt["y"], "desc": desc}

    return [
        {"action": "maximize", "desc": "Focus + maximize iRacing UI"},
        {"action": "wait", "seconds": 1.0},
        {"action": "press", "keys": ["escape"], "desc": "Dismiss any open dialog/popup"},
        {"action": "wait", "seconds": 0.5},
        click("home", "Go to Home dashboard"),
        {"action": "wait", "seconds": 1.0},
        click("test_drive", "Open Test Drive (Quick Actions)"),
        {"action": "wait", "seconds": 2.5},
        click("car_card", "Open car picker (click car card)"),
        {"action": "wait", "seconds": 1.0},
        click("search_box", "Focus car search box"),
        {"action": "type", "text": "{car}", "desc": "Type the exact car name"},
        {"action": "wait", "seconds": 1.5},
        click("car_select", "Select the (single) car result"),
        {"action": "wait", "seconds": 1.5},
        click("track_card", "Open track picker (click track card)"),
        {"action": "wait", "seconds": 1.0},
        click("search_box", "Focus track search box"),
        {"action": "type", "text": "{track}", "desc": "Type the track name"},
        {"action": "wait", "seconds": 1.5},
        click("track_select", "Open the track config menu (Select on a multi-config track)"),
        {"action": "wait", "seconds": 0.8},
        click("config_item", f"Pick config '{cfg_label}' (first menu item)"),
        {"action": "wait", "seconds": 1.5},
        click("car_card", "Re-open the car list (full, unfiltered) to normalize dialog "
                          "height so the green button's Y is deterministic"),
        {"action": "wait", "seconds": 1.0},
        click("green_test_drive", "Click green Test Drive — proceed to launch"),
        {"action": "wait", "seconds": 2.0},
        click("launch_sim", "Confirm 'Launch Sim' on the Sim Display Mode dialog if shown "
                            "(harmless click otherwise)"),
    ]


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    cfg = load_config(ROOT / "config.toml")

    try:
        import pyautogui
    except Exception:
        print("pyautogui is required: pip install pyautogui opencv-python")
        return

    w, h = pyautogui.size()
    base = f"{w}x{h}"
    print("=" * 70)
    print("iRacing launch recipe calibration")
    print(f"Detected screen size (where clicks land): {base}")
    print(f"Recipes will be written with base_resolution = \"{base}\".")
    print("=" * 70)
    print("\nWalk the Test Drive flow in iRacing by hand; capture each target as")
    print("prompted. Use the KEYBOARD (Alt+Tab) to return here so the mouse stays put.")

    presets = [p for p in cfg.launch.presets if p.recipe_file]
    if not presets:
        print("\nNo presets with a recipe_file in config.toml — nothing to write.")
        return
    print(f"\nWill regenerate {len(presets)} recipe file(s): "
          + ", ".join(p.recipe_file for p in presets))
    if input("\nReady? [Y/n] ").strip().lower() not in ("", "y", "yes"):
        print("Aborted.")
        return

    anchors: dict[str, dict] = {}
    for key, label, hint in ANCHORS:
        anchors[key] = capture(pyautogui, label, hint)

    print("\n" + "=" * 70)
    print("Captured anchors:")
    for key, _, _ in ANCHORS:
        pt = anchors.get(key) or {}
        print(f"  {key:18s} {('(%d, %d)' % (pt['x'], pt['y'])) if pt else 'SKIPPED'}")
    print("=" * 70)

    assets = ROOT / "assets"
    for preset in presets:
        steps = build_steps(anchors, preset)
        recipe = {"base_resolution": base, "steps": steps}
        out = Path(preset.recipe_file)
        if not out.is_absolute():
            out = assets / preset.recipe_file
        text = json.dumps(recipe, indent=2)
        if dry_run:
            print(f"\n--- {out} (dry-run, not written) ---\n{text}")
            continue
        if out.exists():
            out.with_suffix(out.suffix + ".bak").write_text(
                out.read_text(encoding="utf-8"), encoding="utf-8"
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"  wrote {out}  ({preset.name})")

    if not dry_run:
        print("\nDone. The recipes self-declare their resolution, so you do NOT need to")
        print("touch [launch].base_resolution in config.toml. Test one end-to-end:")
        print('  .venv\\Scripts\\python.exe scripts\\test_launch.py --run '
              f'"{presets[0].name}"')


if __name__ == "__main__":
    main()
