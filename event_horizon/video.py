"""Crash-contained FFmpeg video / Qt audio playback with nonblocking navigation."""
import json
import logging
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PySide6.QtCore import QObject, Signal, QProcess, QProcessEnvironment, QTimer, QUrl, Qt
from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtWidgets import QWidget
from PySide6.QtMultimedia import QMediaPlayer

MAX_PACKET = 8 * 1024 * 1024
log = logging.getLogger('event_horizon.video')


class VideoSurface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.frame = QImage()
        self.message = 'Loading video…'
        self.setMinimumSize(1, 1)

    def show_frame(self, frame):
        self.frame = frame
        self.update()

    def reset(self, message='Loading video…'):
        self.frame = QImage()
        self.message = message
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#080b10'))
        if self.frame.isNull():
            painter.setPen(QColor('#dce7f5'))
            painter.drawText(self.rect().adjusted(24, 24, -24, -24), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        size = self.frame.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        from PySide6.QtCore import QRect
        target = QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2, size.width(), size.height())
        painter.drawImage(target, self.frame)


class VideoPlayer(QObject):
    """Small QMediaPlayer-compatible facade. No codec/native player lives in the UI."""
    errorOccurred = Signal(str)
    frameReady = Signal(object)
    _decoded = Signal(int, object)
    PlaybackState = QMediaPlayer.PlaybackState

    def __init__(self, parent=None, command=None, muted=False):
        super().__init__(parent)
        self._source = QUrl()
        self._state = self.PlaybackState.StoppedState
        self._error = ''
        self.surface = None
        self.process = None
        self.retired = set()
        self.generation = 0
        self.buffer = bytearray()
        self.latest_frame = None
        self.decoding = False
        self.closed = False
        self.pending_release = []
        self.command = command
        self.muted = muted
        self.last_exit_code = None
        self.diagnostic_errors = []
        self.helper_stats = {}
        self.received_frames = 0
        self.last_activity = self.last_frame = 0.0
        self.stall_timeout = 15.0
        self.decoder = ThreadPoolExecutor(max_workers=1, thread_name_prefix='video-display')
        self._decoded.connect(self._accept_frame)
        self.watchdog = QTimer(self)
        self.watchdog.timeout.connect(self.check_health)
        self.watchdog.start(500)

    def setVideoOutput(self, surface):
        self.surface = surface
        self.frameReady.connect(surface.show_frame)

    def source(self):
        return self._source

    def setSource(self, source):
        if source == self._source:
            return
        self.stop()
        self._source = QUrl(source)

    def playbackState(self):
        return self._state

    def errorString(self):
        return self._error

    def play(self):
        if self.closed or self._source.isEmpty():
            return
        if self.process is not None and self._state == self.PlaybackState.StoppedState:
            self.stop()
        if self.process is not None:
            self._state = self.PlaybackState.PlayingState
            self.last_frame = time.monotonic()
            self._send('play')
            return
        if not self._source.isLocalFile():
            self._fail('Only local media files are supported.')
            return
        self.generation += 1
        generation = self.generation
        self._error = ''
        self.helper_stats = {}
        self.received_frames = 0
        self.diagnostic_errors = []
        self.last_exit_code = None
        self.buffer.clear()
        self.latest_frame = None
        self.last_activity = self.last_frame = time.monotonic()
        self._state = self.PlaybackState.PlayingState
        if self.surface:
            self.surface.reset()
        process = QProcess(self)
        self.process = process
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert('QT_QPA_PLATFORM', 'offscreen')
        environment.insert('QT_LOGGING_RULES', '*.debug=false')
        environment.insert('EVENT_HORIZON_VIDEO_MUTED', '1' if self.muted else '0')
        process.setProcessEnvironment(environment)
        process.setWorkingDirectory(str(Path(__file__).resolve().parents[1]))
        program = str(Path(sys.executable).with_name('python.exe')) if sys.executable.lower().endswith('pythonw.exe') else sys.executable
        width = min(1920, max(320, self.surface.width() if self.surface else 1280))
        height = min(1080, max(240, self.surface.height() if self.surface else 720))
        arguments = ['-m', 'event_horizon.video_worker', self._source.toLocalFile(), str(width), str(height)]
        if self.command is not None:
            program, arguments = self.command[0], self.command[1:]
        process.readyReadStandardOutput.connect(lambda: self._read(process, generation))
        process.started.connect(lambda: process.kill() if generation != self.generation or self.closed else None)
        # Always drain native codec diagnostics; do not retain unbounded stderr or media metadata.
        process.readyReadStandardError.connect(lambda: self._read_diagnostics(process))
        process.finished.connect(lambda code, status: self._finished(process, generation, code))
        process.errorOccurred.connect(lambda error: self._process_error(process, generation, error))
        process.start(program, arguments)
        log.info('Playback helper started generation=%s', generation)

    def pause(self):
        if self.process is not None:
            self._state = self.PlaybackState.PausedState
            self._send('pause')

    def _send(self, action):
        if self.process is not None:
            self.process.write((json.dumps({'action': action}) + '\n').encode())

    def stop(self):
        self.generation += 1
        self._state = self.PlaybackState.StoppedState
        self.latest_frame = None
        self.buffer.clear()
        process, self.process = self.process, None
        if process is not None:
            self.retired.add(process)
            # Never call native codec stop/destruction or waitForFinished on the UI thread.
            process.kill()
            if process.state() == QProcess.ProcessState.NotRunning:
                self.retired.discard(process)
                process.deleteLater()

    def _read(self, process, generation):
        data = bytes(process.readAllStandardOutput())
        if generation != self.generation or process is not self.process:
            return
        self.buffer.extend(data)
        while len(self.buffer) >= 5:
            length = struct.unpack('!I', self.buffer[:4])[0]
            if not 1 <= length <= MAX_PACKET:
                self._fail('Invalid video helper output; playback stopped safely.')
                return
            if len(self.buffer) < length + 4:
                break
            kind = self.buffer[4]
            payload = bytes(self.buffer[5:4 + length])
            del self.buffer[:4 + length]
            self.last_activity = time.monotonic()
            if kind == ord('F'):
                self.received_frames += 1
                self.last_frame = self.last_activity
                self.latest_frame = (generation, payload)
            elif kind == ord('J'):
                try:
                    message = json.loads(payload)
                except (ValueError, UnicodeError):
                    self._fail('Invalid video helper status.')
                    return
                if message.get('error'):
                    self._fail(str(message['error']))
                    return
                if 'frames' in message:
                    self.helper_stats = message
                if message.get('state') == 'stopped':
                    self._state = self.PlaybackState.StoppedState
        if len(self.buffer) > MAX_PACKET + 4:
            self._fail('Video helper exceeded the display buffer limit.')
            return
        self._decode_latest()

    def _decode_latest(self):
        if self.decoding or self.latest_frame is None or self.closed:
            return
        generation, payload = self.latest_frame
        self.latest_frame = None
        self.decoding = True
        future = self.decoder.submit(QImage.fromData, payload, 'JPEG')
        def done(job):
            if self.closed:
                return
            try:
                frame = job.result()
            except Exception:
                frame = QImage()
            self._decoded.emit(generation, frame)
        future.add_done_callback(done)

    def _accept_frame(self, generation, frame):
        self.decoding = False
        if generation == self.generation and not frame.isNull() and not self.closed:
            self.frameReady.emit(frame)
        self._decode_latest()

    def _finished(self, process, generation, code):
        self.retired.discard(process)
        if process is self.process and generation == self.generation:
            self.last_exit_code = code
            log.warning('Video helper exited code=%s diagnostics=%s', code, self.diagnostic_errors)
            self.process = None
            self._fail('Video playback ended unexpectedly. Press Space to retry; Left/Right still browse.')
        process.deleteLater()
        self._flush_releases()

    def _read_diagnostics(self, process):
        text = bytes(process.readAllStandardError()).decode('utf-8', errors='replace')
        if process is self.process:
            self.diagnostic_errors.extend(line[:300] for line in text.splitlines() if any(word in line.lower() for word in ('memory', 'malloc', 'allocat', 'fatal', 'assert')))
            self.diagnostic_errors = self.diagnostic_errors[-8:]

    def _process_error(self, process, generation, error):
        if process is self.process and generation == self.generation and error == QProcess.ProcessError.FailedToStart:
            self._fail('Could not start the video helper: ' + process.errorString())

    def _fail(self, message):
        self.stop()
        self._error = message
        log.warning('Playback contained: %s', message)
        if self.surface:
            self.surface.reset(message + '\nOriginal media is unchanged.')
        self.errorOccurred.emit(message)

    def check_health(self):
        self._flush_releases()
        if self.process is None:
            return
        now = time.monotonic()
        if now - self.last_activity > self.stall_timeout or (self._state == self.PlaybackState.PlayingState and now - self.last_frame > self.stall_timeout):
            self._fail('Video decoder stopped responding. Press Space to retry, or continue browsing.')

    def when_stopped(self, callback, failure):
        """Only start a transfer after helper termination released its file handles."""
        self.pending_release.append((callback, failure, time.monotonic() + 5))
        self._flush_releases()

    def _flush_releases(self):
        pending, self.pending_release = self.pending_release, []
        for callback, failure, deadline in pending:
            if self.process is None and not self.retired:
                callback()
            elif time.monotonic() >= deadline:
                failure()
            else:
                self.pending_release.append((callback, failure, deadline))

    def close(self):
        self.closed = True
        self.pending_release.clear()
        self.watchdog.stop()
        self.stop()
        for process in list(self.retired):
            process.kill()
        self.decoder.shutdown(wait=False, cancel_futures=True)
