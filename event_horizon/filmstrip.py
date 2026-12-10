"""Horizontal thumbnail strip with mouse-wheel and touchpad scrolling."""
from PySide6.QtWidgets import QApplication, QListWidget


class Filmstrip(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._wheel_remainder = 0.0

    def wheelEvent(self, event):
        pixels, angle = event.pixelDelta(), event.angleDelta()
        if not pixels.isNull():
            distance = pixels.x() or pixels.y()
        else:
            distance = (angle.x() or angle.y()) / 120 * QApplication.wheelScrollLines() * 40
        # Preserve small high-resolution wheel deltas instead of dropping them.
        self._wheel_remainder += distance
        step = int(self._wheel_remainder)
        self._wheel_remainder -= step
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - step)
        event.accept()
