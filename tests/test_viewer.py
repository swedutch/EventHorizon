import os
import time
import statistics
import pytest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox, QInputDialog, QDialog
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


@pytest.mark.parametrize('mode', ['focus', 'grid'])
def test_gui_assignment_final_boundary_next_item_and_undo(tmp_path, monkeypatch, mode):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / 'only synthetic'
    root.mkdir()
    for n in range(8):
        Image.new('RGB', (640, 480), (n * 25, 50, 90)).save(root / f'20260614_1200{n:02}.jpg')
    window = Viewer(tmp_path / 'state', str(root))
    errors = []
    window.show_message = errors.append
    window.show()
    confirmations = []
    def authorize(parent, title, text):
        confirmations.append(text)
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, 'question', authorize)
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('Synthetic event', True))
    timer = QTimer()
    def accept_preview():
        modal = QApplication.activeModalWidget()
        if isinstance(modal, QDialog) and modal.windowTitle() == 'Review verified transfer':
            modal.accept()
    timer.timeout.connect(accept_preview)
    timer.start(20)
    try:
        wait(app, lambda: len(window.items) == 8)
        if mode == 'grid':
            window.toggle_grid()
        assert window.read_only
        window.enable_writes()
        assert str(root) in confirmations[0]
        window.navigate(2)
        window.mark_start()
        window.navigate(2)
        next_path = window.items[5].path
        window.finish_event()
        wait(app, lambda: len(window.items) == 5 and not window.busy)
        assert window.current().path == next_path
        assert len(list((root / '2026-06-14 Synthetic event').glob('*.jpg'))) == 3
        window.undo()
        wait(app, lambda: len(window.items) == 8 and not window.busy)
        window.navigate(100)
        window.mark_start()
        final_path = window.current().path
        window.finish_event()
        wait(app, lambda: len(window.items) == 7 and not window.busy)
        assert not os.path.exists(final_path)
        window.undo()
        wait(app, lambda: len(window.items) == 8 and not window.busy)
        assert os.path.exists(final_path)
        assert not errors
    finally:
        timer.stop()
        window.close()
        app.processEvents()
