"""Optional project-local ExifTool installation from the official distribution."""
import hashlib
import io
import shutil
import urllib.request
import zipfile
from pathlib import Path

VERSION = '13.64'
URL = f'https://sourceforge.net/projects/exiftool/files/exiftool-{VERSION}_64.zip/download'
target = Path(__file__).resolve().parents[1] / 'tools' / 'exiftool'
if list(target.glob('**/exiftool.exe')):
    print('Project-local ExifTool is already installed.')
else:
    request = urllib.request.Request(URL, headers={'User-Agent': 'EventHorizon-Setup/0.1'})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(32 * 1024 * 1024)
    archive = zipfile.ZipFile(io.BytesIO(data))
    target.mkdir(parents=True, exist_ok=True)
    for entry in archive.infolist():
        destination = (target / entry.filename).resolve()
        if not destination.is_relative_to(target.resolve()):
            raise ValueError('Unsafe archive member')
        if entry.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, destination.open('xb') as output:
                shutil.copyfileobj(source, output)
    for executable in target.glob('**/exiftool(-k).exe'):
        executable.rename(executable.with_name('exiftool.exe'))
    (target / 'download-sha256.txt').write_text(hashlib.sha256(data).hexdigest() + '\n' + URL + '\n')
    print('Installed ExifTool in', target)
