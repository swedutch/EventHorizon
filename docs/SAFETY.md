# Data integrity and recovery

## Authorization

Selecting or reopening a root always starts read-only. Ctrl+W requires explicit confirmation displaying the exact root. Authorization is session-local and is revoked when changing roots. All transfers, quarantine deletion, and Undo require this authorization and an initiating user action. Display rotation changes only application settings.

Development and validation use synthetic media only. Do not point benchmark or fault-injection code at a personal archive.

## Transaction protocol

1. Validate source/destination containment, reject traversal, links/junctions, unsafe Windows names, alternate streams, identical paths, duplicate sources/destinations, existing destination files, and missing sources.
2. Build and durably store the complete manifest. Check space for the full batch.
3. Lock directory boundaries against rename and lock sources against writes/rename/deletion using Windows handles. Record source identity, size, and modification time.
4. Read SHA-256 for every source. For Undo, require the original journal checksum.
5. Copy to unique `.eh-transfer-*` files, flush with `fsync`, preserve filesystem timestamps, and independently read/hash every copy.
6. Compare sizes, checksums, and unchanged source signatures. No source is removed during this phase.
7. Publish verified temporary copies using Windows `MoveFileExW` with `WRITE_THROUGH` and **without** replacement. This renames a newly copied temporary file; it never moves the original as the transfer mechanism.
8. Recheck published checksums. Store `finalized` durably. Lock all destination copies, recheck again, then begin cleanup.
9. Delete source files by their locked handles, recording `cleaning` per file. Closing the handles completes deletion. Store `complete` only after handles close.

States: `planned → hashed → verified → finalizing → finalized → cleaning → complete`. Ordinary failures record `attention` with the error. Abrupt termination can leave the last successful state. An exception preserves every remaining source and every incomplete artifact.

SQLite uses WAL and `synchronous=FULL`. These settings are one part of the protocol, not proof that filesystem contents are intact. Recovery always inspects actual files. Storage firmware, filesystem semantics, power-loss behavior, and broken network locking can weaken durability; local Windows volumes are the tested target.

## Undo and deletion

Undo is a new journaled transaction in the opposite direction, linked to the original before work begins. It refuses an existing original path and refuses organized files whose checksum differs from the assignment record. Only a fully verified restoration permits removing the organized copy.

Quarantine deletion uses the same verified transfer engine. It retains the media under `.event-horizon-trash` with no time-based purge. Ctrl+Z reverses a completed quarantine transaction. Explorer's own restoration is detected by the indexer and reinserted chronologically.

An engine-level `retain_sources=True` policy is available for integrations. The desktop defaults to removing sources after verification, as requested. Retained-source transactions need manual duplicate review and are not offered as ordinary Undo.

## After an interruption

1. Reopen the application on the same root in read-only mode. Keep the SQLite database, its WAL/SHM files if present, and all `.eh-transfer-*` artifacts.
2. Read the startup report, or press Ctrl+R. It shows each operation's recorded state and whether each source/destination/temporary file is absent, checksum-matching, or unverified.
3. A missing source with a matching destination is preserved media, even when the journal did not reach `complete`. Do not discard that destination. A matching temporary copy is also potentially the only good copy.
4. If both source and destination exist, retain both until you have independently verified which is authoritative. If checksums conflict or the original hash was not persisted, the application does not choose a winner.
5. Completed operations can use Ctrl+Z after enabling organizing. Incomplete operations intentionally have no automatic cleanup/resume button. Copy a verified surviving file back manually without overwriting anything, then let the live index reconcile. Inspect the report again before removing any duplicates manually.

No recovery report itself changes files. There is no automatic purging of quarantine, failed temporary copies, or ambiguous duplicates. Keep a separate backup of important media; verified organization does not replace one.
