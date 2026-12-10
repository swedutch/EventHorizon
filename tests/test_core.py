import os
import time
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import pytest
from PIL import Image
from event_horizon.catalog import Catalog
from event_horizon.indexer import Indexer
from event_horizon.metadata import capture, event_name
from event_horizon.selection import Selection
from event_horizon.transfers import TransferEngine, digest, safe_path


@pytest.fixture
def collection(tmp_path):
    root = tmp_path / 'Média collection 日本'
    root.mkdir()
    cat = Catalog(tmp_path / 'state.sqlite')
    yield root, cat
    cat.close()


def files(root, count=3):
    paths = []
    for n in range(count):
        p = root / f'photo{n}.jpg'
        p.write_bytes(bytes([n]) * (2000 + n))
        paths.append(p)
    return paths


def test_inclusive_final_and_exclusions():
    s = Selection(['a', 'b', 'c', 'd'], 'b')
    assert s.members('d') == ['b', 'c', 'd']
    assert s.members('b') == ['b']
    s.excluded.add('c')
    assert s.members('d') == ['b', 'd']
    assert s.members('a') == ['a', 'b']


def test_event_naming():
    zone = 'America/Los_Angeles'
    a = datetime(2026, 7, 26, tzinfo=ZoneInfo(zone)).timestamp()
    b = datetime(2026, 8, 8, tzinfo=ZoneInfo(zone)).timestamp()
    assert event_name(a, a, 'Sailing', zone) == '2026-07-26 Sailing'
    assert event_name(a, b, 'Sweden', zone) == '2026-07-26 to 08-08 Sweden'
    with pytest.raises(ValueError):
        event_name(a, b, '../bad', zone)


def test_bulk_assignment_and_verified_undo(collection):
    root, cat = collection
    sources = files(root)
    hashes = [digest(p) for p in sources]
    destinations = [root / '2026-06-14 Event' / p.name for p in sources]
    engine = TransferEngine(root, cat)
    engine.transfer(list(zip(sources, destinations)))
    assert all(not p.exists() for p in sources)
    assert [digest(p) for p in destinations] == hashes
    engine.undo()
    assert [digest(p) for p in sources] == hashes
    assert all(not p.exists() for p in destinations)
    with pytest.raises(ValueError):
        engine.undo()


def test_progress_preserves_batch_verification_before_cleanup(collection):
    root, cat = collection
    sources = files(root)
    destinations = [root / '2026 Test' / p.name for p in sources]
    messages = []
    checks = []
    def progress(message):
        messages.append(message)
        if message.startswith('Copying'):
            checks.append(all(p.exists() for p in sources))
        if message.startswith('All destinations verified'):
            checks.append(all(p.exists() for p in sources))
            checks.append([digest(p) for p in sources] == [digest(p) for p in destinations])
    TransferEngine(root, cat, progress=progress).transfer(list(zip(sources, destinations)))
    assert len([m for m in messages if m.startswith('Copying')]) == 3
    assert checks == [True] * 5
    assert messages[-1] == 'Transfer complete.'
    assert not any(p.exists() for p in sources)
    def broken_display(message):
        raise RuntimeError('Display unavailable')
    TransferEngine(root, cat, progress=broken_display).undo()
    assert all(p.exists() for p in sources)


def test_root_only_index_does_not_extract_nested_copies(collection, monkeypatch):
    root, cat = collection
    Image.new('RGB', (20, 20)).save(root / '20260614_120000.jpg')
    nested = root / 'Copies'
    nested.mkdir()
    Image.new('RGB', (20, 20)).save(nested / '20260615_120000.jpg')
    from event_horizon import indexer as module
    calls = []
    original = module.extract_batch
    def extract(paths):
        calls.extend(paths)
        return original(paths)
    monkeypatch.setattr(module, 'extract_batch', extract)
    scanner = Indexer(root, cat, include_subfolders=False)
    scanner.scan()
    time.sleep(1.05)
    items = scanner.scan()
    assert len(items) == 1
    assert calls and all(p.parent == root for p in calls)
    scanner.include_subfolders = True
    scanner.scan()
    time.sleep(1.05)
    assert len(scanner.scan()) == 2


def test_collisions_preserve_all_sources(collection):
    root, cat = collection
    sources = files(root)
    dest = root / '2026 Event'
    dest.mkdir()
    (dest / sources[-1].name).write_bytes(b'existing')
    with pytest.raises(ValueError):
        TransferEngine(root, cat).transfer([(p, dest / p.name) for p in sources])
    assert all(p.exists() for p in sources)
    assert (dest / sources[-1].name).read_bytes() == b'existing'


