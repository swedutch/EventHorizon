import time
from dataclasses import replace
from pathlib import Path
import pytest
from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QLineEdit, QLabel
from PySide6.QtWidgets import QMessageBox
from event_horizon.viewer import Viewer
from event_horizon.contact_sheet import ContactSheet
from event_horizon.indexer import Item
from event_horizon.cache import ImageCache
from test_viewer import wait


@pytest.fixture
def ui(tmp_path):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / 'synthetic'
    root.mkdir()
    for n in range(45):
        Image.new('RGB', (320, 240), (n * 5, 80, 100)).save(root / f'202606{14 + n // 15}_1200{n % 15:02}.jpg')
    window = Viewer(tmp_path / 'state', str(root))
    window.resize(1100, 800)
    window.show()
    window.activateWindow()
    wait(app, lambda: len(window.items) == 45)
    yield app, window, root
    window.close()
    app.processEvents()


def test_modes_spatial_navigation_and_selection(ui):
    app, window, root = ui
    window.navigate(2)
    window.mark_start()
    window.navigate(2)
    identity = window.current().identity
    QTest.keyClick(window, Qt.Key.Key_G)
    assert window.mode == 'grid'
    assert window.current().identity == identity
    assert '3 files inclusive' in window.selection_label.text()
    row, col = window.grid.locations[window.position]
    next_indexes = next(r[3] for r in window.grid.rows[row + 1:] if r[3])
    expected = next_indexes[min(col, len(next_indexes) - 1)]
    QTest.keyClick(window.grid, Qt.Key.Key_Down)
    assert window.position == expected
    identity = window.current().identity
    QTest.keyClick(window.grid, Qt.Key.Key_Return)
    assert window.mode == 'focus'
    assert window.current().identity == identity
    QTest.keyClick(window, Qt.Key.Key_Tab)
    assert window.filmstrip.isVisible()
    assert window.filmstrip.currentItem().data(Qt.ItemDataRole.UserRole) == window.position
    assert window.selected_ids()
    QTest.keyClick(window, Qt.Key.Key_G)
    assert window.filmstrip.isHidden()
    QTest.keyClick(window.grid, Qt.Key.Key_G)
    assert window.filmstrip.isVisible()
    assert window.current().identity == identity


def test_grid_uses_only_bounded_thumbnail_requests(ui, monkeypatch):
    app, window, root = ui
    wait(app, lambda: not window.jobs)
    calls = []
    original = window.cache.decode
    def decode(item, width, height):
        calls.append((width, height))
        return original(item, width, height)
    monkeypatch.setattr(window.cache, 'decode', decode)
    window.toggle_grid()
    wait(app, lambda: bool(calls) and not window.thumb_jobs)
    assert set(calls) == {(200, 130)}
    window.grid.verticalScrollBar().setValue(window.grid.verticalScrollBar().maximum())
    wait(app, lambda: not window.thumb_jobs and len(calls) > 15)
    assert len(window.thumb_jobs) <= 64
    assert len(calls) <= len(window.items)
    before = len(calls)
    window.grid.verticalScrollBar().setValue(0)
    for _ in range(12):
        app.processEvents()
        time.sleep(.02)
    assert len(calls) == before


