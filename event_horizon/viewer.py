import concurrent.futures
from collections import Counter
import json
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from PySide6.QtCore import QObject, QThread, Signal, Slot, QTimer, Qt, QSize, QPoint
from PySide6.QtGui import QPixmap, QTransform, QShortcut, QKeySequence, QIcon, QColor, QBrush
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel,
    QFileDialog, QMessageBox, QInputDialog, QDialog, QLineEdit, QListWidget,
    QDialogButtonBox, QStackedWidget, QListWidgetItem, QTextEdit, QScrollArea)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtCore import QUrl
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from .catalog import Catalog
from .indexer import Indexer
from .metadata import VIDEO, EVENT, event_name
from .cache import ImageCache
from .selection import Selection
from .transfers import TransferEngine
from .chrome import ViewerChrome
from .video import VideoPlayer, VideoSurface
from .filmstrip import Filmstrip


class PreviewWorker(QObject):
    ready = Signal(object)
    failed = Signal(str)

    @Slot(object)
    def prepare(self, data):
        # Independent of metadata scans; this never hashes, copies or removes files.
        try:
            items, destination, warning, kind, clear_selection = data
            names = Counter(Path(i.path).name.casefold() for i in items)
            collisions = [str(destination / Path(i.path).name) for i in items
                          if (destination / Path(i.path).name).exists()
                          or names[Path(i.path).name.casefold()] > 1]
            if collisions:
                raise ValueError('Filename collisions: choose another folder or exclude duplicates. Nothing was transferred.\n\n' + '\n'.join(collisions))
            if destination.exists():
                warning += 'Destination folder already exists; these files will be added to it.\n\n'
            self.ready.emit((items, destination, warning, kind, clear_selection))
        except Exception as exc:
            self.failed.emit(str(exc))


class Worker(QObject):
    scanned = Signal(str, object)
    message = Signal(str)
    finished = Signal(str)
    events = Signal(object)
    restored = Signal(object)
    initialized = Signal(object)
    progress = Signal(str, object)
    event_scanned = Signal(str, object)
    operation_status = Signal(str)
    def __init__(self, database):
        super().__init__()
        self.database = database
        self.indexer = None
        self.catalog = None
        self.observer = None
        self.dirty = True
        self.last_scan = 0
        self.last_items = []
        self.event_indexer = None

    @Slot(object)
    def command(self, request):
        try:
            if self.catalog is None:
                self.catalog = Catalog(self.database)
            action, data = request
            if action == 'initialize':
                self.initialized.emit({'root': self.catalog.get('last_root'), 'timezone': self.catalog.get('timezone', 'America/Los_Angeles'), 'budget': self.catalog.get('budget', 1024 * 1024 * 1024), 'thumbnail_size': self.catalog.get('thumbnail_size', 200), 'toolbar_pinned': self.catalog.get('toolbar_pinned', False), 'include_subfolders': self.catalog.get('include_subfolders', True)})
            elif action == 'root':
                if self.observer:
                    self.observer.stop()
                    self.observer.join()
                root, timezone = data
                self.indexer = Indexer(root, self.catalog, timezone, self.catalog.get('include_subfolders', True))
                self.event_indexer = None
                self.last_items = []
                self.dirty = True
                self.last_scan = 0
                self.catalog.set('last_root', root)
                self.restored.emit(self.catalog.get('session:' + root, {}))
                self.observer = Observer()
                handler = FileSystemEventHandler()
                handler.on_any_event = lambda event: setattr(self, 'dirty', True)
                try:
                    self.observer.schedule(handler, root, recursive=True)
                    self.observer.start()
                except OSError:
                    self.observer = None
                report = TransferEngine(root, self.catalog).recovery_report()
                if report:
                    self.message.emit('Incomplete transactions — no files were removed automatically.\n\n' + '\n\n'.join(report))
            elif action == 'scan' and self.indexer:
                root = str(self.indexer.root)
                if self.dirty or self.indexer.unsettled or time.monotonic() - self.last_scan >= 15:
                    self.dirty = False
                    self.last_scan = time.monotonic()
                    self.last_items = self.indexer.scan(lambda items: self.progress.emit(root, items))
                self.scanned.emit(root, self.last_items)
                if self.event_indexer:
                    self.event_scanned.emit(str(self.event_indexer.root), self.event_indexer.scan())
            elif action == 'browse_event' and self.indexer:
                if data is None:
                    self.event_indexer = None
                else:
                    folder = Path(data)
                    if folder.parent.resolve() != self.indexer.root or not EVENT.match(folder.name) or folder.is_symlink() or folder.is_junction() or not folder.is_dir():
                        raise ValueError('Choose an event folder directly under the selected root.')
                    self.event_indexer = Indexer(folder, self.catalog, self.indexer.timezone, self.indexer.include_subfolders)
                    self.event_scanned.emit(str(self.event_indexer.root), self.event_indexer.scan())
            elif action == 'scope':
                self.catalog.set('include_subfolders', data)
                if self.indexer:
                    self.indexer.include_subfolders = data
                    self.dirty = True
                if self.event_indexer:
                    self.event_indexer.include_subfolders = data
            elif action == 'save':
                key, value = data
                self.catalog.set(key, value)
            elif action == 'events' and self.indexer:
                recent = self.catalog.get('recent:' + str(self.indexer.root), [])
                folders = [str(p) for p in self.indexer.root.iterdir() if p.is_dir() and EVENT.match(p.name) and not p.is_junction() and not p.is_symlink()]
                folders.sort(key=lambda p: (p not in recent, recent.index(p) if p in recent else 999, p))
                self.events.emit((data, folders))
            elif action == 'transfer':
                if self.event_indexer:
                    raise ValueError('Event browsing is always read-only. Return to the queue to organize.')
                pairs, kind = data
                TransferEngine(self.indexer.root, self.catalog, progress=self.operation_status.emit).transfer(pairs, kind)
                self.dirty = True
                if kind == 'assignment':
                    destination = str(Path(pairs[0][1]).parent)
                    key = 'recent:' + str(self.indexer.root)
                    self.catalog.set(key, [destination] + [p for p in self.catalog.get(key, []) if p != destination][:19])
                self.finished.emit(kind)
            elif action == 'undo':
                if self.event_indexer:
                    raise ValueError('Event browsing is always read-only. Return to the queue to undo.')
                TransferEngine(self.indexer.root, self.catalog, progress=self.operation_status.emit).undo()
                self.dirty = True
                self.finished.emit('undo')
            elif action == 'recovery' and self.indexer:
                report = TransferEngine(self.indexer.root, self.catalog).recovery_report()
                self.message.emit('\n\n'.join(report) or 'No incomplete transactions.')
        except Exception as exc:
            self.message.emit(str(exc))
            self.finished.emit('error')

    @Slot()
    def stop(self):
        if self.observer:
            self.observer.stop()
            self.observer.join()
        if self.catalog:
            self.catalog.close()


