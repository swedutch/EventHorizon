import hashlib
import io
import shutil
import subprocess
import threading
from collections import OrderedDict
from pathlib import Path
from PIL import Image, ImageOps
from PySide6.QtGui import QImage
from .metadata import VIDEO
from .dependencies import ffmpeg, enable_heif, exiftool

enable_heif()


class ImageCache:
    def __init__(self, directory, budget=1024 * 1024 * 1024):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.budget = budget
        self.bytes = 0
        self.data = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            image = self.data.get(key)
            if image is not None:
                self.data.move_to_end(key)
            return image

    def put(self, key, image):
        size = image.sizeInBytes()
        with self.lock:
            if key in self.data:
                self.bytes -= self.data.pop(key).sizeInBytes()
            if size > self.budget:
                return
            self.data[key] = image
            self.bytes += size
            while self.bytes > self.budget:
                self.bytes -= self.data.popitem(last=False)[1].sizeInBytes()

    def decode(self, item, width, height):
        key = (item.identity, item.signature, width, height)
        image = self.get(key)
        if image is not None:
            return image
        path = Path(item.path)
        thumb = self.directory / (hashlib.sha256((item.identity + item.signature).encode()).hexdigest() + '.jpg')
        source = None
        if width <= 200 and height <= 130 and thumb.exists():
            image = QImage(str(thumb))
            if not image.isNull():
                self.put(key, image)
                return image
        if path.suffix.lower() in VIDEO:
            exe = ffmpeg()
            if not exe:
                return QImage()
            source = io.BytesIO(subprocess.check_output([exe, '-v', 'error', '-threads', '2', '-filter_threads', '1', '-i', str(path),
                '-frames:v', '1', '-vf', f'scale={width}:{height}:force_original_aspect_ratio=decrease',
                '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'], timeout=25,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)))
        try:
            im = Image.open(source or path)
        except Exception:
            exe = exiftool()
            if not exe:
                raise
            data = b''
            for tag in ('PreviewImage', 'JpgFromRaw', 'ThumbnailImage'):
                data = subprocess.check_output([exe, '-b', '-' + tag, str(path)], timeout=20,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                if data:
                    break
            im = Image.open(io.BytesIO(data))
        with im:
            im.draft('RGB', (width, height))
            im = ImageOps.exif_transpose(im)
            im.thumbnail((width, height), Image.Resampling.LANCZOS)
            im = im.convert('RGBA')
            image = QImage(im.tobytes(), im.width, im.height, im.width * 4, QImage.Format.Format_RGBA8888).copy()
            if not thumb.exists():
                small = im.convert('RGB')
                small.thumbnail((200, 130))
                try:
                    small.save(thumb, 'JPEG', quality=80)
                except OSError:
                    pass
        self.put(key, image)
        return image
