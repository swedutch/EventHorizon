import shutil
from pathlib import Path
from functools import lru_cache


@lru_cache(maxsize=1)
def exiftool():
    installed = shutil.which('exiftool')
    if installed:
        return installed
    folder = Path(__file__).resolve().parents[1] / 'tools' / 'exiftool'
    matches = list(folder.glob('**/exiftool.exe'))
    return str(matches[0]) if matches else None


def ffmpeg():
    executable = shutil.which('ffmpeg')
    if executable:
        return executable
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


def enable_heif():
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except ImportError:
        pass
