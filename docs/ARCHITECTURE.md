# Architecture

`viewer.py` owns Qt widgets, keyboard actions, modal previews, stable selection state, and a background worker interface. It never runs transfer hashing, metadata extraction, scanning, or image decode in GUI callbacks. QtMultimedia handles playback in the same viewing area.

The QObject worker runs in a dedicated QThread and owns its SQLite connection. It serializes catalog writes and transfer operations. Filesystem notifications mark the root dirty; a 1.5-second timer debounces updates and retries unsettled copies, with a complete reconciliation every 15 seconds to cover missed notifications. Roots with watcher failures continue through polling. `indexer.py` uses Windows device/file identity to preserve an item across renames, and a size/mtime/timezone/extractor signature to invalidate only changed items. Newly observed or changing files must stabilize before indexing. Metadata extraction batches up to 128 paths per ExifTool process; progress snapshots let the viewer appear before all metadata is finished.

`metadata.py` implements metadata/filename/filesystem timestamp precedence. Explicit offsets are retained; naive camera timestamps use the configured IANA timezone, initially America/Los_Angeles. Pixel filenames and Unix milliseconds use UTC. QuickTime container CreateDate uses UTC with a recorded assumption. Original metadata, confidence/source, and the effective epoch are persisted; the model leaves space for future non-destructive offsets.

`cache.py` owns a thread-safe byte-budgeted LRU of display-sized QImages, separate from the widgets. Three decode workers load the current image and prefetch six ahead/three behind relative to navigation direction. Obsolete queued jobs are canceled, and completed stale jobs cannot repaint the current item. Full-resolution zoom only requests the current file. JPEG draft decoding avoids unnecessary full-resolution work when the format supports it. Disk JPEG thumbnails are keyed by identity and signature and reused by the filmstrip. FFmpeg produces video posters without creating multiple QMediaPlayer instances. HEIF is decoded through pillow-heif, and unsupported images attempt ExifTool embedded previews before displaying an explanation.

`selection.py` stores an inclusive identity snapshot and exclusions. The GUI retains this snapshot across updates and sessions; it flags revised membership and invalidates stale confirmation previews.

`transfers.py` is GUI-independent and uses injectable fault hooks. It validates paths, copies, verifies, publishes, locks, journals, and cleans source handles. Undo calls the same verified transfer primitive. Recovery reports hash actual surviving files. Its Windows file-handle behavior is intentionally platform-specific.

`catalog.py` provides WAL/FULL SQLite persistence for metadata, manifests, transaction hashes/states, root settings, recent events, session position, pending selections, display rotations, timezone, and cache budget. The disk cache is disposable and derives its keys from catalog identities/signatures.

`dependencies.py` locates PATH or project-local ExifTool and the wheel-bundled FFmpeg executable. Setup does not edit PATH or replace system Python. The launcher starts the project-local Python GUI interpreter.
