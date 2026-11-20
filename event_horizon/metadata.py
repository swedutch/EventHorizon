import json
import re
import shutil
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo
from PIL import Image, ExifTags
from .dependencies import enable_heif, exiftool

enable_heif()

VIDEO = {'.mp4', '.mov', '.m4v', '.avi', '.mkv', '.mts', '.webm'}
MEDIA = VIDEO | {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.cr3', '.cr2', '.nef', '.arw', '.tif', '.tiff', '.webp', '.bmp'}
EVENT = re.compile(r'^\d{4}(?:-\d{2}-\d{2}(?: to (?:\d{4}-)?\d{2}-\d{2})?)? .+')


def extract_batch(paths):
    exe = exiftool()
    if not exe:
        return {}
    try:
        values = json.loads(subprocess.check_output([exe, '-j', '-n', '-fast2', *map(str, paths)],
            timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)))
        from pathlib import Path
        return {str(Path(value['SourceFile']).resolve()): value for value in values}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def capture(path, timezone, extracted=None):
    zone = ZoneInfo(timezone)
    raw = extracted or {}
    exe = exiftool()
    if exe and extracted is None:
        try:
            raw = json.loads(subprocess.check_output([exe, '-j', '-n', str(path)],
                  timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)))[0]
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if not raw and path.suffix.lower() not in VIDEO:
        try:
            with Image.open(path) as im:
                exif = im.getexif()
                raw = {ExifTags.TAGS.get(k, str(k)): str(v) for k, v in exif.items()}
                raw.update({ExifTags.TAGS.get(k, str(k)): str(v) for k, v in exif.get_ifd(34665).items()})
        except Exception:
            pass
    for key in ('SubSecDateTimeOriginal', 'DateTimeOriginal', 'CreationDate', 'CreateDate', 'DateTime'):
        value = str(raw.get(key, ''))
        if not value:
            continue
        try:
            value = re.sub(r'^(\d{4}):(\d{2}):(\d{2})', r'\1-\2-\3', value)
            dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
            offset = raw.get('OffsetTimeOriginal')
            if dt.tzinfo is None and offset:
                dt = datetime.fromisoformat(dt.isoformat() + str(offset))
            aware = dt.tzinfo is not None
            quicktime = key == 'CreateDate' and str(raw.get('FileType', '')).upper() in {'MP4', 'MOV', 'M4V'}
            assumed_zone = ZoneInfo('UTC') if quicktime else zone
            result = (dt if aware else dt.replace(tzinfo=assumed_zone)).timestamp()
            return result, {
                'raw': raw, 'source': key, 'confidence': 'high' if aware else 'medium',
                'timezone': 'explicit' if aware else str(assumed_zone), 'offset_seconds': 0,
                'assumption': 'QuickTime container time interpreted as UTC; some cameras violate this convention' if quicktime else 'local camera time' if not aware else ''}
        except ValueError:
            pass
    match = re.search(r'(20\d{6})[_-]?(\d{6})?', path.stem)
    if match:
        try:
            dt = datetime.strptime(match[1] + (match[2] or '000000'), '%Y%m%d%H%M%S')
            # Pixel PXL filenames encode UTC; ordinary camera filenames are local.
            tz = ZoneInfo('UTC') if path.name.startswith('PXL_') else zone
            return dt.replace(tzinfo=tz).timestamp(), {'raw': raw, 'source': 'filename', 'confidence': 'medium', 'timezone': str(tz)}
        except ValueError:
            pass
    match = re.search(r'(?<!\d)(1\d{12})(?!\d)', path.stem)
    if match:
        return int(match[1]) / 1000, {'raw': raw, 'source': 'unix milliseconds', 'confidence': 'medium', 'timezone': 'UTC'}
    return path.stat().st_mtime, {'raw': raw, 'source': 'filesystem modified', 'confidence': 'low', 'timezone': timezone}


def event_name(first, last, description, timezone):
    a, b = sorted([datetime.fromtimestamp(first, ZoneInfo(timezone)), datetime.fromtimestamp(last, ZoneInfo(timezone))])
    description = description.strip()
    if not description or re.search(r'[<>:"/\\|?*\x00-\x1f]', description) or description.endswith(('.', ' ')):
        raise ValueError('Enter a description without Windows path punctuation.')
    prefix = a.strftime('%Y-%m-%d')
    if a.date() != b.date():
        prefix += ' to ' + b.strftime('%m-%d' if a.year == b.year else '%Y-%m-%d')
    return prefix + ' ' + description
