# iRacing → Nominal live telemetry streamer

Streams **live iRacing telemetry into [Nominal](https://nominal.io)** at the
sim's native publish rate (~60 Hz). Whenever you load into a session it:

- detects the session start, prompts **"who is racing?"**, and records the driver
  (run property + label, per-point `driver` tag, and a numeric `DriverId` channel);
- creates **one Nominal run per session** and streams a **chosen set of channels**
  into it — a **profile** (`essentials` / `race_analysis` / `full` / `custom`)
  decides what streams, adjustable **live from the dashboard's Channels panel**
  (or `[stream]` in config), with stable names and no per-opponent bloat;
- detects **lap completions** → a discrete `CompletedLapTime` channel + a timeline
  **event** on the run, tagged with car + track config so laps are queryable;
- builds **cross-run leaderboards** (fastest laps per track / car / config) from
  those lap events, and lets you **click a lap to open it in a Nominal workbook**;
- offers **one-click "Race" buttons** that bring up iRacing and load a preset
  car+track via the Test Drive flow (UI automation — no iRacing launch API exists);
- optionally streams **live screen-capture video** per session (WebRTC/WHIP),
  attached to the run and time-synced with the telemetry;
- runs as a **local web dashboard** (browser at `http://127.0.0.1:8000`), with an
  optional **system-tray** icon to open it, and can **auto-start at logon**.

## How it works

```
iRacing sim ──shared memory (60 Hz)──▶ reader.py (pyirsdk)
                                          │  freeze buffer each tick (blocks at publish rate)
                                          ▼
                       channels.py  enumerate ALL vars, flatten CarIdx[] → per-driver channels
                                          ▼
        session.py  run-per-session + lap-completion detection (LapCompleted rising edge)
                                          ▼
   nominal_writer.py  persistent DATASET → dataset.get_write_stream → enqueue (non-blocking)
                                          ▼                                   │
          engine.py (background thread)  ──emit(status/log/driver_request)──▶
                       EventBus ──WebSocket──▶ React dashboard (browser, localhost)
                                          │   ▲ provide_driver / apply_channels (REST)
   screen (DXGI) ─▶ video_worker.py (separate process: GStreamer → WHIP) ─▶ persistent VIDEO
                       started/stopped per session by session.py; linked once to the
                       ASSET (asset.add_video) so every run on it sees the video
```

The control surface is a **local web app**, not a desktop window: a FastAPI server
(`iracing_nominal/web`) runs the engine in a background thread and serves a built
**React** dashboard at `http://127.0.0.1:8000`. The engine still runs on this PC —
it reads iRacing's shared memory, captures the screen, and drives UI automation,
none of which can move to a remote host — so "web app" here means *local server +
browser*, reachable only from this machine. A small `pystray` icon (optional) opens
the dashboard and quits the server; with it absent the app runs headless and you
reach it by its bookmarked URL. Binding `127.0.0.1:8000` doubles as the
single-instance guard (a second launch can't bind the port, so it exits).

A **live** video resource (WHIP, video-only, real-time) is linked to the asset and
stays timestamp-synced to the run.

Video, when enabled, runs in its **own process** so a GStreamer crash or stall
can't touch the 60 Hz telemetry loop, and stopping is a guaranteed terminate.
One persistent video resource is reused across sessions (RID cached like the
dataset); each frame carries an absolute wall-clock timestamp, so the run's time
window slices the matching video segment with no manual offset.

The iRacing SDK exposes telemetry via a **local memory-mapped file**; reads are
paced by `freeze_var_buffer_latest()` which blocks on the sim's data-valid event,
so the loop matches the publish rate exactly. Nominal's write stream is
**non-blocking** with background batching, so the network never stalls the loop.

## Setup

```powershell
# 1. Create venv + install deps (already done if you used the installer)
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Configure credentials
copy config.example.toml config.toml
#   then edit config.toml — set nominal.token (and base_url if NOT on the
#   gov cloud; the SDK default is https://api.gov.nominal.io/api).

# 3. (Optional) Rebuild the dashboard - only if you change the front end.
#    The built bundle is committed, so a fresh clone already runs without Node.
cd iracing_nominal\web\frontend
npm install
npm run build          # -> iracing_nominal/web/static/dist (served by the app)
cd ..\..\..
```

### Dashboard (web UI)

The control panel is a React app served by the local FastAPI server. **Node.js is
needed only to *build* it** — once `web/static/dist` exists, the running app
(`run.pyw` / `python -m iracing_nominal`) serves it with no Node at runtime.

```powershell
# Production: build once, then just run the app — it opens the browser for you.
cd iracing_nominal\web\frontend; npm run build; cd ..\..\..
.venv\Scripts\python.exe -m iracing_nominal        # -> http://127.0.0.1:8000

# Development (hot reload): run the Python server and the Vite dev server side by
# side. Vite (:5173) proxies /api + /ws to the Python server (:8000).
.venv\Scripts\python.exe -m iracing_nominal        # terminal 1 — API + engine
cd iracing_nominal\web\frontend; npm run dev        # terminal 2 — open :5173
```

### Live video (optional)

Streaming screen capture additionally needs **GStreamer 1.20+** on the system:

1. Install the **MSVC 64-bit** GStreamer runtime (pick the **Complete** install so
   the `d3d11` + `nvcodec` plugins are included) from
   <https://gstreamer.freedesktop.org/download/>.
2. Add its `bin` to PATH (e.g. `C:\gstreamer\1.0\msvc_x86_64\bin`), then re-open
   the shell so `gst-inspect-1.0` resolves.
3. `requirements.txt` already pulls the `nominal[video]` wheel; set `video.enabled
   = true` in `config.toml`.
4. Confirm everything resolves:
   ```powershell
   .venv\Scripts\python.exe scripts\probe_video.py
   ```

## Verify (in order)

```powershell
# A. Nominal path only — no iRacing needed. Streams synthetic data to a test run.
.venv\Scripts\python.exe scripts\test_nominal.py

# B. iRacing reader only — no Nominal needed. Load a session, then:
.venv\Scripts\python.exe scripts\probe_telemetry.py

# C. Video path only — no iRacing needed. Streams ~15s of screen capture to a video.
.venv\Scripts\python.exe scripts\test_video.py

# D. Leaderboard path — read-only query of lap events (add --seed to write demo laps).
.venv\Scripts\python.exe scripts\test_leaderboard.py

# E. One-click launch — status + calibration helper for the iRacing Test Drive flow.
.venv\Scripts\python.exe scripts\test_launch.py

# F. Full app — serves the dashboard at http://127.0.0.1:8000 and opens it.
#    (Build the front end first: web/frontend `npm run build`.)
.venv\Scripts\python.exe -m iracing_nominal
```

> **Video performance note:** capture + encode runs on the same PC as iRacing.
> Watch sim FPS and Task Manager → GPU → **Video Encode** during a session. If the
> default path software-encodes and costs frames, set `video.custom_pipeline` to a
> GPU-resident DXGI→NVENC bin (commented example in `config.toml`) — capture and
> encode then stay on the GPU.

## Desktop shortcut

Adds a Desktop icon that launches the windowless tray app (no admin required):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_desktop_shortcut.ps1
# remove with:  ... install_desktop_shortcut.ps1 -Remove
```

The icon (`assets\iracing_nominal.ico`) is generated from the app's mark by
`scripts\make_icon.py` — re-run that if you change the logo.

## Auto-start at logon

Adds a per-user **Startup-folder shortcut** (no admin required) that launches the
windowless tray app at every logon:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
# remove with:  ... install_autostart.ps1 -Remove
```

## Multi-user (every account on one PC)

Both scripts above are **per-user**: they write to the calling user's Desktop and
Startup folder, so each account that wants the app runs them once. That works
only if the app itself sits where every account can reach it.

**It must not live in a user profile.** `C:\Users\<name>\...` is readable by that
user and Administrators only, so an install under one profile is invisible to
every other account. The app also writes `config.toml`, `roster.json`,
`connection_state.json` and its log *next to the code*, so the install directory
has to be **writable**, not just readable — which rules out `Program Files`.

The intended layout, all on all-users paths:

```
C:\ProgramData\iRacingNominal\
  app\         <- this repo (config.toml, roster.json, state, log live here)
  python312\   <- the interpreter the venv is built from
  app\.venv\   <- created from ..\..\python312\python.exe
```

Set it up once, from an account with admin rights:

```powershell
# 1. Shared root, writable by every account
mkdir C:\ProgramData\iRacingNominal
icacls C:\ProgramData\iRacingNominal /grant "BUILTIN\Users:(OI)(CI)M" /T

# 2. Put Python somewhere all accounts can read. Either install Python 3.12
#    with "for all users", or copy an existing per-user install:
xcopy "%LOCALAPPDATA%\Programs\Python\Python312" C:\ProgramData\iRacingNominal\python312 /E /I

# 3. Clone + build the venv from the SHARED interpreter (a venv is not
#    relocatable - pyvenv.cfg hardcodes both the base and its own path)
cd C:\ProgramData\iRacingNominal
git clone https://github.com/epalosh/iRacing-To-Nominal.git app
cd app
..\python312\python.exe -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 4. Shortcuts for every account, present and future (prompts for UAC once)
powershell -ExecutionPolicy Bypass -File scripts\install_allusers.ps1
# remove with:  ... install_allusers.ps1 -Remove
```

`install_allusers.ps1` writes to the **Public Desktop, All Users Start Menu and
All Users Startup** folders, so accounts that have never logged in yet get the
app too. Those folders are Administrators-only, hence the one UAC prompt. The
per-user scripts still work from the shared path if you'd rather opt accounts in
one at a time.

### What all accounts share, and what they don't

`config.toml` sits in the install directory, so **every account uses the same
credentials** — the same `nominal.token`, the same Supabase keys, the same
Nominal workspace. Any user of this PC can read that file, so treat the shared
install as trusted-users-only. The same is true of `roster.json` and the lap
history: one shared roster, one shared leaderboard, regardless of who is logged in.

### Two runtime limits worth knowing

**The app must run in the same Windows session as iRacing.** The SDK's
memory-mapped file is `Local\IRSDKMemMapFileName` — the `Local\` namespace is
per-session, so a copy running under account A cannot see iRacing running under
account B. There is no single background instance that serves everyone; whoever
is racing runs their own.

**The single-instance guard is machine-wide, not per-session.** It works by
binding `127.0.0.1:8000`, and loopback is shared across sessions. With Fast User
Switching (two accounts logged in at once), the second launch sees the port taken
and just opens the browser onto the *first* account's dashboard instead of
starting its own. That is usually what you want — it stops two copies fighting
over one Nominal run and one video stream. If you genuinely need concurrent
instances, give each account its own port with the `IRN_PORT` environment
variable.

## Configuration (`config.toml`)

| Key | Meaning |
|---|---|
| `nominal.token` | API token (required). |
| `nominal.base_url` | Empty = SDK default (gov cloud). Set for commercial/self-hosted. |
| `nominal.dataset_rid` | Reuse an existing dataset; empty = auto-create + cache its RID. |
| `stream.profile` | Channel bundle: `essentials` / `race_analysis` / `full` / `custom`. |
| `[stream.categories]` | Per-category on/off overrides (tires, weather, opponents, …). |
| `stream.allow` / `deny` | Explicit channel-name globs (deny > allow > category). |
| `stream.expand_opponents` | Raw per-opponent `CarIdx*` expansion (off = stable relative gaps). |
| `stream.batch_size` / `max_wait_seconds` | Write-stream batching. |
| `workbook.template_rid` | "Lap Analysis" template a clicked leaderboard lap opens against its run. |
| `launch.enabled` / `[[launch.preset]]` | One-click Race buttons (car+track presets via Test Drive). |
| `launch.iracing_ui_path` | Path to `iRacingUI.exe` (started if not already running). |
| `session.driver_prompt_timeout` | Seconds before defaulting the driver. |
| `video.enabled` | Master switch for live video (needs GStreamer + `nominal[video]`). |
| `video.source` / `monitor_index` | Capture source (`display`/`camera`/`rtsp`/`udp_rtp`) and which monitor. |
| `video.resolution` / `fps` / `bitrate_kbps` / `codec` | Encoding for raw sources. |
| `video.video_rid` | Reuse an existing video; empty = auto-create + cache its RID. |
| `video.custom_pipeline` | Tier-B GStreamer bin (e.g. DXGI→NVENC); overrides source + encoding. |

## Leaderboards & click-to-workbook

Every completed lap is a Nominal **event** carrying `lap_time_s`, `driver`,
`track`, `track_config`, `car`, and its run. The **Leaderboards** window
(`OPEN LEADERBOARDS` on the dashboard) filters those events by track / car /
config and ranks them — no separate database. Clicking a lap's **Open ↗** opens
a Nominal **workbook** for that lap's run, focused on the lap window. Build a
"Lap Analysis" workbook once in the Nominal UI (Speed/Throttle/Brake/Steering/
Gear/RPM vs time, a Lat/Lon track map, the video panel), save it as a template,
and put its RID in `[workbook].template_rid`; without one, the lap opens the run
page instead. Stable channel names (from the channel profiles) are what make a
single template work across every run.

## One-click launch (UI automation)

iRacing has **no public launch API** — no URL scheme, no command-line session
join. The one-click "Race" buttons therefore drive the `iRacingUI` Electron app:
bring it up, open **Test Drive**, pick the preset car+track+config, hit Drive. The
telemetry engine then auto-detects the session over shared memory.

The `iRacingUI` Chromium content exposes **no usable accessibility tree** (a UIA
probe sees only the title-bar buttons — see `scripts/probe_uia.py`), so the click
path is a **coordinate recipe** (`recipe_file` per preset) replayed with pyautogui.
`launcher.py` first maximizes + foregrounds the UI (robustly, via
`AttachThreadInput`) and pins it topmost for the duration so nothing occludes a
click. The selection itself is robust — each car/track is chosen by **typing its
name into the search box and clicking the single result**, not by pixel-matching a
list. **Coordinates assume a maximized UI at 1920×1080**; recalibrate the JSON for
other resolutions (`scripts/test_launch.py` and `--run` help).

A calibrated, working recipe ships for **Global Mazda MX-5 Cup · Okayama Full
Course** (`assets/launch/mx5_okayama.json`). Set `[launch].enabled = true` and add
`[[launch.preset]]` entries with `car` / `track` / `config` / `recipe_file`. On the
first sim load iRacing shows a one-time **Sim Display Mode** prompt — tick "Always
use this device" so the flow stays one-click (the recipe also tolerates it).

## Notes

- String-valued telemetry is skipped on the numeric stream; the driver name is
  preserved via tag/label/property/event and the numeric `DriverId` channel.
- The UI-automation deps (`pyautogui`, `opencv-python`) are optional — the app
  degrades gracefully without them (window focus works; the click path needs them).
