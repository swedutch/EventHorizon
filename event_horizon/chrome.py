"""Presentation helpers layered around the existing viewer and commands."""
from pathlib import Path
from PySide6.QtCore import Qt, QEvent, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QApplication, QWidget, QFrame, QLabel, QVBoxLayout,
    QHBoxLayout, QToolButton, QMenu, QDialog, QDialogButtonBox, QSlider)
from .contact_sheet import ContactSheet

STYLE = '''
QMainWindow, QWidget { background: #0b1018; color: #edf3fb; font-family: "Segoe UI"; font-size: 10pt; }
QScrollArea, QAbstractScrollArea { border: none; }
QFrame#toolbar, QFrame#helpPanel { background: #172131; border: 1px solid #35465d; border-radius: 12px; }
QFrame#toolbar QLabel, QFrame#toolbar QWidget { background: transparent; }
QLabel#selectionBadge { background: #173e3a; color: #b8ffdf; border: 1px solid #4ad4b1; border-radius: 6px; padding: 8px; }
QToolButton, QPushButton { background: #223149; border: 1px solid #405371; border-radius: 6px; padding: 7px 12px; }
QToolButton:hover, QPushButton:hover { background: #334c6d; border-color: #90baff; }
QToolButton:checked { background: #25496b; border-color: #90baff; }
QToolButton:focus, QPushButton:focus, QLineEdit:focus { border: 2px solid #9ac4ff; }
QLineEdit, QListWidget, QTextEdit { background: #121c2a; border: 1px solid #35465d; border-radius: 6px; padding: 5px; }
QListWidget::item { padding: 3px; border: 2px solid transparent; border-radius: 5px; }
QListWidget::item:selected { border: 2px solid #9ac4ff; color: #ffffff; }
QListWidget::item:hover { border: 2px solid #6485aa; }
QMenu { background: #172131; border: 1px solid #405371; padding: 6px; }
QMenu::item { padding: 7px 24px; }
QMenu::item:selected { background: #304e72; }
QScrollBar:vertical { background: #111a27; width: 12px; }
QScrollBar:horizontal { background: #111a27; height: 12px; }
QScrollBar::handle { background: #526984; border-radius: 5px; min-height: 26px; min-width: 26px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; }
'''


