"""Bounded local diagnostics for unexpected exits and unresponsive UI threads."""
import faulthandler
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import threading
import time
from PySide6.QtCore import QTimer


def install_diagnostics(state_dir):
    directory = Path(state_dir) / 'logs'
    directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(directory / 'application.log', maxBytes=1024 * 1024, backupCount=2, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger = logging.getLogger('event_horizon')
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    crash_path = directory / 'python-stacks.log'
    if crash_path.exists() and crash_path.stat().st_size > 2 * 1024 * 1024:
        crash_path.replace(directory / 'python-stacks.previous.log')
    crash_file = crash_path.open('a', encoding='utf-8')
    faulthandler.enable(file=crash_file)
    previous_hook = sys.excepthook
    def exception_hook(kind, value, traceback):
        logger.error('Unhandled exception', exc_info=(kind, value, traceback))
    sys.excepthook = exception_hook
    last_tick = [time.monotonic()]
    stopped = threading.Event()
    timer = QTimer()
    timer.timeout.connect(lambda: last_tick.__setitem__(0, time.monotonic()))
    timer.start(1000)
    def watch():
        reported = False
        while not stopped.wait(2):
            stalled = time.monotonic() - last_tick[0] > 10
            if stalled and not reported:
                logger.warning('UI heartbeat absent for 10 seconds; writing thread stacks')
                faulthandler.dump_traceback(file=crash_file, all_threads=True)
                crash_file.flush()
            reported = stalled
    thread = threading.Thread(target=watch, daemon=True, name='ui-diagnostics')
    thread.start()
    logger.info('Application started')
    def close():
        stopped.set()
        thread.join(timeout=1)
        timer.stop()
        faulthandler.disable()
        crash_file.close()
        sys.excepthook = previous_hook
        logger.info('Application closed')
        logger.removeHandler(handler)
        handler.close()
    return close
