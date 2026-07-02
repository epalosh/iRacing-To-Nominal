"""Calibrate / test the one-click iRacing launcher (UI automation).

iRacing has no launch API, so the click path is image-anchor automation that must
be calibrated on your machine. This helper:

  - reports launcher status (UI process running? input backend installed?);
  - brings the iRacing UI to the front and saves a full screenshot to
    assets/launch/screen.png so you can crop anchor images (e.g. test_drive.png,
    drive_button.png) for a recipe JSON; and
  - with --run "<preset name>", executes that preset's launch end-to-end.

    .venv\\Scripts\\python.exe scripts\\test_launch.py
    .venv\\Scripts\\python.exe scripts\\test_launch.py --run "Mazda MX-5 · Okayama"

Recipe JSON format (assets/launch/<name>.json), referenced by a preset's
recipe_file; steps run top-to-bottom:

    [
      {"action": "click_image", "image": "test_drive.png", "desc": "Open Test Drive"},
      {"action": "click_image", "image": "car_search.png"},
      {"action": "type", "text": "{car}"},
      {"action": "wait", "seconds": 1},
      {"action": "click_image", "image": "drive_button.png", "desc": "Drive"}
    ]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iracing_nominal.config import load_config
from iracing_nominal.launcher import Launcher

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    cfg = load_config(ROOT / "config.toml")
    assets = ROOT / "assets"
    launcher = Launcher(cfg, assets_dir=assets, on_event=lambda m: print("  ", m))

    print("Launcher status:")
    print("  enabled in config :", cfg.launch.enabled)
    print("  UI path           :", cfg.launch.iracing_ui_path)
    print("  iRacingUI running :", launcher.is_ui_running())
    print("  input backend     :", "available" if launcher._input.available
          else "MISSING (pip install pyautogui opencv-python)")
    print("  presets           :", [p.name for p in cfg.launch.presets])

    if "--run" in sys.argv:
        name = sys.argv[sys.argv.index("--run") + 1]
        preset = next((p for p in cfg.launch.presets if p.name == name), None)
        if preset is None:
            print(f"\nNo preset named {name!r}. Available:", [p.name for p in cfg.launch.presets])
            return
        print(f"\nRunning preset {name!r}…")
        result = launcher.launch(preset)
        print(("✓ " if result.ok else "✗ ") + result.message)
        return

    # Calibration aid: bring the UI forward and screenshot it for cropping anchors.
    try:
        launcher.ensure_ui()
        launcher.focus_ui()
    except Exception as exc:
        print("\nCould not bring up the iRacing UI:", exc)
        return

    if launcher._input.available:
        import pyautogui

        (assets / "launch").mkdir(parents=True, exist_ok=True)
        shot = assets / "launch" / "screen.png"
        pyautogui.screenshot(str(shot))
        print(f"\nSaved screenshot -> {shot}")
        print("Crop anchor images (test_drive.png, drive_button.png, …) from it into")
        print("assets/launch/, write a recipe JSON, and point a preset's recipe_file at it.")
    else:
        print("\nInstall pyautogui + opencv-python to capture screenshots and run recipes.")


if __name__ == "__main__":
    main()
