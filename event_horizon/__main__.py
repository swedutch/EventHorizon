import argparse
import os
import sys
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from .viewer import Viewer
from .diagnostics import install_diagnostics


def main():
    parser = argparse.ArgumentParser()
    roots = parser.add_mutually_exclusive_group()
    roots.add_argument('--root')
    roots.add_argument('--open-path', help='Open a folder, or the containing folder of a file')
    parser.add_argument('--state-dir', default=str(Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'EventHorizon'))
    parser.add_argument('--smoke-seconds', type=int, default=0)
    args = parser.parse_args()
    if args.open_path:
        from .explorer import folder_for_path
        try:
            args.root = str(folder_for_path(args.open_path))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    app = QApplication(sys.argv)
    close_diagnostics = install_diagnostics(args.state_dir)
    window = Viewer(args.state_dir, args.root)
    window.showFullScreen()
    if args.smoke_seconds:
        QTimer.singleShot(args.smoke_seconds * 1000, window.close)
    try:
        return app.exec()
    finally:
        close_diagnostics()


if __name__ == '__main__':
    raise SystemExit(main())