class ViewerChrome:
    def setup_chrome(self):
        self.mode = 'focus'
        self.event_folder = None
        self.queue_items = []
        self.queue_position = None
        self.queue_index = 0
        self.queue_read_only = True
        self.filmstrip_enabled = False
        self.pinned = False
        self.thumb_failures = set()
        self.thumb_jobs = {}
        self.setStyleSheet(STYLE)
        self.grid = ContactSheet(self.cache)
        self.grid.failure_keys = self.thumb_failures
        self.stack.addWidget(self.grid)
        self.grid.currentChanged.connect(lambda n: self.navigate(n - self.position))
        self.grid.activated.connect(self.focus_mode)
        self.grid.thumbnailsNeeded.connect(self.request_thumbnails)
        self.toolbar = QFrame(self.centralWidget())
        self.toolbar.setObjectName('toolbar')
        box = QVBoxLayout(self.toolbar)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(6)
        self.overlay.setParent(self.toolbar)
        self.overlay.setStyleSheet('color:#edf3fb; padding:0;')
        self.overlay.setTextFormat(Qt.TextFormat.PlainText)
        self.overlay.setWordWrap(True)
        box.addWidget(self.overlay)
        self.selection_label = QLabel()
        self.selection_label.setTextFormat(Qt.TextFormat.PlainText)
        self.selection_label.setWordWrap(True)
        self.selection_label.setStyleSheet('color:#a7f3d5;')
        box.addWidget(self.selection_label)
        commands = QHBoxLayout()
        box.addLayout(commands)
        self.command_buttons = []
        for label, tip, fn in [('‹', 'Previous · Left', lambda: self.navigate(-1)),
                               ('›', 'Next · Right', lambda: self.navigate(1)),
                               ('Grid · G', 'Contact sheet', self.toggle_grid),
                               ('Strip · Tab', 'Nearby thumbnails', self.toggle_filmstrip),
                               ('Start · S', 'Start event at current item · S', self.mark_start),
                               ('Finish · F', 'Finish inclusive event · F', self.finish_event),
                               ('Help · H', 'Keyboard shortcuts · ? / H', self.help)]:
            button = QToolButton()
            button.setText(label)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.clicked.connect(fn)
            commands.addWidget(button)
            self.command_buttons.append(button)
        commands.addStretch()
        self.pin_button = QToolButton()
        self.pin_button.setText('Pin · P')
        self.pin_button.setCheckable(True)
        self.pin_button.clicked.connect(self.toggle_pin)
        commands.addWidget(self.pin_button)
        self.badge = QLabel(self.centralWidget())
        self.badge.setObjectName('selectionBadge')
        self.badge.setTextFormat(Qt.TextFormat.PlainText)
        self.badge.hide()
        self.menu_button = QToolButton(self.centralWidget())
        self.menu_button.setText('Menu  ≡')
        self.menu_button.setAccessibleName('Event Horizon commands')
        self.menu_button.setToolTip('All commands · F10')
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.command_menu = QMenu(self)
        groups = [
            ('Browse', [('Open root…', 'Ctrl+O', self.open_root), ('Browse event read-only…', 'Ctrl+E', self.browse_events),
                        ('Return to unorganized queue', 'Ctrl+U', self.return_to_queue)]),
            ('View', [('Focus / contact sheet', 'G', self.toggle_grid), ('Filmstrip', 'Tab', self.toggle_filmstrip),
                      ('Pin toolbar', 'P', self.toggle_pin), ('Thumbnail size…', '', self.thumbnail_size_dialog),
                      ('Full screen', 'F11', self.fullscreen), ('Full resolution', 'Z', self.toggle_zoom),
                      ('Play / pause', 'Space', self.play_pause), ('Previous', 'Left', lambda: self.navigate(-1)),
                      ('Next', 'Right', lambda: self.navigate(1)), ('First', 'Home', lambda: self.navigate(-len(self.items))),
                      ('Last', 'End', lambda: self.navigate(len(self.items)))]),
            ('Organize', [('Mark inclusive start', 'S', self.mark_start), ('Finish inclusive event', 'F', self.finish_event),
                          ('Clear pending selection', '', self.clear_selection),
                          ('Exclude / include current', 'X', self.exclude), ('Add to existing event…', 'A', self.add_existing),
                          ('Assign to Misc', 'M', self.misc), ('Recoverable delete', 'Delete', self.delete),
                          ('Undo', 'Ctrl+Z', self.undo), ('Enable / disable organizing…', 'Ctrl+W', self.enable_writes),
                          ('Recovery report', 'Ctrl+R', lambda: self.request.emit(('recovery', None)))]),
            ('Settings', [('Rotate left', 'Ctrl+,', lambda: self.rotate(-90)), ('Rotate right', 'Ctrl+.', lambda: self.rotate(90)),
                          ('Camera timezone…', 'Ctrl+T', self.set_timezone), ('Cache budget…', 'Ctrl+B', self.set_budget)]),
        ]
        for title, entries in groups:
            menu = self.command_menu.addMenu(title)
            if title == 'Browse':
                self.subfolders_action = menu.addAction('Include subfolders')
                self.subfolders_action.setCheckable(True)
                self.subfolders_action.setChecked(self.include_subfolders)
                self.subfolders_action.triggered.connect(self.set_include_subfolders)
                menu.addSeparator()
            for label, shortcut, callback in entries:
                action = menu.addAction(label + ('\t' + shortcut if shortcut else ''))
                action.triggered.connect(callback)
        self.command_menu.addAction('Keyboard shortcuts\tH / ?', self.help)
        self.menu_button.setMenu(self.command_menu)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide_toolbar)
        QApplication.instance().installEventFilter(self)
        for widget in (self.centralWidget(), self.stack, self.image, self.canvas.viewport(), self.video, self.grid.viewport(), self.filmstrip.viewport()):
            widget.setMouseTracking(True)
        self.reveal_toolbar()

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.Wheel
                and watched in (self.image, self.canvas.viewport())
                and self.zoom_photo_wheel(event)):
            return True
        if isinstance(watched, QWidget) and (watched is self or self.isAncestorOf(watched)):
            if event.type() in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
                self.reveal_toolbar()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'toolbar'):
            self.place_chrome()

    def place_chrome(self):
        if not hasattr(self, 'toolbar'):
            return
        width = max(100, min(1120, self.centralWidget().width() - 32))
        for index, button in enumerate(self.command_buttons):
            button.setVisible(not (width < 800 and index < 2) and not (width < 650 and index == 3))
        self.toolbar.setFixedWidth(width)
        self.toolbar.layout().invalidate()
        height = max(118, self.toolbar.layout().totalHeightForWidth(width))
        self.toolbar.setGeometry((self.centralWidget().width() - width) // 2,
                                 max(0, self.stack.geometry().bottom() - height - 14), width, height)
        self.grid.bottom_inset = height + 30
        self.toolbar.raise_()
        self.menu_button.adjustSize()
        self.menu_button.move(max(0, self.centralWidget().width() - self.menu_button.width() - 16), 12)
        self.menu_button.raise_()
        self.badge.setMaximumWidth(max(100, self.centralWidget().width() - 180))
        self.badge.adjustSize()
        self.badge.move(16, 12)
        self.badge.raise_()

    def reveal_toolbar(self):
        if not hasattr(self, 'toolbar') or self.closing:
            return
        self.toolbar.show()
        self.place_chrome()
        self.hide_timer.start(2800)

    def hide_toolbar(self):
        focus = QApplication.focusWidget()
        if self.pinned or self.mode == 'grid' or self.toolbar.underMouse() or (focus and self.toolbar.isAncestorOf(focus)) or self.busy:
            self.hide_timer.start(2800)
        else:
            self.toolbar.hide()

    def toggle_pin(self):
        self.pinned = not self.pinned
        self.pin_button.setChecked(self.pinned)
        self.request.emit(('save', ('toolbar_pinned', self.pinned)))
        self.reveal_toolbar()

    def open_command_menu(self):
        self.command_menu.popup(self.menu_button.mapToGlobal(self.menu_button.rect().bottomLeft()))
        self.command_menu.setActiveAction(self.command_menu.actions()[0])

    def toggle_grid(self):
        if self.busy:
            return
        if self.mode == 'grid':
            self.focus_mode()
            return
        self.mode = 'grid'
        self.player.stop()
        self.filmstrip.hide()
        for key, job in list(self.jobs.items()):
            if job.cancel():
                self.jobs.pop(key, None)
        self.grid.set_items(self.items, self.timezone)
        self.grid.set_current(self.position)
        self.stack.setCurrentWidget(self.grid)
        self.grid.setFocus()
        self.update_overlay()
        self.reveal_toolbar()

    def focus_mode(self):
        if self.mode != 'grid':
            return
        self.mode = 'focus'
        self.filmstrip.setVisible(self.filmstrip_enabled)
        self.display()
        self.canvas.setFocus()
        self.reveal_toolbar()

    def spatial_navigation(self, key):
        if self.mode == 'grid':
            self.grid.move_spatial(key)
        elif key in ('Left', 'Right', 'Home', 'End'):
            self.navigate({'Left': -1, 'Right': 1, 'Home': -len(self.items), 'End': len(self.items)}[key])

    def selected_ids(self):
        if not self.selection or self.event_folder or not self.current():
            return set()
        try:
            return set(self.selection.members(self.current().identity))
        except ValueError:
            return set()

    def update_selection_ui(self):
        selected = self.selected_ids()
        self.grid.selected_ids = selected
        self.grid.excluded_ids = self.selection.excluded if self.selection and not self.event_folder else set()
        self.grid.viewport().update()
        if self.event_folder:
            text = 'EVENT BROWSE · READ ONLY · ' + Path(self.event_folder).name + ' · Ctrl+U returns to queue'
            self.selection_label.setText(text)
            self.badge.setText('EVENT BROWSE · READ ONLY')
            self.badge.show()
        elif self.selection:
            names = {i.identity: Path(i.path).name for i in self.items}
            first = names.get(self.selection.start, 'Start item no longer in queue')
            endpoint = Path(self.current().path).name if self.current() else '—'
            present = len(selected & names.keys())
            text = f'EVENT · {present} files inclusive   |   S: {first}   →   F endpoint: {endpoint}'
            if self.selection.changed(self.items):
                text += '   |   Timeline changed — review required'
            if self.current() and self.current().identity in self.selection.excluded:
                text += '   |   Current excluded'
            self.selection_label.setText(text)
            self.badge.setText(f'EVENT · {present} inclusive · S start / F finish / X exclude')
            self.badge.show()
        else:
            self.selection_label.setText('S mark start   ·   F finish inclusive   ·   A add to event   ·   M Misc')
            self.badge.hide()
        self.place_chrome()

    def clear_selection(self):
        if self.event_folder or self.busy:
            return
        self.selection = None
        self.update_overlay()
        self.update_filmstrip()
        self.save_session()

    def request_thumbnails(self, indexes):
        if self.closing:
            return
        wanted = {(self.items[n].identity, self.items[n].signature, 200, 130) for n in indexes if 0 <= n < len(self.items)}
        for key, future in list(self.thumb_jobs.items()):
            if key not in wanted and future.cancel():
                self.thumb_jobs.pop(key, None)
        for n in indexes:
            if not 0 <= n < len(self.items):
                continue
            item = self.items[n]
            key = (item.identity, item.signature, 200, 130)
            if key in self.thumb_jobs or key in self.thumb_failures or self.cache.get(key) is not None:
                continue
            if len(self.thumb_jobs) >= 64:
                break
            future = self.thumb_executor.submit(self.cache.decode, item, 200, 130)
            self.thumb_jobs[key] = future
            def done(job, k=key):
                if job.cancelled() or self.closing:
                    return
                try:
                    self.decoded.ready.emit(k, job.result(), '')
                except Exception as exc:
                    self.decoded.ready.emit(k, None, str(exc))
            future.add_done_callback(done)

    def thumbnail_size_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Contact sheet thumbnail size')
        layout = QVBoxLayout(dialog)
        label = QLabel('Thumbnail size (128–320 px)')
        layout.addWidget(label)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(128, 320)
        slider.setValue(self.grid.card_width)
        slider.valueChanged.connect(self.grid.set_thumbnail_size)
        slider.setAccessibleName('Thumbnail size in pixels')
        layout.addWidget(slider)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        self.activateWindow()
        (self.grid if self.mode == 'grid' else self.canvas).setFocus()
        self.request.emit(('save', ('thumbnail_size', self.grid.card_width)))

    def help(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Event Horizon · keyboard guide')
        dialog.setMinimumWidth(650)
        layout = QVBoxLayout(dialog)
        title = QLabel('Stay with your photos. Keep your hands on the keyboard.')
        title.setStyleSheet('font-size:16pt; font-weight:600; padding:12px;')
        title.setWordWrap(True)
        layout.addWidget(title)
        for heading, lines in [
            ('VIEW', 'G  Focus / contact sheet     Enter  Open highlighted photo\nArrows  Navigate (spatially in grid)     Home / End  First / last\nPage Up / Down  Grid page     Tab  Filmstrip     P  Pin toolbar\nWheel over strip  Scroll sideways     Wheel over photo  Zoom\nSpace  Play / pause video     F11  Full screen     Z  Full resolution\nF10  Open command menu'),
            ('ORGANIZE', 'S  Mark first item     F  Finish, including the current item\nX  Exclude / include     A  Add to event     M  Misc\nDelete  Recoverable deletion     Ctrl+Z  Verified Undo\nCtrl+W  Explicitly authorize organizing for the selected root'),
            ('BROWSE & SETTINGS', 'Ctrl+O  Choose root     Ctrl+E  Browse event read-only\nCtrl+U  Return to unorganized queue\nCtrl+, / Ctrl+.  Display rotation     Ctrl+T  Timezone\nCtrl+B  Cache budget     Ctrl+R  Recovery report\nH / ? / F1  This guide     Esc  Close overlay / leave mode')]:
            label = QLabel(heading + '\n\n' + lines)
            label.setStyleSheet('padding:12px; background:#172131; border-radius:8px;')
            layout.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        self.activateWindow()
        (self.grid if self.mode == 'grid' else self.canvas).setFocus()
