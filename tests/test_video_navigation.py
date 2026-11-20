"""Exercise the reported S(photo), S(video), Left sequence with real codecs."""
import os
import subprocess
import sys
import time
from pathlib import Path
import pytest
from PIL import Image
from PySide6.QtCore import QUrl, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from event_horizon.dependencies import ffmpeg
from event_horizon.indexer import Item
from event_horizon.video import VideoPlayer, VideoSurface
from event_horizon.viewer import Viewer
from test_viewer import wait


def generate_clip(path, codec='libx264', dimensions='320x240', rate=30):
    arguments = [ffmpeg(), '-v', 'error', '-f', 'lavfi', '-i', f'color=c=navy:s={dimensions}:r={rate}',
                 '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', '2', '-c:v', codec,
                 '-threads', '2', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac']
    if codec == 'libx265':
        arguments += ['-x265-params', 'pools=2:frame-threads=2:log-level=error', '-tag:v', 'hvc1']
    subprocess.run(arguments + [str(path)], capture_output=True, check=True, timeout=90,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


@pytest.mark.parametrize('codec,dimensions,rate', [('libx264', '320x240', 30), ('libx265', '3840x2160', 60)])
def test_photo_s_video_s_left_and_rapid_reentry(tmp_path, codec, dimensions, rate):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / 'synthetic'
    root.mkdir()
    photo = root / 'photo.jpg'
    Image.new('RGB', (640, 480), 'green').save(photo)
    video = root / 'video.mp4'
    generate_clip(video, codec, dimensions, rate)
    window = Viewer(tmp_path / 'state')
    window.show()
    window.activateWindow()
    # Avoid the filesystem worker reordering a deliberately constructed test timeline.
    app.processEvents()
    window.timer.stop()
    window.items = [Item('photo', str(photo), 1, 'v1', photo.stat().st_size, {}),
                    Item('video', str(video), 2, 'v1', video.stat().st_size, {})]
    window.grid.set_items(window.items, window.timezone)
    window.display()
    frames, errors = [], []
    window.player.frameReady.connect(lambda frame: frames.append(frame.size()))
    window.player.errorOccurred.connect(errors.append)
    try:
        QTest.keyClick(window, Qt.Key.Key_S)
        assert window.selection.start == 'photo'
        QTest.keyClick(window, Qt.Key.Key_Right)
        wait(app, lambda: bool(frames) or bool(errors), timeout=20)
        assert frames, errors
        process = window.player.process
        QTest.keyClick(window, Qt.Key.Key_S)
        assert window.selection.start == 'video'
        assert window.player.process is process  # S never restarts the decoder.
        window.toggle_filmstrip()
        app.processEvents()
        assert window.player.process is process  # Layout-only refresh does not reload video.
        heartbeat = []
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        started = time.perf_counter()
        QTest.keyClick(window, Qt.Key.Key_Left)
        assert time.perf_counter() - started < .5
        wait(app, lambda: heartbeat and not window.player.retired)
        assert window.current().identity == 'photo'
        assert window.selection.start == 'video'
        assert window.selection.members('photo') == ['photo', 'video']
        assert window.player.process is None
        # Leaving a video immediately during startup must also be safe.
        for _ in range(8):
            window.navigate(1)
            window.mark_start()
            window.navigate(-1)
            app.processEvents()
        wait(app, lambda: not window.player.retired)
        assert window.current().identity == 'photo'
        assert not errors
        assert photo.exists() and video.exists()
        assert not any(key[0] == 'video' and key[2:] != (200, 130) for key in window.cache.data)
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize('behavior', ['hang', 'crash', 'invalid'])
def test_decoder_failure_cannot_freeze_parent(tmp_path, behavior):
    app = QApplication.instance() or QApplication([])
    script = {'hang': 'import time; time.sleep(60)',
              'crash': 'import os; os._exit(17)',
              'invalid': "import sys,time; sys.stdout.buffer.write(b'bad!!'); sys.stdout.buffer.flush(); time.sleep(60)"}[behavior]
    player = VideoPlayer(command=[sys.executable, '-c', script])
    surface = VideoSurface()
    player.setVideoOutput(surface)
    player.stall_timeout = 1
    errors, beats = [], []
    player.errorOccurred.connect(errors.append)
    timer = QTimer()
    timer.timeout.connect(lambda: beats.append(time.monotonic()))
    timer.start(20)
    player.setSource(QUrl.fromLocalFile(str(tmp_path / 'synthetic.mp4')))
    player.play()
    try:
        wait(app, lambda: bool(errors), timeout=5)
        wait(app, lambda: not player.retired)
        assert player.process is None
        assert beats
        assert 'unchanged' in surface.message
        started = time.perf_counter()
        player.stop()
        assert time.perf_counter() - started < .1
    finally:
        timer.stop()
        player.close()
        app.processEvents()


def test_late_video_frames_do_not_replace_new_selection(tmp_path):
    app = QApplication.instance() or QApplication([])
    from PySide6.QtGui import QImage
    player = VideoPlayer()
    frames = []
    player.frameReady.connect(frames.append)
    old_generation = player.generation
    player.stop()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    player._accept_frame(old_generation, image)
    assert not frames
    player.close()


def test_play_pause_replay_and_file_release(tmp_path):
    app = QApplication.instance() or QApplication([])
    video = tmp_path / 'with-audio.mp4'
    generate_clip(video)
    player = VideoPlayer(muted=True)
    player.setVideoOutput(VideoSurface())
    frames, errors = [], []
    player.frameReady.connect(lambda image: frames.append(time.monotonic()))
    player.errorOccurred.connect(errors.append)
    player.setSource(QUrl.fromLocalFile(str(video)))
    player.play()
    try:
        wait(app, lambda: len(frames) >= 4 or errors)
        assert not errors
        player.pause()
        assert player.playbackState() == player.PlaybackState.PausedState
        # Allow already-in-flight frames to settle, then verify pause stays paused.
        until = time.monotonic() + .2
        while time.monotonic() < until:
            app.processEvents()
            time.sleep(.01)
        count = len(frames)
        until = time.monotonic() + .2
        while time.monotonic() < until:
            app.processEvents()
            time.sleep(.01)
        assert len(frames) == count
        player.play()
        wait(app, lambda: len(frames) > count)
        wait(app, lambda: player.playbackState() == player.PlaybackState.StoppedState)
        original_process = player.process
        player.play()
        assert player.process is not original_process
        wait(app, lambda: not player.retired and len(frames) > count + 5)
        released = []
        player.stop()
        player.when_stopped(lambda: released.append(True), lambda: pytest.fail('Decoder did not release file'))
        wait(app, lambda: bool(released))
        from event_horizon.transfers import protected_source
        with protected_source(video):
            pass
        assert not errors
    finally:
        player.close()
        app.processEvents()