def test_live_updates_preserve_grid_identity_scroll_and_range(ui):
    app, window, root = ui
    window.navigate(5)
    window.mark_start()
    window.navigate(3)
    identity = window.current().identity
    pending = window.selection
    window.toggle_grid()
    window.grid.verticalScrollBar().setValue(window.grid.verticalScrollBar().maximum() // 2)
    visible = window.grid.visible_indexes()[0]
    anchor = window.items[visible].identity
    Image.new('RGB', (40, 40)).save(root / '20260613_100000.jpg')
    wait(app, lambda: len(window.items) == 46)
    assert window.current().identity == identity
    assert window.selection is pending
    assert window.items[window.grid.visible_indexes()[0]].identity == anchor
    assert 'Timeline changed' in window.selection_label.text()
    assert window.grid.current == window.position
    unrelated = root / '20260616_120014.jpg'
    data = unrelated.read_bytes()
    unrelated.unlink()
    wait(app, lambda: len(window.items) == 45)
    assert window.current().identity == identity
    unrelated.write_bytes(data)
    wait(app, lambda: len(window.items) == 46)
    assert window.current().identity == identity


def test_event_browse_isolated_read_only_and_restores_queue(ui):
    app, window, root = ui
    event = root / '2026-06-14 Existing event'
    event.mkdir()
    p = event / 'organized.jpg'
    Image.new('RGB', (40, 40)).save(p)
    window.navigate(9)
    window.mark_start()
    pending = window.selection
    identity = window.current().identity
    window.toggle_grid()
    window.open_event(str(event))
    wait(app, lambda: len(window.items) == 1)
    assert window.read_only
    assert window.mode == 'grid'
    assert 'EVENT BROWSE' in window.overlay.text()
    assert not window.writable()
    window.enable_writes()
    assert window.read_only
    window.mark_start()
    assert window.selection is pending
    window.delete()
    assert p.exists()
    new = root / '20260617_120000.jpg'
    Image.new('RGB', (40, 40)).save(new)
    wait(app, lambda: len(window.queue_items) == 46)
    assert len(window.items) == 1
    Image.new('RGB', (40, 40)).save(event / 'second.jpg')
    wait(app, lambda: len(window.items) == 2)
    window.return_to_queue()
    assert len(window.items) == 46
    assert window.current().identity == identity
    assert window.selection is pending
    assert all(Path(i.path).parent != event for i in window.items)


def test_dialog_typing_help_and_toolbar(ui):
    app, window, root = ui
    window.toggle_grid()
    before = window.current().identity
    dialog = QDialog(window)
    dialog.setModal(True)
    layout = QVBoxLayout(dialog)
    entry = QLineEdit()
    layout.addWidget(entry)
    dialog.show()
    entry.setFocus()
    app.processEvents()
    QTest.keyClicks(entry, 'gshafmp')
    assert entry.text() == 'gshafmp'
    assert window.mode == 'grid'
    assert window.selection is None
    assert window.current().identity == before
    dialog.close()
    app.processEvents()
    observed = []
    def close_help():
        modal = QApplication.activeModalWidget()
        if modal:
            observed.append(modal.windowTitle())
            modal.reject()
    QTimer.singleShot(100, close_help)
    window.help()
    assert observed == ['Event Horizon · keyboard guide']
    window.focus_mode()
    window.canvas.setFocus()
    window.pinned = True
    window.hide_toolbar()
    assert window.toolbar.isVisible()
    window.pinned = False
    # Bypass platform cursor location when checking the auto-hide policy.
    window.toolbar.underMouse = lambda: False
    window.hide_toolbar()
    assert window.toolbar.isHidden()
    QTest.mouseMove(window.image, window.image.rect().center())
    assert window.toolbar.isVisible()
    assert len(window.command_menu.actions()) >= 5
    app.processEvents()
    QTest.keyClick(window, Qt.Key.Key_F10)
    assert window.command_menu.isVisible()
    QTest.keyClick(window.command_menu, Qt.Key.Key_Down)
    assert window.command_menu.activeAction().text() == 'View'
    QTest.keyClick(window.command_menu, Qt.Key.Key_Escape)
    assert not window.command_menu.isVisible()


def test_virtualization_and_responsive_layout_10000_items(tmp_path):
    app = QApplication.instance() or QApplication([])
    cache = ImageCache(tmp_path / 'cache')
    items = [Item(str(n), f'{n}.jpg', 1800000000 + (n // 50) * 86400, 'sig', 1, {'confidence': 'low'}) for n in range(10000)]
    sheet = ContactSheet(cache)
    sheet.resize(1100, 700)
    sheet.set_items(items, 'UTC')
    sheet.show()
    app.processEvents()
    try:
        assert len(sheet.items) == 10000
        assert len(sheet.visible_indexes()) < 40
        assert len(sheet.findChildren(QLabel)) == 0
        columns = sheet.columns
        sheet.resize(640, 700)
        app.processEvents()
        assert sheet.columns < columns
        sheet.set_thumbnail_size(300)
        assert sheet.columns == 1
        sheet.set_current(9999)
        assert 9999 in sheet.visible_indexes()
        assert sum(bool(row[2]) for row in sheet.rows) == 200
    finally:
        sheet.close()


def test_persisted_thumbnails_do_not_reopen_original(tmp_path, monkeypatch):
    p = tmp_path / 'original.jpg'
    Image.new('RGB', (1000, 800), 'red').save(p)
    item = Item('one', str(p), 0, 'sig', p.stat().st_size, {})
    cache = ImageCache(tmp_path / 'thumbs')
    cache.decode(item, 200, 130)
    cache = ImageCache(tmp_path / 'thumbs')
    monkeypatch.setattr(Image, 'open', lambda *a, **kw: pytest.fail('Opened original instead of persistent thumbnail'))
    assert not cache.decode(item, 200, 130).isNull()


def test_grid_deletion_undo_preserve_other_cache_and_selection(ui, monkeypatch):
    app, window, root = ui
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    window.enable_writes()
    window.navigate(5)
    window.mark_start()
    window.navigate(2)
    pending = window.selection
    deleted = window.current().path
    next_identity = window.items[8].identity
    window.toggle_grid()
    wait(app, lambda: bool(window.cache.data) and not window.thumb_jobs)
    cached = set(window.cache.data)
    timer = QTimer()
    def confirm():
        modal = QApplication.activeModalWidget()
        if modal and modal.windowTitle() == 'Review verified transfer':
            modal.accept()
    timer.timeout.connect(confirm)
    timer.start(20)
    try:
        window.delete()
        wait(app, lambda: len(window.items) == 44 and not window.busy)
        assert window.mode == 'grid'
        assert window.current().identity == next_identity
        assert window.selection is pending
        assert not Path(deleted).exists()
        assert cached <= set(window.cache.data)
        window.undo()
        wait(app, lambda: len(window.items) == 45 and not window.busy)
        assert Path(deleted).exists()
        assert window.current().identity == next_identity
        assert window.grid.current == window.position
        assert window.selection is pending
    finally:
        timer.stop()
