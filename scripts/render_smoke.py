"""Render the actual Qt viewer on synthetic media and record UI navigation latency."""
import json
import os
import sys
import time
import statistics
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QFont
from event_horizon.viewer import Viewer

project = Path(__file__).resolve().parents[1]
output = project / 'test-results'
output.mkdir(exist_ok=True)
app = QApplication([])
QFontDatabase.addApplicationFont('C:/Windows/Fonts/segoeui.ttf')
app.setFont(QFont('Segoe UI', 10))
viewer = Viewer(output / 'render-state', str(project / 'demo-media'))
viewer.resize(1280, 800)
viewer.show()

def wait(predicate, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(.01)
    raise RuntimeError('Viewer readiness timed out')

try:
    wait(lambda: len(viewer.items) >= 24)
    wait(lambda: len(viewer.cache.data) >= 7)
    viewer.toggle_filmstrip()
    wait(lambda: viewer.filmstrip.count() > 0 and len(viewer.cache.data) >= 14)
    for n in range(6):
        viewer.navigate(1)
        wait(lambda: not viewer.image.pixmap().isNull())
    for n in range(6):
        viewer.navigate(-1)
        wait(lambda: not viewer.image.pixmap().isNull())
    viewer.grab().save(str(output / 'viewer.png'))
    times = viewer.latencies[-12:]
    result = {'rendered_items': len(viewer.items), 'navigation_samples': len(times),
        'render_median_ms': statistics.median(times), 'render_p95_ms': sorted(times)[int(len(times) * .95)],
        'read_only': viewer.read_only}
    (output / 'viewer-measurements.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
finally:
    viewer.close()
