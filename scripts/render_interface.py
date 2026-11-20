"""Render the coordinated modes using only a disposable synthetic collection."""
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QFont
from PySide6.QtCore import QTimer
from event_horizon.viewer import Viewer

output = Path(__file__).resolve().parents[1] / 'test-results'
output.mkdir(exist_ok=True)
app = QApplication([])
QFontDatabase.addApplicationFont('C:/Windows/Fonts/segoeui.ttf')
app.setFont(QFont('Segoe UI', 10))


def wait(predicate):
    end = time.monotonic() + 30
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(.02)
    raise RuntimeError('Timed out preparing UI render')


with tempfile.TemporaryDirectory(prefix='eh-interface-') as folder:
    root = Path(folder) / 'media'
    root.mkdir()
    for n in range(36):
        image = Image.new('RGB', (1280, 800), (20 + n * 3, 60 + n * 2, 100 + n * 3))
        draw = ImageDraw.Draw(image)
        draw.ellipse((650 - n * 7, 90, 800 - n * 7, 240), fill=(235, 194, 128))
        draw.polygon([(0, 600), (350, 270 + n * 6), (750, 650), (1000, 350), (1280, 600), (1280, 800), (0, 800)], fill=(32, 80 + n, 92))
        draw.text((35, 35), f'SYNTHETIC LANDSCAPE {n + 1:02}', fill='white', font_size=26)
        image.save(root / f'PXL_202606{14 + n // 12}_12{n % 12:02}00123.jpg')
    event = root / '2026-06-10 Earlier trip'
    event.mkdir()
    Image.new('RGB', (1280, 800), '#27485d').save(event / 'organized.jpg')
    window = Viewer(Path(folder) / 'state', str(root))
    window.resize(1280, 900)
    window.show()
    try:
        wait(lambda: len(window.items) == 36 and not window.jobs)
        window.pinned = True
        window.navigate(8)
        window.mark_start()
        window.navigate(7)
        window.toggle_filmstrip()
        wait(lambda: not window.jobs and not window.thumb_jobs)
        window.grab().save(str(output / 'focus-filmstrip.png'))
        window.toggle_grid()
        wait(lambda: bool(window.thumb_jobs))
        wait(lambda: not window.thumb_jobs)
        window.grab().save(str(output / 'contact-sheet.png'))
        def help_capture():
            modal = QApplication.activeModalWidget()
            modal.grab().save(str(output / 'keyboard-help.png'))
            modal.reject()
        QTimer.singleShot(100, help_capture)
        window.help()
        window.open_event(str(event))
        wait(lambda: len(window.items) == 1)
        window.focus_mode()
        wait(lambda: not window.jobs)
        window.grab().save(str(output / 'event-read-only.png'))
    finally:
        window.close()
print('Rendered Focus, contact sheet, help, and read-only event browsing to', output)
