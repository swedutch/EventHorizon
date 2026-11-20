"""Read-only, muted playback probe. Never copies, edits, or stores media frames."""
import argparse
import json
import os
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QApplication
from event_horizon.video import VideoPlayer, VideoSurface

parser = argparse.ArgumentParser()
parser.add_argument('path')
parser.add_argument('--seconds', type=float, default=5)
args = parser.parse_args()
source = Path(args.path).resolve()
before = (source.stat().st_size, source.stat().st_mtime_ns)
app = QApplication([])
surface = VideoSurface()
surface.resize(1920, 1080)
player = VideoPlayer(muted=True)
player.setVideoOutput(surface)
frames, errors, ticks = [], [], []
player.frameReady.connect(lambda frame: frames.append((frame.width(), frame.height())))
player.errorOccurred.connect(errors.append)
timer = QTimer()
timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
timer.start(20)
player.setSource(QUrl.fromLocalFile(str(source)))
player.play()
deadline = time.monotonic() + max(20, args.seconds + 15)
play_until = None
try:
    while time.monotonic() < deadline:
        app.processEvents()
        if frames and play_until is None:
            play_until = time.monotonic() + args.seconds
        if errors or (play_until is not None and time.monotonic() >= play_until):
            break
        time.sleep(.005)
    started = time.perf_counter()
    player.stop()
    stop_ms = (time.perf_counter() - started) * 1000
    deadline = time.monotonic() + 5
    while player.retired and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    result = {'frames_received': len(frames), 'display_dimensions': frames[-1] if frames else None,
              'stop_call_ms': round(stop_ms, 2), 'max_ui_heartbeat_gap_ms': round(max((b-a)*1000 for a,b in zip(ticks,ticks[1:])), 2) if len(ticks)>1 else None,
              'helper_released': not player.retired, 'errors': errors, 'helper_exit_code': player.last_exit_code,
              'decoder_diagnostics': player.diagnostic_errors, 'helper_stats': player.helper_stats,
              'frames_delivered_by_helper': player.received_frames,
              'media_modified': (source.stat().st_size, source.stat().st_mtime_ns) != before}
    print(json.dumps(result, indent=2))
    if not frames or errors or player.retired:
        raise SystemExit(1)
finally:
    timer.stop()
    player.close()
    app.processEvents()
