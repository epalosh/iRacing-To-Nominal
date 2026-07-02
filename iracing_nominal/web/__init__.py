"""Local web dashboard: a FastAPI server + React front end replacing the Qt UI.

The telemetry engine still runs in-process on this machine (it reads iRacing's
shared memory, captures the screen, and drives UI automation — none of which can
leave the PC). This package only swaps the *presentation/control* layer from a
desktop window to a browser served at http://127.0.0.1:8000.
"""