class Decoded(QObject):
    ready = Signal(object, object, str)


class Viewer(ViewerChrome, QMainWindow):
    request = Signal(object)
    preview_request = Signal(object)
    stopping = Signal()
    def __init__(self, state_dir, root=None):
        super().__init__()
        self.setWindowTitle('Event Horizon')
        self.resize(1280, 800)
        self.root = ''
        self.timezone = 'America/Los_Angeles'
        self.items = []
        self.position = 0
        self.selection = None
        self.read_only = True
        self.busy = False
        self.operation_text = ''
        self.include_subfolders = True
        self.scan_pending = False
        self.rotation = {}
        self.saved = {}
        self.direction = 1
        self.zoom = False
        self.zoom_factor = None  # None retains Z's native-resolution view.
        self.zoom_anchor = None
        self.photo_identity = None
        self.latencies = []
        self.jobs = {}
        self.closing = False
        self.cache = ImageCache(Path(state_dir) / 'thumbnails')
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=3)
        self.thumb_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        self.decoded = Decoded()
        self.decoded.ready.connect(self.image_ready)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.image = QLabel('Event Horizon\n\nCtrl+O: choose a media folder\nF1: keyboard shortcuts')
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(1, 1)
        self.canvas = QScrollArea()
        self.canvas.setWidget(self.image)
        self.canvas.setWidgetResizable(True)
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video = VideoSurface()
        self.stack.addWidget(self.canvas)
        self.stack.addWidget(self.video)
        layout.addWidget(self.stack, 1)
        self.overlay = QLabel('Read-only mode • Ctrl+O open folder • F1 help')
        self.filmstrip = Filmstrip()
        self.filmstrip.setFlow(QListWidget.Flow.LeftToRight)
        self.filmstrip.setViewMode(QListWidget.ViewMode.IconMode)
        self.filmstrip.setWrapping(False)
        self.filmstrip.setGridSize(QSize(160, 90))
        self.filmstrip.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.filmstrip.setIconSize(QSize(100, 65))
        self.filmstrip.setMaximumHeight(110)
        self.filmstrip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.filmstrip.hide()
        self.filmstrip.itemActivated.connect(lambda item: self.navigate(item.data(Qt.ItemDataRole.UserRole) - self.position))
        self.filmstrip.itemClicked.connect(lambda item: self.navigate(item.data(Qt.ItemDataRole.UserRole) - self.position))
        layout.addWidget(self.filmstrip)
        self.player = VideoPlayer(self)
        self.player.setVideoOutput(self.video)
        self.player.errorOccurred.connect(self.video_error)
        self.thread = QThread()
        self.worker = Worker(str(Path(state_dir) / 'catalog.sqlite'))
        self.worker.moveToThread(self.thread)
        self.request.connect(self.worker.command)
        self.stopping.connect(self.worker.stop, Qt.ConnectionType.BlockingQueuedConnection)
        self.worker.scanned.connect(self.accept_scan)
        self.worker.event_scanned.connect(self.accept_event_scan)
        self.worker.progress.connect(self.accept_progress)
        self.worker.message.connect(self.show_message)
        self.worker.finished.connect(self.operation_finished)
        self.worker.operation_status.connect(self.set_operation_status)
        self.worker.events.connect(self.pick_event)
        self.worker.restored.connect(self.restore_session)
        self.worker.initialized.connect(lambda settings: self.initialize(settings, root))
        self.thread.start()
        self.preview_thread = QThread()
        self.preview_worker = PreviewWorker()
        self.preview_worker.moveToThread(self.preview_thread)
        self.preview_request.connect(self.preview_worker.prepare)
        self.preview_worker.ready.connect(self.preview_ready)
        self.preview_worker.failed.connect(self.preview_failed)
        self.preview_thread.finished.connect(self.preview_worker.deleteLater)
        self.preview_thread.start()
        self.setup_chrome()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.scan)
        self.timer.start(1500)
        actions = {key: (lambda k=key: self.spatial_navigation(k)) for key in ('Left', 'Right', 'Up', 'Down', 'Home', 'End', 'PageUp', 'PageDown')}
        actions.update({
            'Space': self.play_pause, 'Tab': self.toggle_filmstrip, 'F11': self.fullscreen,
            'Ctrl+O': self.open_root, 'F1': self.help, 'Esc': self.escape,
            'S': self.mark_start, 'F': self.finish_event, 'X': self.exclude,
            'A': self.add_existing, 'M': self.misc, 'Delete': self.delete,
            'Ctrl+Z': self.undo, 'Ctrl+,': lambda: self.rotate(-90), 'Ctrl+.': lambda: self.rotate(90),
            'Ctrl+W': self.enable_writes, 'Ctrl+R': lambda: self.request.emit(('recovery', None)),
            'Z': self.toggle_zoom, 'Ctrl+T': self.set_timezone, 'Ctrl+B': self.set_budget,
            'G': self.toggle_grid, 'Return': self.focus_mode, 'Enter': self.focus_mode,
            'H': self.help, '?': self.help, 'P': self.toggle_pin,
            'F10': self.open_command_menu,
            'Ctrl+E': self.browse_events, 'Ctrl+U': self.return_to_queue})
        self.shortcuts = []
        for key, action in actions.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda fn=action: fn() if QApplication.activeModalWidget() is None and QApplication.activePopupWidget() is None else None)
            self.shortcuts.append(shortcut)
        self.request.emit(('initialize', None))

    def initialize(self, settings, requested_root):
        self.include_subfolders = settings.get('include_subfolders', True)
        self.subfolders_action.setChecked(self.include_subfolders)
        self.timezone = settings['timezone']
        self.cache.budget = settings['budget']
        self.grid.set_thumbnail_size(settings.get('thumbnail_size', 200))
        self.pinned = settings.get('toolbar_pinned', False)
        self.pin_button.setChecked(self.pinned)
        root = requested_root or settings['root']
        if root:
            self.set_root(root)

    def current(self):
        return self.items[self.position] if self.items else None

    def set_root(self, root):
        if self.busy:
            return
        self.save_session()
        self.event_folder = None
        self.queue_items = []
        self.player.stop()
        self.root = str(Path(root).absolute())
        self.read_only = True
        self.items = []
        self.selection = None
        self.saved = {}
        self.position = 0
        self.scan_pending = False
        self.grid.set_items([], self.timezone)
        self.request.emit(('root', (self.root, self.timezone)))
        self.image.setText('Indexing… New roots always open read-only.')
        self.stack.setCurrentWidget(self.canvas)
        self.scan()

    def open_root(self):
        if self.busy:
            return
        root = QFileDialog.getExistingDirectory(self, 'Choose media root', self.root)
        if root:
            self.set_root(root)

    def scan(self):
        if self.root and not self.scan_pending and not self.busy:
            self.scan_pending = True
            self.request.emit(('scan', None))

    def accept_scan(self, root, items):
        if self.closing or root != self.root:
            return
        self.scan_pending = False
        if not self.include_subfolders:
            items = [i for i in items if Path(i.path).parent == Path(self.root)]
        if self.event_folder:
            self.queue_items = items
            return
        self.apply_items(items)

    def accept_event_scan(self, folder, items):
        if not self.closing and folder == self.event_folder:
            if not self.include_subfolders:
                items = [i for i in items if Path(i.path).parent == Path(folder)]
            self.apply_items(items)

    def set_include_subfolders(self, enabled):
        if self.busy:
            self.subfolders_action.setChecked(self.include_subfolders)
            return
        self.include_subfolders = enabled
        self.subfolders_action.setChecked(enabled)
        self.request.emit(('scope', enabled))
        if not enabled:
            self.queue_items = [i for i in self.queue_items if Path(i.path).parent == Path(self.root)]
            folder = Path(self.event_folder or self.root)
            self.apply_items([i for i in self.items if Path(i.path).parent == folder])
        self.update_overlay()
        self.reveal_toolbar()
        self.scan()

    def apply_items(self, items):
        current = self.current()
        identity = getattr(self, 'next_identity', None) or (current.identity if current else self.saved.get('position'))
        self.next_identity = None
        old = [(i.identity, i.path, i.signature) for i in self.items]
        new = [(i.identity, i.path, i.signature) for i in items]
        if old == new:
            return
        self.items = items
        self.position = next((n for n, i in enumerate(items) if i.identity == identity), min(self.position, max(0, len(items) - 1)))
        self.grid.set_items(items, self.timezone)
        self.grid.set_current(self.position, ensure=self.mode == 'grid' and (current is None or not any(i.identity == current.identity for i in items)))
        if not current or not self.current() or (current.identity, current.signature, current.path) != (self.current().identity, self.current().signature, self.current().path):
            self.display()
        else:
            self.update_overlay()
        self.update_filmstrip()

    def accept_progress(self, root, items):
        self.accept_scan(root, items)
        if root == self.root:
            self.scan_pending = True

    def restore_session(self, value):
        self.saved = value
        self.rotation = value.get('rotation', {})
        pending = value.get('selection')
        if pending:
            self.selection = Selection(pending['snapshot'], pending['start'], set(pending['excluded']))

    def save_session(self):
        if self.root and not self.event_folder:
            item = self.current()
            selected = {'snapshot': self.selection.snapshot, 'start': self.selection.start, 'excluded': list(self.selection.excluded)} if self.selection else None
            self.request.emit(('save', ('session:' + self.root, {'position': item.identity if item else None, 'selection': selected, 'rotation': self.rotation})))

    def navigate(self, amount):
        if not self.items or self.busy:
            return
        self.direction = 1 if amount >= 0 else -1
        self.position = max(0, min(len(self.items) - 1, self.position + amount))
        self.display()
        self.save_session()

    def display(self):
        self.started = time.perf_counter()
        item = self.current()
        if self.mode == 'grid':
            self.player.stop()
            self.stack.setCurrentWidget(self.grid)
            self.grid.set_current(self.position)
            self.grid.refresh_visible()
            self.update_overlay()
            return
        if not item:
            self.player.stop()
            self.stack.setCurrentWidget(self.canvas)
            self.image.setText('No unorganized media. Waiting for stable files…\nCtrl+O: choose another folder')
            self.update_overlay()
            return
        is_video = Path(item.path).suffix.lower() in VIDEO
        # Switch the view immediately; native codec teardown never runs in this process.
        if not is_video:
            self.player.stop()
        self.update_overlay()
        self.stack.setCurrentWidget(self.canvas)
        self.image.setText('Loading…')
        if is_video:
            self.stack.setCurrentWidget(self.video)
            source = QUrl.fromLocalFile(item.path)
            if self.player.source() != source or self.player.process is None:
                self.player.setSource(source)
                self.player.play()
        self.schedule_images()
        self.update_filmstrip()

    def dimensions(self):
        return (65535, 65535) if self.zoom else (max(1, self.stack.width()), max(1, self.stack.height()))

    def schedule_images(self):
        width, height = self.dimensions()
        indexes = [self.position] if self.zoom else [self.position] + [self.position + self.direction * n for n in range(1, 7)] + [self.position - self.direction * n for n in range(1, 4)]
        wanted = {(self.items[n].identity, self.items[n].signature, width, height) for n in indexes if 0 <= n < len(self.items)}
        for key, job in list(self.jobs.items()):
            if key not in wanted and job.cancel():
                self.jobs.pop(key, None)
        for n in indexes:
            if not 0 <= n < len(self.items):
                continue
            item = self.items[n]
            # Video playback owns its frames. Prefetching full-size video posters
            # duplicates HEVC decoders and can exhaust memory on 4K/60 collections.
            if Path(item.path).suffix.lower() in VIDEO:
                continue
            key = (item.identity, item.signature, width, height)
            cached = self.cache.get(key)
            if cached is not None:
                if n == self.position:
                    self.image_ready(key, cached, '')
                continue
            if key in self.jobs:
                continue
            future = self.executor.submit(self.cache.decode, item, width, height)
            self.jobs[key] = future
            def done(job, k=key):
                if job.cancelled():
                    return
                try:
                    self.decoded.ready.emit(k, job.result(), '')
                except Exception as exc:
                    self.decoded.ready.emit(k, None, str(exc))
            future.add_done_callback(done)

    def image_ready(self, key, image, error):
        if self.closing:
            return
        self.jobs.pop(key, None)
        if key[2:] == (200, 130):
            self.thumb_jobs.pop(key, None)
            if error or image is None or image.isNull():
                self.thumb_failures.add(key)
            self.grid.viewport().update()
            if self.mode == 'grid':
                self.grid.refresh_timer.start(35)
            if image is not None and not image.isNull():
                for n in range(self.filmstrip.count()):
                    row = self.filmstrip.item(n)
                    index = row.data(Qt.ItemDataRole.UserRole)
                    if index < len(self.items) and (self.items[index].identity, self.items[index].signature) == key[:2]:
                        row.setIcon(QIcon(QPixmap.fromImage(image)))
            return
        item = self.current()
        if self.mode == 'grid':
            return
        if not item or key != (item.identity, item.signature, *self.dimensions()):
            return
        if Path(item.path).suffix.lower() in VIDEO:
            return
        if error or image is None or image.isNull():
            self.image.setText('Preview unavailable\n' + item.path + '\n' + error + '\nInstall ExifTool for embedded RAW previews; HEIC needs a decoder.')
            return
        pixmap = QPixmap.fromImage(image).transformed(QTransform().rotate(self.rotation.get(item.identity, 0)), Qt.TransformationMode.SmoothTransformation)
        if not self.zoom:
            self.image.setMinimumSize(1, 1)
            self.image.setMaximumSize(16777215, 16777215)
            self.canvas.setWidgetResizable(True)
            pixmap = pixmap.scaled(self.stack.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        else:
            if self.zoom_factor is not None:
                fit = pixmap.size().scaled(self.canvas.viewport().size(), Qt.AspectRatioMode.KeepAspectRatio)
                self.zoom_factor = self.bounded_zoom_factor(fit, self.zoom_factor)
                target = QSize(max(1, round(fit.width() * self.zoom_factor)),
                               max(1, round(fit.height() * self.zoom_factor)))
                pixmap = pixmap.scaled(target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.canvas.setWidgetResizable(False)
            self.image.setFixedSize(pixmap.size())
        self.image.setPixmap(pixmap)
        self.photo_identity = item.identity
        if self.zoom_anchor is not None:
            identity, x, y, cursor = self.zoom_anchor
            self.zoom_anchor = None
            if identity == item.identity and self.zoom:
                self.canvas.horizontalScrollBar().setValue(round(x * pixmap.width() - cursor.x()))
                self.canvas.verticalScrollBar().setValue(round(y * pixmap.height() - cursor.y()))
        self.latencies.append((time.perf_counter() - self.started) * 1000)

    def update_overlay(self):
        if self.busy and self.operation_text:
            self.overlay.setText(self.operation_text)
            self.update_selection_ui()
            return
        item = self.current()
        mode = 'EVENT BROWSE · READ ONLY' if self.event_folder else 'READ ONLY · Ctrl+W to authorize' if self.read_only else 'ORGANIZING ENABLED'
        mode += ' · ' + ('Including subfolders' if self.include_subfolders else 'This folder only')
        if not item:
            self.overlay.setText(f'{mode} • {self.root} • Ctrl+O open • F1 help')
            self.update_selection_ui()
            return
        date = datetime.fromtimestamp(item.stamp, ZoneInfo(self.timezone)).strftime('%Y-%m-%d %H:%M:%S %Z')
        self.overlay.setText(f'{mode} • {Path(item.path).name} • {date} • {self.position + 1}/{len(self.items)} • {item.metadata.get("confidence", "")} confidence')
        self.update_selection_ui()

    def update_filmstrip(self):
        if self.filmstrip.isHidden():
            return
        self.filmstrip.clear()
        selected = self.selected_ids()
        nearby = list(range(max(0, self.position - 6), min(len(self.items), self.position + 7)))
        self.request_thumbnails(nearby)
        for n in nearby:
            item = self.items[n]
            row = QListWidgetItem(('> ' if n == self.position else '') + Path(item.path).name)
            row.setData(Qt.ItemDataRole.UserRole, n)
            row.setToolTip(item.path + ('\nIncluded in pending event' if item.identity in selected else ''))
            if item.identity in selected:
                row.setBackground(QBrush(QColor('#173e3a')))
                row.setForeground(QBrush(QColor('#b8ffdf')))
            if self.selection and item.identity in self.selection.excluded and not self.event_folder:
                row.setText('Excluded · ' + Path(item.path).name)
            cached = self.cache.get((item.identity, item.signature, *self.dimensions()))
            thumb_key = (item.identity, item.signature, 200, 130)
            if cached is None:
                cached = self.cache.get(thumb_key)
            if cached is not None:
                row.setIcon(QIcon(QPixmap.fromImage(cached)))
            self.filmstrip.addItem(row)
            if n == self.position:
                self.filmstrip.setCurrentItem(row)
        if self.filmstrip.currentItem():
            self.filmstrip.scrollToItem(self.filmstrip.currentItem(), QListWidget.ScrollHint.PositionAtCenter)

    def toggle_filmstrip(self):
        self.filmstrip_enabled = not self.filmstrip_enabled
        if self.mode == 'grid':
            self.focus_mode()
        self.filmstrip.setVisible(self.filmstrip_enabled)
        self.update_filmstrip()
        QTimer.singleShot(0, self.display)
        QTimer.singleShot(0, self.place_chrome)

    def fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()
        QTimer.singleShot(0, self.display)

    def play_pause(self):
        if not self.current() or Path(self.current().path).suffix.lower() not in VIDEO or self.mode == 'grid':
            return
        self.player.pause() if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState else self.player.play()

    def video_error(self, message):
        if self.current() and Path(self.current().path).suffix.lower() in VIDEO and self.mode == 'focus':
            self.overlay.setText('Video playback error: ' + message)
            self.reveal_toolbar()

    def escape(self):
        if self.mode == 'grid':
            self.focus_mode()
        elif not self.filmstrip.isHidden():
            self.toggle_filmstrip()
        elif self.zoom:
            self.toggle_zoom()
        elif self.isFullScreen():
            self.fullscreen()

    def toggle_zoom(self):
        self.focus_mode()
        self.zoom = not self.zoom
        self.zoom_factor = None
        self.zoom_anchor = None
        self.display()

    def zoom_photo_wheel(self, event):
        item = self.current()
        pixmap = self.image.pixmap()
        if (self.busy or self.mode != 'focus' or not item
                or Path(item.path).suffix.lower() in VIDEO
                or self.photo_identity != item.identity or pixmap is None or pixmap.isNull()):
            return False
        delta = event.pixelDelta().y() / 100 if not event.pixelDelta().isNull() else event.angleDelta().y() / 120
        if not delta:
            return False
        cursor = self.canvas.viewport().mapFromGlobal(event.globalPosition().toPoint())
        origin = self.image.mapTo(self.canvas.viewport(), QPoint(0, 0))
        origin += QPoint((self.image.width() - pixmap.width()) // 2,
                         (self.image.height() - pixmap.height()) // 2)
        x = max(0., min(1., (cursor.x() - origin.x()) / pixmap.width()))
        y = max(0., min(1., (cursor.y() - origin.y()) / pixmap.height()))
        fit = pixmap.size().scaled(self.canvas.viewport().size(), Qt.AspectRatioMode.KeepAspectRatio)
        factor = (self.zoom_factor if self.zoom_factor is not None else pixmap.width() / max(1, fit.width())) if self.zoom else 1.
        self.zoom_factor = self.bounded_zoom_factor(fit, factor * 1.2 ** max(-10., min(10., delta)))
        self.zoom = self.zoom_factor > 1.001
        self.zoom_anchor = (item.identity, x, y, cursor) if self.zoom else None
        self.started = time.perf_counter()
        # Request full resolution once; subsequent wheel steps reuse its cache key.
        # Keep the current picture visible while that first decode is pending.
        self.schedule_images()
        self.reveal_toolbar()
        event.accept()
        return True

    @staticmethod
    def bounded_zoom_factor(fit, requested):
        # QLabel stores the scaled pixmap. Bound that allocation on large monitors.
        limit = min(8., 8192 / max(1, fit.width(), fit.height()),
                    (32_000_000 / max(1, fit.width() * fit.height())) ** .5)
        return max(1., min(limit, requested))

    def rotate(self, angle):
        if self.current():
            key = self.current().identity
            self.rotation[key] = (self.rotation.get(key, 0) + angle) % 360
            self.display()
            self.save_session()

    def mark_start(self):
        if self.busy:
            return
        if self.event_folder:
            self.read_only_feedback()
            return
        if self.current():
            self.selection = Selection([i.identity for i in self.items], self.current().identity)
            self.update_overlay()
            self.update_filmstrip()
            self.reveal_toolbar()
            self.save_session()

    def exclude(self):
        if self.busy:
            return
        if self.event_folder:
            self.read_only_feedback()
            return
        if self.selection and self.current():
            key = self.current().identity
            self.selection.excluded.symmetric_difference_update({key})
            self.update_overlay()
            self.update_filmstrip()
            self.save_session()

    def enable_writes(self):
        if self.event_folder:
            self.read_only_feedback()
            return
        if self.busy or not self.root:
            return
        if not self.read_only:
            self.read_only = True
        elif QMessageBox.question(self, 'Enable organizing for this root?',
                f'{self.root}\n\nEnable verified copy-and-remove assignments and recoverable deletion for this session?') == QMessageBox.StandardButton.Yes:
            self.read_only = False
        self.update_overlay()

    def writable(self):
        if self.read_only or self.event_folder:
            self.read_only_feedback()
            return False
        return not self.busy

    def finish_event(self):
        if not self.current() or not self.selection or not self.writable():
            return
        try:
            ids = self.selection.members(self.current().identity)
        except ValueError:
            self.show_message('Current item was not in the original selection snapshot. Mark a new start to include new files.')
            return
        selected = set(ids)
        chosen = [i for i in self.items if i.identity in selected]
        if not chosen:
            return
        description, ok = QInputDialog.getText(self, 'Finish event (inclusive)', 'Event description:')
        if not ok:
            return
        try:
            folder = event_name(chosen[0].stamp, chosen[-1].stamp, description, self.timezone)
        except ValueError as exc:
            self.show_message(str(exc))
            return
        changed = self.selection.changed(self.items)
        detail = ('TIMELINE CHANGED. Original snapshot membership is retained; missing files are omitted. New files are excluded.\nReview this revised list carefully.\n\n' if changed else '')
        self.confirm_transfer(chosen, Path(self.root) / folder, detail, clear_selection=True)

    def confirm_transfer(self, items, destination, warning='', kind='assignment', clear_selection=False):
        if not items or not self.writable():
            return
        self.busy = True
        self.preview_snapshot = [(i.identity, i.signature, i.path) for i in self.items]
        self.set_operation_status('Preparing review… Checking destination filenames; no files are being transferred.')
        self.preview_request.emit((items, Path(destination), warning, kind, clear_selection))

    def set_operation_status(self, text):
        self.operation_text = text
        self.overlay.setText(text)
        self.reveal_toolbar()

    def preview_failed(self, message):
        self.busy = False
        self.operation_text = ''
        self.update_overlay()
        self.show_message(message)

    def preview_ready(self, data):
        self.busy = False
        self.operation_text = ''
        self.update_overlay()
        if self.preview_snapshot != [(i.identity, i.signature, i.path) for i in self.items]:
            self.show_message('Files changed while preparing the review. Review the selection again.')
            return
        self.show_transfer_preview(data)

    def show_transfer_preview(self, preview_data):
        items, destination, warning, kind, clear_selection = preview_data
        if not self.writable():
            return
        snapshot = [(i.identity, i.signature, i.path) for i in self.items]
        pairs = [(i.path, str(destination / Path(i.path).name)) for i in items]
        text = f'{warning}Destination: {destination}\nFiles: {len(items)} • Bytes: {sum(i.size for i in items):,}\nFirst: {datetime.fromtimestamp(min(i.stamp for i in items), ZoneInfo(self.timezone))}\nLast: {datetime.fromtimestamp(max(i.stamp for i in items), ZoneInfo(self.timezone))}\n\nAll copies must verify before any source is removed. Existing filenames cause a safe refusal.\n\n' + '\n'.join(i.path for i in items)
        dialog = QDialog(self)
        dialog.setWindowTitle('Review verified transfer')
        dialog.resize(780, 530)
        layout = QVBoxLayout(dialog)
        preview = QTextEdit()
        preview.setReadOnly(True)
        preview.setPlainText(text)
        layout.addWidget(preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        # Reconciliation may have changed while the dialog was open. Reject stale previews.
        available = {i.identity: (i.path, i.signature) for i in self.items}
        if snapshot != [(i.identity, i.signature, i.path) for i in self.items] or any(available.get(i.identity) != (i.path, i.signature) for i in items):
            self.show_message('Files changed during confirmation. Review the selection again.')
            return
        self.clear_after = clear_selection
        selected_ids = {i.identity for i in items}
        self.next_identity = next((i.identity for i in self.items[self.position + 1:] if i.identity not in selected_ids), None)
        self.busy = True
        self.set_operation_status('Transfer queued… Waiting for background indexing and video file release. Originals are preserved until every destination verifies.')
        self.release_video_then(lambda: self.request.emit(('transfer', (pairs, kind))))

    def add_existing(self):
        if self.current() and self.writable():
            self.picker_item = self.current()
            self.request.emit(('events', None))

    def pick_event(self, result):
        purpose, folders = result
        dialog = QDialog(self)
        dialog.setWindowTitle('Browse event · always read-only' if purpose == 'browse' else 'Add current file to existing event')
        dialog.resize(650, 450)
        layout = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setPlaceholderText('Search events — recent events first')
        listing = QListWidget()
        listing.addItems(folders)
        if folders:
            listing.setCurrentRow(0)
        layout.addWidget(search)
        layout.addWidget(listing)
        def filter_rows(text):
            for n in range(listing.count()):
                listing.item(n).setHidden(text.casefold() not in listing.item(n).text().casefold())
        search.textChanged.connect(filter_rows)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        listing.itemActivated.connect(dialog.accept)
        layout.addWidget(buttons)
        search.setFocus()
        if dialog.exec() == QDialog.DialogCode.Accepted and listing.currentItem():
            if purpose == 'browse':
                self.open_event(listing.currentItem().text())
            else:
                self.confirm_transfer([self.picker_item], Path(listing.currentItem().text()))

    def browse_events(self):
        if self.root and not self.busy:
            self.request.emit(('events', 'browse'))

    def open_event(self, folder):
        if self.busy:
            return
        if not self.event_folder:
            self.save_session()
            self.queue_read_only = self.read_only
            self.queue_items = self.items
            self.queue_position = self.current().identity if self.current() else None
            self.queue_index = self.position
        self.event_folder = str(Path(folder).absolute())
        self.read_only = True
        self.items = []
        self.position = 0
        self.next_identity = None
        self.grid.set_items([], self.timezone)
        self.request.emit(('browse_event', self.event_folder))
        self.display()
        self.reveal_toolbar()

    def return_to_queue(self):
        if not self.event_folder or self.busy:
            return
        self.event_folder = None
        self.read_only = self.queue_read_only
        self.request.emit(('browse_event', None))
        self.items = self.queue_items
        self.position = next((n for n, i in enumerate(self.items) if i.identity == self.queue_position), min(self.queue_index, max(0, len(self.items) - 1)))
        self.grid.set_items(self.items, self.timezone)
        self.grid.set_current(self.position)
        self.display()
        self.reveal_toolbar()
        self.save_session()

    def read_only_feedback(self):
        self.reveal_toolbar()
        self.selection_label.setText('READ ONLY · Event browsing never permits changes. Ctrl+U returns to the queue.' if self.event_folder else 'READ ONLY · No files changed. Press Ctrl+W to explicitly authorize this root.')
        self.badge.setText('READ ONLY · No files changed')
        self.badge.show()
        self.place_chrome()

    def misc(self):
        if self.current():
            year = datetime.fromtimestamp(self.current().stamp, ZoneInfo(self.timezone)).year
            self.confirm_transfer([self.current()], Path(self.root) / f'{year} Misc')

    def delete(self):
        if self.current():
            import uuid
            self.confirm_transfer([self.current()], Path(self.root) / '.event-horizon-trash' / uuid.uuid4().hex,
                'Recoverable deletion: retained in application quarantine until you manually remove it. Ctrl+Z restores it.\n', 'delete')

    def undo(self):
        if self.writable():
            self.busy = True
            self.set_operation_status('Undo queued… Waiting for background indexing and video file release.')
            self.release_video_then(lambda: self.request.emit(('undo', None)))

    def release_video_then(self, callback):
        self.player.stop()
        self.player.setSource(QUrl())
        def failure():
            self.busy = False
            self.overlay.setText('Video is still releasing its file. Nothing was transferred; retry shortly.')
            self.reveal_toolbar()
        self.player.when_stopped(callback, failure)

    def operation_finished(self, kind):
        self.busy = False
        self.operation_text = ''
        if kind == 'error':
            self.next_identity = None
        if kind != 'error' and getattr(self, 'clear_after', False):
            self.selection = None
        self.clear_after = False
        self.update_overlay()
        self.save_session()
        self.scan()

    def set_timezone(self):
        value, ok = QInputDialog.getText(self, 'Camera timezone', 'IANA timezone (applies to new metadata):', text=self.timezone)
        if ok:
            try:
                ZoneInfo(value)
                self.timezone = value
                self.request.emit(('save', ('timezone', value)))
                if self.root:
                    self.set_root(self.root)
            except Exception as exc:
                self.show_message(str(exc))

    def set_budget(self):
        value, ok = QInputDialog.getInt(self, 'Decoded image cache', 'RAM budget (MiB):', self.cache.budget // 1048576, 64, 8192)
        if ok:
            self.cache.budget = value * 1048576
            self.request.emit(('save', ('budget', self.cache.budget)))

    def show_message(self, text):
        if len(text) < 1800:
            QMessageBox.information(self, 'Event Horizon', text)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Event Horizon — detailed report')
        dialog.resize(900, 600)
        layout = QVBoxLayout(dialog)
        report = QTextEdit()
        report.setReadOnly(True)
        report.setPlainText(text)
        layout.addWidget(report)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def help(self):
        super().help()

    def closeEvent(self, event):
        if self.busy:
            self.show_message('Wait for the current verified operation before closing.')
            event.ignore()
            return
        self.timer.stop()
        self.closing = True
        QApplication.instance().removeEventFilter(self)
        self.save_session()
        self.player.close()
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.thumb_executor.shutdown(wait=True, cancel_futures=True)
        self.stopping.emit()
        self.thread.quit()
        self.thread.wait()
        self.preview_thread.quit()
        self.preview_thread.wait()
        event.accept()
