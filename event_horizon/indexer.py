import os
import time
from dataclasses import dataclass
from pathlib import Path
from .metadata import MEDIA, EVENT, capture, extract_batch
from .dependencies import exiftool


@dataclass(frozen=True)
class Item:
    identity: str
    path: str
    stamp: float
    signature: str
    size: int
    metadata: dict


class Indexer:
    def __init__(self, root, catalog, timezone='America/Los_Angeles', include_subfolders=True):
        self.root = Path(root).resolve()
        self.catalog = catalog
        self.timezone = timezone
        self.include_subfolders = include_subfolders
        self.observed = {}
        self.unsettled = True

    def scan(self, progress=None):
        previous = {r[0]: r for r in self.catalog.db.execute(
            'SELECT identity,path,stamp,signature,metadata FROM media WHERE root=?', (str(self.root),))}
        result = []
        self.unsettled = False
        pending = []
        import json
        for directory, folders, files in os.walk(self.root, followlinks=False):
            if not self.include_subfolders:
                folders.clear()
            folders[:] = [f for f in folders if not f.startswith('.') and not
                          (Path(directory) == self.root and EVENT.match(f)) and
                          not Path(directory, f).is_symlink() and not Path(directory, f).is_junction()]
            for name in files:
                p = Path(directory, name)
                if p.suffix.lower() not in MEDIA or name.startswith('.'):
                    continue
                try:
                    if p.is_symlink():
                        continue
                    s = p.stat()
                    identity = f'{s.st_dev}:{s.st_ino}'
                    sig = f'{s.st_size}:{s.st_mtime_ns}:{self.timezone}:{bool(exiftool())}'
                    old_sig, since = self.observed.get(str(p), ('', time.monotonic()))
                    if old_sig != sig:
                        self.observed[str(p)] = (sig, time.monotonic())
                        self.unsettled = True
                        continue
                    if time.monotonic() - since < 1.0:
                        self.unsettled = True
                        continue
                    old = previous.get(identity)
                    if old and old[3] == sig:
                        stamp, meta = old[2], json.loads(old[4])
                    else:
                        pending.append((p, identity, sig, s.st_size))
                        continue
                    result.append(Item(identity, str(p), stamp, sig, s.st_size, meta))
                except (OSError, ValueError):
                    continue
        for offset in range(0, len(pending), 128):
            batch = pending[offset:offset + 128]
            metadata = extract_batch([entry[0] for entry in batch])
            for p, identity, sig, size in batch:
                try:
                    stamp, meta = capture(p, self.timezone, metadata.get(str(p.resolve()), {}))
                    # Never publish metadata for a file that changed during extraction.
                    stat = p.stat()
                    if f'{stat.st_size}:{stat.st_mtime_ns}:{self.timezone}:{bool(exiftool())}' != sig:
                        continue
                    result.append(Item(identity, str(p), stamp, sig, size, meta))
                except (OSError, ValueError):
                    continue
            if progress:
                progress(sorted(result, key=lambda i: (i.stamp, i.path.casefold())))
        result.sort(key=lambda i: (i.stamp, i.path.casefold()))
        with self.catalog.db:
            self.catalog.db.execute('DELETE FROM media WHERE root=?', (str(self.root),))
            self.catalog.db.executemany('INSERT OR REPLACE INTO media VALUES (?,?,?,?,?,?)', [
                (i.identity, str(self.root), i.path, i.stamp, i.signature, json.dumps(i.metadata)) for i in result])
        return result
