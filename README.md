# Event Horizon

A native Windows 11, keyboard-first photo/video viewer and verified media organizer. Python 3.12, PySide6, QtMultimedia, Pillow/HEIF, ExifTool, FFmpeg, watchdog, and SQLite.

**Every root opens read-only.** Browsing never organizes or deletes media. Ctrl+W asks you to authorize the named root for the current session. No NAS transfer is performed.

## Start

On this checkout, the project-local `.venv` and ExifTool are already installed. Double-click **Launch Event Horizon.cmd**. Press **Ctrl+O** to select a media root. The last root and viewed item are restored on subsequent launches, still read-only.

For a fresh checkout on Windows 11:

1. Install Python 3.12 (64-bit) with the Python launcher.
2. Double-click **Setup.cmd**. It installs dependencies into `.venv`, including a local FFmpeg binary and HEIC decoder. It also attempts a project-local ExifTool installation.
3. Double-click **Launch Event Horizon.cmd**.

Nothing changes your system Python or system PATH. If automatic ExifTool setup is unavailable, follow the [official Windows installation instructions](https://exiftool.org/install.html): put `exiftool.exe` and its adjacent `exiftool_files` directory under `tools/exiftool/`, or install it on PATH. ExifTool integration works without writing metadata to originals.

Command-line launch:

```powershell
.\.venv\Scripts\python.exe -m event_horizon --root "D:\Your Media Folder"
```

The default state location is `%LOCALAPPDATA%\EventHorizon`; `--state-dir PATH` overrides it. The SQLite catalog/journal and thumbnail cache live there, outside the media root.

### Explorer right-click menu

Double-click **Install Right Click Menu.cmd** once to add **Open in Event Horizon** for your Windows account. Right-click a folder or drive to open it as the root, right-click empty space inside a folder to open that folder, or right-click any file to use its containing folder as the root. On Windows 11, the action may be under **Show more options** (Shift+F10). Every launch still opens read-only.

The registration uses this checkout's absolute path and project-local Python, without changing default file associations or requiring administrator rights. If you move the checkout, run the installer again. **Remove Right Click Menu.cmd** removes only these Event Horizon menu entries.

## Organize an event

Navigate to the first file and press **S**. Navigate freely, then press **F** on the last file. **Both endpoints are included, including the final item in the collection.** Press **X** to exclude/reinclude individual files while retaining the range.

Enter the event description. The review shows the date-derived folder name, first/last capture dates, file count, byte count, destination, and every source file. Existing destination filenames and duplicate basenames are refused. An existing event folder is explicitly identified before adding files. Cancel preserves the selection and viewer position.

Examples: `2026-06-14 Sailing`, `2026-07-26 to 08-08 Sweden`, `2026 Misc`. Cross-year ranges include the second year. Use distinct descriptions for separate events on one day.

Selections retain an identity snapshot. External additions are not silently included; missing files are omitted only in an explicitly revised review. Any timeline change during the confirmation itself causes a safe refusal and a request to review again.

**A** opens a searchable picker of event-named direct child folders, including previous sessions. Recent destinations come first. Timestamps never restrict assignment. A affects the current file and preserves an active S/F snapshot. **M** assigns the current file to its capture-year Misc folder.

After a successful transfer the viewer selects the next unorganized item. Event folders, hidden folders, transfer artifacts, and quarantine are excluded from the timeline. Source camera subdirectories are scanned recursively; links and junctions are skipped.

## Keyboard reference

### Coordinated viewing modes

**Focus** keeps the existing fit-to-screen photo/video viewer. Its floating bottom toolbar appears on mouse movement and hides after inactivity; **P** pins it. The menu remains discoverable in the upper-right corner (**F10** opens it by keyboard). A pending event retains a visible selection badge even when the toolbar hides.

**G** switches to a virtualized contact sheet without changing the selected file. Arrow keys navigate spatially; Page Up/Down move by grid pages; Enter opens the highlighted item in Focus. Date separators group the timeline. Blue outlines identify the current item, green cards identify included event members, and VIDEO / ? DATE badges identify videos and timestamps without high confidence. Thumbnail size is configurable under Menu → View and persists across launches.

**Tab** toggles a centered strip of nearby files in Focus. It highlights the current item, included event members, and exclusions. Switching from the grid back to Focus restores the previous filmstrip preference. The toolbar shows the inclusive count, S start filename, and current F endpoint; changed membership is flagged for review.

Hover over the filmstrip and use the mouse wheel to scroll it horizontally (down moves right, up moves left); touchpad scrolling works too. Over a photo, wheel up to zoom in toward the pointer and wheel down to return toward fit-to-screen, up to 8× the fitted size. **Z** still toggles native-resolution viewing. Wheel browsing never changes event membership or edits the photo.

**Ctrl+E** opens the existing-event picker for browsing, always read-only. Its content is separate from the unorganized timeline. **Ctrl+U** returns to the queue with the prior item and pending selection retained, including unrelated updates received while browsing. Organizing and Undo are blocked in event-browse mode. **A** remains the separate command for assigning a queue item to an event.

**H**, **?**, or **F1** opens the keyboard guide. The same commands are available through the menu. Read-only restrictions display nonmodal feedback and never silently enable writes.

| Key | Action |
| --- | --- |
| Left / Right | Previous / next |
| Home / End | First / last |
| Space | Video play / pause |
| S / F | Inclusive event start / finish |
| X | Exclude/reinclude current file in pending range |
| A / M | Existing event / yearly Misc |
| Delete | Verified transfer into recoverable quarantine |
| Ctrl+Z | Checksum-verified Undo |
| Ctrl+, / Ctrl+. | Counterclockwise / clockwise display rotation |
| Tab | Filmstrip |
| G / Enter | Toggle contact sheet / open highlighted item in Focus |
| Up / Down | Spatial row navigation in contact sheet |
| Page Up / Page Down | Contact sheet page navigation |
| P | Pin / unpin the floating toolbar |
| F10 | Open the command menu |
| Ctrl+E / Ctrl+U | Browse existing event read-only / return to queue |
| Z | Full-resolution view, with scrollbars |
| F11 | Full screen / window |
| Esc | Close overlay, exit zoom, or leave full screen |
| Ctrl+O | Select root |
| Ctrl+W | Enable organizing with named-root confirmation / return to read-only |
| Ctrl+T | Set local camera IANA timezone |
| Ctrl+B | Set decoded-image RAM budget |
| Ctrl+R | Inspect actual files for incomplete operations |
| H / ? / F1 | Shortcut help |
| Alt+F4 | Close; waits for an active organization operation |

Dialog typing is isolated from viewer shortcuts. Rotation is persistent, nondestructive display orientation; it never recompresses JPEGs or rewrites RAW files.

Video playback runs in a separate, memory-limited helper using FFmpeg for frames and Qt for audio. Navigating away terminates that helper without waiting on codec teardown in the UI. Video previews are capped at 1920×1080 and 30 fps; original files are unchanged. Space pauses/resumes or restarts a finished clip. If decoding fails or stalls, the viewer stays usable and offers Space to retry.

Local diagnostic logs are written under `%LOCALAPPDATA%\EventHorizon\logs` (or `--state-dir`'s `logs` folder). They include bounded application logs and Python thread stacks on a long UI stall; no media frames are stored or uploaded. A read-only, muted probe is available as `python scripts/probe_video.py "path-to-video"` for troubleshooting.

## Safety and recovery

To hide backup copies or other nested media, uncheck **Menu → Browse → Include subfolders**. This browsing preference is saved across restarts and applies to the queue and read-only event browsing. The toolbar says **This folder only** when disabled. Existing installations keep recursive browsing until you turn it off; organized event folders remain separate from the queue either way.

Finishing an event prepares its review on a separate worker so new-file metadata indexing cannot hold up the dialog. No transfer starts until you accept the review. After acceptance, the toolbar shows any wait for indexing/video release, then hashing, per-file copying and verification, publication, and cleanup. Large videos can still take time because the complete batch must verify before any original is removed.

Assignments copy to unique destination temporary files, flush, independently hash-read each copy, and verify the **entire batch** before source cleanup. Publication cannot overwrite an existing name. Source and destination locks protect verified bytes through cleanup. SQLite records explicit transaction states and per-file cleanup progress.

Deletion uses `.event-horizon-trash/<transaction>/` under the root. It is recoverable with Ctrl+Z and has **no automatic expiry or purge**. This deliberately uses the application's verified journal instead of depending on Explorer Recycle Bin integration. Undo restores the original path by the same copy/verify/remove protocol; collisions or edited destination bytes stop it safely.

Read [SAFETY.md](docs/SAFETY.md) before relying on recovery. Incomplete transfers are never silently purged or automatically retried. The startup/ Ctrl+R report inspects actual source, destination, and temporary bytes and compares them with journal hashes. Ambiguous interrupted operations require manual review.

## Validation

```powershell
.\.venv\Scripts\python.exe -m pytest -q -s --junitxml=test-results\pytest.xml
.\.venv\Scripts\python.exe scripts\create_demo.py
.\.venv\Scripts\python.exe scripts\render_smoke.py
.\.venv\Scripts\python.exe scripts\benchmark_catalog.py
```

Tests create synthetic files in disposable directories. The demo generator writes only the ignored project `demo-media` folder. The render check opens only that synthetic root, read-only. The 10,000-file benchmark uses a temporary directory and removes only its own synthetic collection.

See [test results and measured performance](docs/VALIDATION.md), [architecture](docs/ARCHITECTURE.md), and [known limitations](docs/LIMITATIONS.md). Hardware power-loss tolerance, every camera's RAW variant, and every network filesystem have not been proven by these tests.
