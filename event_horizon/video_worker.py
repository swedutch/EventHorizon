"""Private, disposable playback host. Only this process owns the native codec."""
import ctypes
import json
import os
import queue
import struct
import sys
import threading
import time


def limit_memory():
    """Bound this helper and its decoders to 1 GiB total Windows commit."""
    if os.name != 'nt':
        return None
    from ctypes import wintypes
    class Basic(ctypes.Structure):
        _fields_ = [('per_process', ctypes.c_int64), ('per_job', ctypes.c_int64),
                    ('flags', wintypes.DWORD), ('min_working', ctypes.c_size_t),
                    ('max_working', ctypes.c_size_t), ('active', wintypes.DWORD),
                    ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD)]
    class IO(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ('read_ops', 'write_ops', 'other_ops', 'read_bytes', 'write_bytes', 'other_bytes')]
    class Extended(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', IO), ('process_memory', ctypes.c_size_t),
                    ('job_memory', ctypes.c_size_t), ('peak_process', ctypes.c_size_t), ('peak_job', ctypes.c_size_t)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Extended()
    # Child FFmpeg processes inherit this job; never leave decoders/audio orphaned.
    limits.basic.flags = 0x100 | 0x200 | 0x2000  # PROCESS_MEMORY | JOB_MEMORY | KILL_ON_JOB_CLOSE
    limits.process_memory = 1024 * 1024 * 1024
    limits.job_memory = limits.process_memory
    if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel.AssignProcessToJobObject(handle, kernel.GetCurrentProcess()):
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    def peak_memory():
        current = Extended()
        if kernel.QueryInformationJobObject(handle, 9, ctypes.byref(current), ctypes.sizeof(current), None):
            return current.peak_job
        return None
    return handle, peak_memory  # Keep the job handle alive for this process's lifetime.


def main():
    job = limit_memory()
    import subprocess
    from .dependencies import ffmpeg
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtMultimedia import QAudioSink, QAudioFormat, QMediaDevices
    app = QGuiApplication([])
    output = queue.Queue(maxsize=2)
    commands = queue.Queue(maxsize=32)
    video_frames = queue.Queue(maxsize=3)
    audio_chunks = queue.Queue(maxsize=8)
    video_done, audio_done = threading.Event(), threading.Event()
    failures = queue.Queue()

    def send(kind, payload):
        packet = struct.pack('!I', len(payload) + 1) + kind + payload
        try:
            output.put_nowait(packet)
        except queue.Full:
            try:
                output.get_nowait()
            except queue.Empty:
                pass
            try:
                output.put_nowait(packet)
            except queue.Full:
                pass

    def status(**value):
        send(b'J', json.dumps(value).encode())

    def write_output():
        while True:
            packet = output.get()
            try:
                sys.stdout.buffer.write(packet)
                sys.stdout.buffer.flush()
            except (OSError, BrokenPipeError):
                os._exit(0)

    def read_commands():
        for line in sys.stdin.buffer:
            try:
                commands.put(json.loads(line), timeout=1)
            except (ValueError, queue.Full):
                pass
        os._exit(0)

    threading.Thread(target=write_output, daemon=True).start()
    threading.Thread(target=read_commands, daemon=True).start()
    path, width, height = sys.argv[1], min(1920, int(sys.argv[2])), min(1080, int(sys.argv[3]))
    executable = ffmpeg()
    if not executable:
        status(error='FFmpeg is unavailable. Run Setup.cmd to install video support.')
        return app.exec()
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    common = [executable, '-nostdin', '-hide_banner', '-loglevel', 'error']
    video_process = subprocess.Popen(common + ['-threads', '6', '-filter_threads', '2', '-i', path, '-map', '0:v:0', '-an', '-sn', '-dn', '-vf',
        f'fps=30,scale={width}:{height}:force_original_aspect_ratio=decrease',
        '-c:v', 'mjpeg', '-q:v', '4', '-threads', '2', '-f', 'mpjpeg', '-'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    audio_process = subprocess.Popen(common + ['-threads', '2', '-i', path, '-map', '0:a:0', '-vn', '-sn', '-dn', '-ac', '2', '-ar', '48000', '-f', 's16le', '-'],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)

    def read_video():
        stream = video_process.stdout
        try:
            while True:
                line = stream.readline(8192)
                if not line:
                    break
                if not line.lower().startswith(b'content-length:'):
                    continue
                length = int(line.split(b':', 1)[1])
                if not 0 < length < 8 * 1024 * 1024:
                    raise ValueError('Invalid FFmpeg frame length')
                while line.strip():
                    line = stream.readline(8192)
                    if not line:
                        raise ValueError('Incomplete FFmpeg frame header')
                data = bytearray()
                while len(data) < length:
                    chunk = stream.read(length - len(data))
                    if not chunk:
                        raise ValueError('Incomplete FFmpeg frame')
                    data.extend(chunk)
                video_frames.put(bytes(data))
            if video_process.wait() != 0:
                failures.put('FFmpeg could not decode this video.')
        except Exception as exc:
            failures.put(str(exc))
        finally:
            video_done.set()

    def drain_video_errors():
        # Drain diagnostics without retaining potentially sensitive container metadata.
        for line in video_process.stderr:
            pass

    def read_audio():
        try:
            while True:
                chunk = audio_process.stdout.read(3840)  # 20 ms of stereo PCM
                if not chunk:
                    break
                audio_chunks.put(chunk)
        finally:
            audio_done.set()

    threading.Thread(target=read_video, daemon=True).start()
    threading.Thread(target=drain_video_errors, daemon=True).start()
    threading.Thread(target=read_audio, daemon=True).start()
    audio_format = QAudioFormat()
    audio_format.setSampleRate(48000)
    audio_format.setChannelCount(2)
    audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    audio_device = QMediaDevices.defaultAudioOutput()
    audio_sink = None
    audio_output = None
    if not audio_device.isNull():
        audio_sink = QAudioSink(audio_device, audio_format)
        audio_sink.setBufferSize(19200)  # 100 ms; bound the audio lead over video.
        audio_sink.setVolume(0 if os.environ.get('EVENT_HORIZON_VIDEO_MUTED') == '1' else 1)
        audio_output = audio_sink.start()
    state = {'playing': True, 'started': False, 'origin': 0.0, 'paused_at': 0.0,
             'frames': 0, 'audio_bytes': 0, 'pending_audio': b'', 'ended': False}

    def pump():
        now = time.monotonic()
        while not commands.empty():
            command = commands.get_nowait().get('action')
            if command == 'pause' and state['playing']:
                state['playing'] = False
                state['paused_at'] = now
                if audio_sink:
                    audio_sink.suspend()
                status(state='paused')
            elif command == 'play' and not state['playing']:
                if state['started']:
                    state['origin'] += now - state['paused_at']
                state['playing'] = True
                if audio_sink:
                    audio_sink.resume()
                status(state='playing')
        if not failures.empty():
            status(error=failures.get_nowait())
            return
        if not state['playing'] or state['ended']:
            return
        if not state['started']:
            if video_frames.empty() or (audio_chunks.empty() and not audio_done.is_set()):
                return
            state['started'] = True
            state['origin'] = now
        elapsed = now - state['origin']
        # Feed at most 100 ms of PCM ahead of the common playback clock.
        target_audio = int((elapsed + .1) * 192000)
        while state['audio_bytes'] < target_audio:
            if not state['pending_audio']:
                try:
                    state['pending_audio'] = audio_chunks.get_nowait()
                except queue.Empty:
                    break
            chunk = state['pending_audio']
            if audio_output:
                free = audio_sink.bytesFree()
                if free <= 0:
                    break
                written = audio_output.write(chunk[:free])
                if written <= 0:
                    break
            else:
                written = len(chunk)
            state['audio_bytes'] += written
            state['pending_audio'] = chunk[written:]
        target_frame = int(elapsed * 30)
        latest = None
        while state['frames'] <= target_frame:
            try:
                latest = video_frames.get_nowait()
                state['frames'] += 1
            except queue.Empty:
                break
        if latest is not None:
            send(b'F', latest)
        if video_done.is_set() and video_frames.empty():
            state['ended'] = True
            status(state='stopped')

    heartbeat = QTimer()
    heartbeat.timeout.connect(lambda: status(heartbeat=True, frames=state['frames'], audio_bytes=state['audio_bytes'], peak_memory=job[1]() if job else None))
    heartbeat.start(500)
    timer = QTimer()
    timer.timeout.connect(pump)
    timer.start(10)
    status(ready=True, memory_limit=1024 * 1024 * 1024)
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
