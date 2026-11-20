import os
import subprocess
from pathlib import Path
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtCore import QUrl
from event_horizon.dependencies import ffmpeg, enable_heif
from event_horizon.cache import ImageCache
from event_horizon.indexer import Item
from event_horizon.metadata import capture
from test_viewer import wait


def test_heic_decode_and_exif_local(tmp_path):
    enable_heif()
    p = tmp_path / 'test.heic'
    Image.new('RGB', (320, 240), 'green').save(p, format='HEIF')
    item = Item('heic', str(p), 0, 'v1', p.stat().st_size, {})
    image = ImageCache(tmp_path / 'cache').decode(item, 160, 120)
    assert image.width() == 160
    p = tmp_path / 'camera.jpg'
    exif = Image.Exif()
    exif[36867] = '2026:06:14 12:00:00'
    Image.new('RGB', (20, 20)).save(p, exif=exif)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    timestamp, metadata = capture(p, 'America/Los_Angeles')
    assert datetime.fromtimestamp(timestamp, ZoneInfo('UTC')).hour == 19
    assert metadata['source'] == 'DateTimeOriginal'


def test_real_video_playback_and_poster(tmp_path):
    app = QApplication.instance() or QApplication([])
    p = tmp_path / 'synthetic.mp4'
    subprocess.run([ffmpeg(), '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=320x240:r=15',
                    '-t', '2', '-pix_fmt', 'yuv420p', str(p)], check=True, timeout=30,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    item = Item('video', str(p), 0, 'v1', p.stat().st_size, {})
    image = ImageCache(tmp_path / 'cache').decode(item, 160, 120)
    assert not image.isNull()
    widget = QVideoWidget()
    player = QMediaPlayer()
    audio = QAudioOutput()
    player.setAudioOutput(audio)
    player.setVideoOutput(widget)
    frames = []
    widget.videoSink().videoFrameChanged.connect(lambda frame: frames.append(frame.isValid()))
    player.setSource(QUrl.fromLocalFile(str(p)))
    player.play()
    try:
        wait(app, lambda: any(frames), timeout=15)
        assert player.error() == QMediaPlayer.Error.NoError
        player.pause()
        assert player.playbackState() == QMediaPlayer.PlaybackState.PausedState
    finally:
        player.stop()
        player.setSource(QUrl())
        widget.close()
