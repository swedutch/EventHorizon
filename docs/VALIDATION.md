# Validation record

## Video hang fix

The regression suite now has 48 tests. The reported photo → S → video → S → Left sequence is exercised with generated H.264 and 3840×2160/60-fps HEVC media, including repeated rapid entry/exit. Tests verify that S and filmstrip layout changes do not restart the video helper, navigation remains responsive, selection survives, and full-size video-poster decodes are not scheduled. Additional tests inject a hung process, a crashing process, and malformed output; validate stale-frame rejection; and exercise pause/resume, replay, and file-handle release before a transfer can begin.

Windows recorded AppHangB1 and a contemporaneous memory-pressure warning for the reported session. That does not identify the original native stack. A read-only, muted probe of the reported 4K/60 HEVC clip reproduced a failure in a QtMultimedia helper (exit status 0xC00000FD); software Qt playback was also too slow. The final implementation uses an FFmpeg frame-decoding helper with Qt audio instead of running QMediaPlayer video in the viewer.

The same clip then delivered 241 displayed frames in an eight-second probe at 1920×1080, with a 0.17 ms stop call, a maximum observed parent heartbeat gap of 43.59 ms, and a helper-job peak commit of 401,133,568 bytes (about 383 MiB). No playback errors occurred, the helper released its file handles, and the file's size/mtime remained unchanged. No original media was moved, rewritten, deleted, or used for destructive tests. These measurements are specific to this machine and clip; they do not prove that every codec or device will play at real time.

A subsequent probe played the entire approximately 20-second clip: 603 frames were displayed, no decoding errors occurred, stop returned in 0.27 ms, and helper peak commit was 401,788,928 bytes. The source size/mtime again remained unchanged. This run overlapped regression tests; the maximum parent heartbeat gap was 60.58 ms.

Run the full suite with `.\.venv\Scripts\python.exe -m pytest -q --junitxml=test-results\pytest-video.xml`. `scripts/probe_video.py` is an explicit read-only diagnostic for a supplied path; it mutes audio and saves no media frames. GUI diagnostics are local under the state directory's `logs` subfolder.

## Coordinated interface upgrade

The interface regression suite now includes 41 tests (the original 32 plus nine additional cases). Added checks cover Focus/contact-sheet/filmstrip transitions, identity preservation, spatial navigation, dialog typing isolation, keyboard-accessible help/menu, toolbar pinning and mouse reveal, and explicit read-only event browsing with live updates and queue restoration. The event assignment/final-item/Undo workflow now runs in both Focus and grid modes. A separate grid deletion/Undo test checks selection retention, chronological restoration, and cache preservation.

Cache tests verify that contact-sheet requests are restricted to 200×130 thumbnails, scheduling is bounded, and revisiting cached grid rows does not trigger further decoding. A persistent-thumbnail test fails if the original image is reopened. A 10,000-item grid test verifies viewport virtualization, no per-file QLabel widgets, responsive column changes, date separators, and visibility of the final item.

`scripts/render_interface.py` renders Focus plus filmstrip, contact sheet, keyboard help, and read-only event browsing using a disposable synthetic collection. The resulting PNGs under `test-results/` were visually inspected. This is actual Qt widget rendering, not a design mockup; it remains offscreen validation rather than a manual desktop session.

Run the complete suite with `.\.venv\Scripts\python.exe -m pytest -q -s --junitxml=test-results\pytest-ui.xml`. The transfer engine, catalog, indexer, and image-cache source files are unchanged by this upgrade.

Recorded November 19, 2026 (America/Los_Angeles), on the development Windows machine with project-local Python 3.12.14. Installed versions are in `requirements-lock.txt`. ExifTool 13.64 was installed from its official Windows distribution; FFmpeg is supplied by imageio-ffmpeg.

## Automated checks

**32 tests pass.** The suite exercises:

- Inclusive S/F selection, single-item selection, backward selection, final-item F, and exclusions.
- Single-day/multi-day folder naming and invalid descriptions.
- Bulk verified assignment and durable verified Undo.
- Existing-event assignment independent of timestamps and recoverable quarantine deletion.
- Existing filename collisions, Undo source collisions, and edited destination refusal.
- Copy failure, simulated disk-full write failure, checksum mismatch, and attempted source mutation while locked.
- Injected interruption at planned, hashed, copied-file, verified, finalizing, finalized, cleaning, and complete boundaries.
- Six **separate-process abrupt exits** via `os._exit`, followed by reopening SQLite and inspecting actual surviving copies.
- Root containment and unsafe paths.
- External additions, removal, rename, and Explorer-style restoration with stable identities.
- Camera subdirectories, event-folder exclusion, root switching, and Unicode/space-containing roots.
- Pixel UTC timestamps, local EXIF timestamps, and low-confidence filesystem fallback.
- Actual HEIC decoding, generated H.264 MP4 playback with a valid received video frame, play/pause, and video-poster decoding.
- Qt keyboard navigation, cache preservation after removal, selection-change flags, read-only default, explicit root authorization, inclusive GUI event commits, next-item advancement, and Undo through the worker/UI.
- Bidirectional full-screen-resolution cache lookup, LRU budget eviction, and persistent thumbnail creation.

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -s --junitxml=test-results\pytest.xml
```

The local JUnit artifact is `test-results/pytest.xml`, intentionally ignored by Git. Tests use only generated files under pytest temporary directories. Initial hard-link publication failed inside the sandbox and passed outside it; publication was subsequently replaced by a Windows no-replace, write-through rename of the verified temporary copy. The final suite passes inside the sandbox.

## Performance observations

| Workload | Measured result |
| --- | --- |
| 10,000 generated JPEG files, five source camera folders | 18.53 seconds cold metadata/catalog scan |
| Same 10,000 files, unchanged | 2.73 seconds full reconciliation |
| 16 synthetic 12MP JPEGs decoded for 1280×720 view | About 66–76 ms median cold decode across runs |
| Same decoded images, forward/back cache hits | 0.002–0.005 ms p95 lookup |
| Decoded cache storage for that set | 42.2 MiB |
| Actual Qt rendering, 12 warmed forward/back transitions | 2.91 ms median, 6.02 ms p95 in the final rendered check |

Cache lookup timings are **not** end-to-end navigation times. The Qt figure includes conversion/render preparation in an offscreen window; it does not include a physical monitor's refresh latency. The 10,000-file corpus uses small generated JPEGs, while the decode benchmark uses 12MP images. These are reproducible baselines, not throughput guarantees for arbitrary cameras, large videos, NAS roots, or cold storage.

Reproduce using `scripts/benchmark_catalog.py`, `scripts/render_smoke.py`, and `tests/test_viewer.py`. The render script writes `test-results/viewer.png` and `viewer-measurements.json`; the actual rendered layout was inspected. A font-loading issue specific to Qt's offscreen platform was corrected in the render script, and filmstrip item widths were improved after inspection.

## Native desktop validation boundary

The Windows application was launched against 24 synthetic demo JPEGs in read-only mode. The Windows computer-use helper failed to bind its reported window, returning an owner-identity mismatch even though the owner strings matched. Native manual visual inspection through that helper was therefore not completed. The actual Qt UI was rendered and inspected independently, and its interactions were exercised through QTest and controller integration tests.

No real archive was selected, write-enabled, reorganized, deleted, or rotated during development. Physical power loss, every RAW camera model, and network filesystem failure behavior remain unvalidated; see `LIMITATIONS.md`.
