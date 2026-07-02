"""Probe whether the iRacing UI (Electron) exposes a usable UIA accessibility tree.

If buttons/search/list rows show up as named UIA elements, the launcher can target
controls by name (robust, position-independent) instead of pixel template-matching.
Run with the Test Drive dialog open for the richest tree.
"""

import sys

try:
    from pywinauto import Desktop
except Exception as exc:
    print("pywinauto import failed:", exc)
    sys.exit(1)


def main() -> None:
    desk = Desktop(backend="uia")
    # Find the top-level iRacing UI window.
    win = None
    for w in desk.windows():
        try:
            t = (w.window_text() or "").strip().lower()
        except Exception:
            continue
        if t in ("iracing", "iracing ui") or t.startswith("iracing"):
            win = w
            break
    if win is None:
        print("No iRacing top-level window found via UIA.")
        return

    print("WINDOW:", repr(win.window_text()), "| class:", win.class_name())
    print("=" * 70)

    # Walk the descendants, bounded, recording control types + names.
    from collections import Counter
    kinds: Counter = Counter()
    buttons: list[str] = []
    edits: list[str] = []
    listitems: list[str] = []
    interesting: list[str] = []

    try:
        descendants = win.descendants()
    except Exception as exc:
        print("descendants() failed:", exc)
        return

    print("total descendants:", len(descendants))
    for d in descendants:
        try:
            ct = d.element_info.control_type
            name = (d.window_text() or "").strip()
        except Exception:
            continue
        kinds[ct] += 1
        if ct == "Button" and name:
            buttons.append(name)
        elif ct in ("Edit", "Document") and True:
            edits.append(f"{ct}:{name!r}")
        elif ct in ("ListItem", "DataItem", "TreeItem") and name:
            listitems.append(name)
        # Anything whose name mentions our targets, regardless of type.
        low = name.lower()
        if any(k in low for k in ("test drive", "mazda", "okayama", "select",
                                  "search", "full course", "short", "close")):
            interesting.append(f"[{ct}] {name!r}")

    print("\ncontrol-type histogram:")
    for ct, n in kinds.most_common():
        print(f"  {ct:16} {n}")

    print(f"\nButtons ({len(buttons)}):")
    for b in buttons[:60]:
        print("   ", repr(b))

    print(f"\nEdit/Document controls ({len(edits)}):")
    for e in edits[:30]:
        print("   ", e)

    print(f"\nList/Data items ({len(listitems)}):")
    for li in listitems[:40]:
        print("   ", repr(li))

    print(f"\nName-matched targets ({len(interesting)}):")
    for it in interesting[:60]:
        print("   ", it)


if __name__ == "__main__":
    main()
