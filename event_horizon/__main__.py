import argparse
import os
import sys
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from .viewer import Viewer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root')
    parser.add_argument('--state-dir', default=str(Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'EventHorizon'))
    parser.add_argument('--smoke-seconds', type=int, default=0)
    args = parser.parse_args()
    app = QApplication(sys.argv)
    window = Viewer(args.state_dir, args.root)
    window.showFullScreen()
    if args.smoke_seconds:
        QTimer.singleShot(args.smoke_seconds * 1000, window.close)
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