@pytest.mark.parametrize('phase', ['planned', 'hashed', 'copied_file', 'verified', 'finalizing', 'finalized', 'cleaning', 'complete'])
def test_crash_recovery_every_phase(collection, phase):
    root, cat = collection
    sources = files(root)
    hashes = [digest(p) for p in sources]
    destinations = [root / '2026 Event' / p.name for p in sources]
    def crash(actual, manifest):
        if actual == phase:
            raise SystemExit('simulated power loss')
    with pytest.raises(SystemExit):
        TransferEngine(root, cat, fault=crash).transfer(list(zip(sources, destinations)))
    report = TransferEngine(root, cat).recovery_report()
    if phase != 'complete':
        assert report
    for src, dst, expected in zip(sources, destinations, hashes):
        assert (src.exists() and digest(src) == expected) or (dst.exists() and digest(dst) == expected)
    if phase in ('planned', 'hashed', 'copied_file', 'verified', 'finalizing', 'finalized'):
        assert all(p.exists() for p in sources)


@pytest.mark.parametrize('failure', ['copy', 'hash', 'diskfull', 'source_change'])
def test_failures_preserve_sources(collection, monkeypatch, failure):
    root, cat = collection
    sources = files(root)
    import event_horizon.transfers as module
    def fault(phase, manifest):
        if phase == 'copied_file' and failure == 'hash':
            Path(manifest['files'][0]['temporary']).write_bytes(b'corrupted')
        if phase == 'hashed' and failure == 'source_change':
            # Windows must prevent a writer while the source is locked.
            sources[0].write_bytes(b'changed')
    if failure in ('copy', 'diskfull'):
        def fail(*args, **kwargs):
            raise OSError(28 if failure == 'diskfull' else 5, failure)
        monkeypatch.setattr(module.shutil, 'copyfileobj', fail)
    with pytest.raises(OSError):
        TransferEngine(root, cat, fault=fault).transfer([(p, root / '2026 Event' / p.name) for p in sources])
    assert all(p.exists() for p in sources)
    assert all(p.stat().st_size >= 2000 for p in sources)


def test_undo_modified_destination_and_collision(collection):
    root, cat = collection
    src = files(root, 1)[0]
    dst = root / '2026 Event' / src.name
    engine = TransferEngine(root, cat)
    engine.transfer([(src, dst)])
    dst.write_bytes(b'user edited this')
    with pytest.raises(OSError):
        engine.undo()
    assert dst.exists()
    src.write_bytes(b'restored externally')
    with pytest.raises(ValueError):
        engine.undo()
    assert src.read_bytes() == b'restored externally'


def test_unsafe_paths(collection):
    root, cat = collection
    for path in [root.parent / 'outside.jpg', root / '..' / 'outside.jpg', root]:
        with pytest.raises(ValueError):
            safe_path(root, path)


def test_existing_event_wrong_timestamp_and_delete(collection):
    root, cat = collection
    src = files(root, 1)[0]
    dest = root / '1999-01-01 Old event'
    dest.mkdir()
    engine = TransferEngine(root, cat)
    engine.transfer([(src, dest / src.name)])
    engine.undo()
    engine.transfer([(src, root / '.event-horizon-trash' / 'one' / src.name)], 'delete')
    engine.undo()
    assert src.exists()


def test_live_reconcile_subdirectories_restoration(collection):
    root, cat = collection
    folder = root / 'Camera'
    folder.mkdir()
    p = folder / 'PXL_20260614_120000123.jpg'
    Image.new('RGB', (64, 48), 'blue').save(p)
    ignored = root / '2026-06-14 Event'
    ignored.mkdir()
    Image.new('RGB', (64, 48)).save(ignored / 'organized.jpg')
    idx = Indexer(root, cat)
    assert idx.scan() == []
    time.sleep(1.05)
    first = idx.scan()
    assert len(first) == 1
    identity = first[0].identity
    renamed = folder / 'renamed.jpg'
    p.rename(renamed)
    idx.scan()
    time.sleep(1.05)
    assert idx.scan()[0].identity == identity
    data = renamed.read_bytes()
    renamed.unlink()
    assert idx.scan() == []
    p.write_bytes(data)
    idx.scan()
    time.sleep(1.05)
    assert len(idx.scan()) == 1
    other = root.parent / 'other root'
    other.mkdir()
    assert Indexer(other, cat).scan() == []


def test_metadata_utc_local_and_fallback(tmp_path):
    p = tmp_path / 'PXL_20260614_120000123.jpg'
    Image.new('RGB', (10, 10)).save(p)
    stamp, meta = capture(p, 'America/Los_Angeles')
    assert datetime.fromtimestamp(stamp, ZoneInfo('UTC')).hour == 12
    assert meta['source'] == 'filename'
    q = tmp_path / 'unknown.jpg'
    Image.new('RGB', (10, 10)).save(q)
    _, meta = capture(q, 'America/Los_Angeles')
    assert meta['confidence'] == 'low'
