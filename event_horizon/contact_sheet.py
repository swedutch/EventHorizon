"""Viewport-only thumbnail painting; no per-file widgets or filesystem reads."""
from bisect import bisect_right
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from PySide6.QtCore import Qt, Signal, QRect, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractScrollArea
from .metadata import VIDEO


class ContactSheet(QAbstractScrollArea):
    currentChanged = Signal(int)
    activated = Signal()
    thumbnailsNeeded = Signal(object)

    def __init__(self, cache, parent=None):
        super().__init__(parent)
        self.cache = cache
        self.items = []
        self.dates = []
        self.current = 0
        self.selected_ids = set()
        self.excluded_ids = set()
        self.card_width = 200
        self.rows = []
        self.tops = []
        self.locations = {}
        self.columns = 1
        self.hovered = -1
        self.failure_keys = set()
        self.bottom_inset = 170
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('Contact sheet; arrow keys navigate, Enter opens Focus mode')
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.verticalScrollBar().valueChanged.connect(self.refresh_visible)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self.request_visible)

    def set_items(self, items, timezone):
        anchor = next((index for _, _, _, indexes in self.visible_rows() for index in indexes), None)
        identity = self.items[anchor].identity if anchor is not None else None
        delta = self.rows[self.locations[anchor][0]][0] - self.verticalScrollBar().value() if anchor is not None else 0
        self.items = items
        self.dates = [datetime.fromtimestamp(i.stamp, ZoneInfo(timezone)).strftime('%A, %B %d, %Y') for i in items]
        self.relayout()
        if identity is not None:
            index = next((n for n, item in enumerate(items) if item.identity == identity), None)
            if index is not None:
                self.verticalScrollBar().setValue(self.rows[self.locations[index][0]][0] - delta)

    def set_thumbnail_size(self, width):
        self.card_width = max(128, min(320, width))
        self.relayout()
        self.ensure_current()

    def relayout(self):
        self.columns = max(1, (self.viewport().width() - 32) // (self.card_width + 12))
        self.row_height = int(self.card_width * .65) + 48
        self.rows, self.locations = [], {}
        y, start = 64, 0
        while start < len(self.items):
            end = start + 1
            while end < len(self.items) and self.dates[end] == self.dates[start]:
                end += 1
            self.rows.append((y, 40, self.dates[start], []))
            y += 40
            for first in range(start, end, self.columns):
                indexes = list(range(first, min(first + self.columns, end)))
                row_number = len(self.rows)
                self.rows.append((y, self.row_height, '', indexes))
                for column, index in enumerate(indexes):
                    self.locations[index] = (row_number, column)
                y += self.row_height + 12
            start = end
        self.tops = [row[0] for row in self.rows]
        self.verticalScrollBar().setRange(0, max(0, y + self.bottom_inset - self.viewport().height()))
        self.verticalScrollBar().setPageStep(self.viewport().height())
        self.refresh_visible()

    def visible_rows(self):
        offset = self.verticalScrollBar().value()
        first = max(0, bisect_right(self.tops, offset) - 1)
        for index in range(first, len(self.rows)):
            row = self.rows[index]
            if row[0] > offset + self.viewport().height():
                break
            yield row

    def visible_indexes(self):
        return [index for _, _, _, indexes in self.visible_rows() for index in indexes]

    def refresh_visible(self):
        self.viewport().update()
        self.refresh_timer.start(35)

    def request_visible(self):
        if self.isVisible():
            self.thumbnailsNeeded.emit(self.visible_indexes())

    def set_current(self, index, ensure=True):
        self.current = max(0, min(index, len(self.items) - 1))
        if ensure:
            self.ensure_current()
        self.viewport().update()

    def ensure_current(self):
        location = self.locations.get(self.current)
        if location is None:
            return
        y, height, _, _ = self.rows[location[0]]
        offset = self.verticalScrollBar().value()
        if y < offset:
            self.verticalScrollBar().setValue(max(0, y - 40))
        elif y + height > offset + self.viewport().height() - self.bottom_inset:
            self.verticalScrollBar().setValue(y + height - self.viewport().height() + self.bottom_inset)

    def move_spatial(self, key):
        if not self.items:
            return
        target = self.current
        if key in ('Left', 'Right', 'Home', 'End'):
            target = {'Left': self.current - 1, 'Right': self.current + 1,
                      'Home': 0, 'End': len(self.items) - 1}[key]
        else:
            row, column = self.locations[self.current]
            direction = -1 if key in ('Up', 'PageUp') else 1
            steps = max(1, self.viewport().height() // (self.row_height + 12)) if key.startswith('Page') else 1
            while steps:
                row += direction
                while 0 <= row < len(self.rows) and not self.rows[row][3]:
                    row += direction
                if not 0 <= row < len(self.rows):
                    break
                indexes = self.rows[row][3]
                target = indexes[min(column, len(indexes) - 1)]
                steps -= 1
        target = max(0, min(target, len(self.items) - 1))
        self.currentChanged.emit(target)

    def card_rect(self, y, column):
        return QRect(16 + column * (self.card_width + 12),
                     y - self.verticalScrollBar().value(), self.card_width, self.row_height)

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.fillRect(self.viewport().rect(), QColor('#0b1018'))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.items:
            painter.setPen(QColor('#a6b4c8'))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, 'Waiting for media…')
        for y, height, date, indexes in self.visible_rows():
            if date:
                painter.setPen(QColor('#a6b4c8'))
                painter.drawText(QRect(20, y - self.verticalScrollBar().value(), self.viewport().width() - 40, height), Qt.AlignmentFlag.AlignVCenter, date)
                continue
            for column, index in enumerate(indexes):
                item = self.items[index]
                rect = self.card_rect(y, column)
                active = index == self.current
                selected = item.identity in self.selected_ids
                painter.setBrush(QColor('#173e3a' if selected else '#223149' if index == self.hovered else '#161f2b'))
                painter.setPen(QPen(QColor('#8cbcff' if active else '#4ad4b1' if selected else '#273345'), 3 if active else 1))
                painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 8, 8)
                image_rect = rect.adjusted(8, 8, -8, -35)
                image = self.cache.get((item.identity, item.signature, 200, 130))
                if image is not None and not image.isNull():
                    size = image.size().scaled(image_rect.size(), Qt.AspectRatioMode.KeepAspectRatio)
                    target = QRect(image_rect.center().x() - size.width() // 2, image_rect.center().y() - size.height() // 2, size.width(), size.height())
                    painter.drawImage(target, image)
                else:
                    painter.setPen(QColor('#73849c'))
                    failed = (item.identity, item.signature, 200, 130) in self.failure_keys
                    painter.drawText(image_rect, Qt.AlignmentFlag.AlignCenter, 'Preview unavailable' if failed else 'Preview pending')
                badges = []
                if Path(item.path).suffix.lower() in VIDEO:
                    badges.append('VIDEO')
                if item.metadata.get('confidence') != 'high':
                    badges.append('? DATE')
                if item.identity in self.excluded_ids:
                    badges.append('EXCLUDED')
                if badges:
                    badge = '  '.join(badges)
                    badge_rect = QRect(rect.x() + 8, rect.y() + 8, min(rect.width() - 16, painter.fontMetrics().horizontalAdvance(badge) + 12), 23)
                    painter.fillRect(badge_rect, QColor('#111b2b'))
                    painter.setPen(QColor('#f5d790'))
                    painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge)
                painter.setPen(QColor('#f1f5fb'))
                text = painter.fontMetrics().elidedText(Path(item.path).name, Qt.TextElideMode.ElideMiddle, rect.width() - 20)
                painter.drawText(rect.adjusted(10, rect.height() - 31, -10, -6), Qt.AlignmentFlag.AlignVCenter, text)

    def mousePressEvent(self, event):
        self.setFocus()
        for y, _, _, indexes in self.visible_rows():
            for column, index in enumerate(indexes):
                if self.card_rect(y, column).contains(event.position().toPoint()):
                    self.currentChanged.emit(index)
                    return

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)
        self.activated.emit()

    def mouseMoveEvent(self, event):
        hovered = -1
        for y, _, _, indexes in self.visible_rows():
            for column, index in enumerate(indexes):
                if self.card_rect(y, column).contains(event.position().toPoint()):
                    hovered = index
                    break
        if hovered != self.hovered:
            self.hovered = hovered
            if hovered >= 0:
                item = self.items[hovered]
                self.setToolTip(f'{Path(item.path).name}\n{self.dates[hovered]}\nTimestamp: {item.metadata.get("source", "unknown")} · {item.metadata.get("confidence", "unknown")} confidence')
            else:
                self.setToolTip('')
            self.viewport().update()

    def leaveEvent(self, event):
        self.hovered = -1
        self.viewport().update()
        super().leaveEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.relayout()

    def showEvent(self, event):
        super().showEvent(event)
        self.ensure_current()
        self.refresh_visible()
