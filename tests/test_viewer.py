import os
import time
import statistics
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from event_horizon.viewer import Viewer
from event_horizon.cache import ImageCache
from event_horizon.indexer import Item


def wait(app, predicate, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.02)
    assert predicate()


def test_viewer_navigation_live_cache_and_root_switch(tmp_path):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / 'synthetic'
    root.mkdir()
    for n in range(12):
        Image.new('RGB', (1600, 1000), (n * 20, 100, 150)).save(root / f'20260614_1200{n:02}.jpg')
    window = Viewer(tmp_path / 'state', str(root))
    window.show()
    try:
        wait(app, lambda: len(window.items) == 12)
        wait(app, lambda: not window.image.pixmap().isNull())
        assert window.read_only
        QTest.keyClick(window, Qt.Key.Key_S)
        QTest.keyClick(window, Qt.Key.Key_End)
        assert window.position == 11
        assert len(window.selection.members(window.current().identity)) == 12
        QTest.keyClick(window, Qt.Key.Key_Left)
        assert window.position == 10
        wait(app, lambda: len(window.cache.data) >= 7)
        cached = set(window.cache.data)
        identity = window.current().identity
        (root / '20260614_120000.jpg').unlink()
        wait(app, lambda: len(window.items) == 11)
        assert window.current().identity == identity
        assert cached <= set(window.cache.data)
        assert window.selection.changed(window.items)
        other = tmp_path / 'second'
        other.mkdir()
        Image.new('RGB', (40, 40)).save(other / 'new.png')
        window.set_root(str(other))
        wait(app, lambda: len(window.items) == 1)
        assert window.read_only
    finally:
        window.close()
        app.processEvents()


def test_bidirectional_cache_latency_and_lru(tmp_path):
    cache = ImageCache(tmp_path / 'thumbs', budget=64 * 1024 * 1024)
    items = []
    for n in range(16):
        p = tmp_path / f'{n}.jpg'
        Image.new('RGB', (4000, 3000), (n * 15, 80, 100)).save(p)
        items.append(Item(str(n), str(p), 0, str(p.stat().st_size), p.stat().st_size, {}))
    cold = []
    for item in items:
        start = time.perf_counter()
        cache.decode(item, 1280, 720)
        cold.append((time.perf_counter() - start) * 1000)
    warm = []
    for item in items + list(reversed(items)):
        start = time.perf_counter()
        assert cache.get((item.identity, item.signature, 1280, 720)) is not None
        warm.append((time.perf_counter() - start) * 1000)
    assert max(warm) < 50
    assert len(list((tmp_path / 'thumbs').glob('*.jpg'))) == 16
    print(f'\nPERF 16 synthetic 12MP JPEGs, 1280x720: cold median={statistics.median(cold):.2f}ms; warm p95={sorted(warm)[int(len(warm)*.95)]:.3f}ms; RAM={cache.bytes / 1048576:.1f}MiB')
    cache.budget = 4 * 1024 * 1024
    cache.put(('new',), cache.decode(items[0], 1280, 720))
    assert cache.bytes <= cache.budget
