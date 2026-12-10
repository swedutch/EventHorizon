import ctypes
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from event_horizon.explorer import folder_for_path, menu_entries


def test_upgrade_removes_background_selection_requirement(monkeypatch):
    from contextlib import nullcontext
    import winreg
    from event_horizon import explorer
    background = r'Software\Classes\Directory\Background\shell\EventHorizon.Open'
    file = r'Software\Classes\*\shell\EventHorizon.Open'
    registry = {background: {'MultiSelectModel': 'Single'}, file: {}}
    def key(root, path):
        return nullcontext(registry.setdefault(path, {}))
    def delete(key, name):
        if name not in key:
            raise FileNotFoundError(name)
        del key[name]
    monkeypatch.setattr(explorer, 'menu_entries', lambda project: [
        (background, 'background command', 'icon'), (file, 'file command', 'icon')])
    monkeypatch.setattr(explorer, 'notify_shell', lambda: None)
    monkeypatch.setattr(winreg, 'CreateKey', key)
    monkeypatch.setattr(winreg, 'OpenKey', key)
    monkeypatch.setattr(winreg, 'SetValueEx', lambda key, name, reserved, kind, value: key.update({name: value}))
    monkeypatch.setattr(winreg, 'QueryValueEx', lambda key, name: (key[name], winreg.REG_SZ))
    monkeypatch.setattr(winreg, 'DeleteValue', delete)
    explorer.install('.')
    explorer.install('.')  # Reinstall also succeeds after the old value is gone.
    assert 'MultiSelectModel' not in registry[background]
    assert registry[file]['MultiSelectModel'] == 'Single'
    assert registry[background + r'\command'][''] == 'background command'


def test_file_and_folder_roots(tmp_path):
    folder = tmp_path / 'Photos & videos 日本'
    folder.mkdir()
    file = folder / 'a photo.jpg'
    file.write_bytes(b'test')
    assert folder_for_path(file) == folder
    assert folder_for_path(folder) == folder
    assert folder_for_path(str(folder) + '/.') == folder
    with pytest.raises(FileNotFoundError):
        folder_for_path(folder / 'missing.jpg')


def test_explorer_commands_quote_paths_and_drive_roots(tmp_path):
    project = tmp_path / 'App & tools 日本'
    python = project / '.venv' / 'Scripts' / 'pythonw.exe'
    python.parent.mkdir(parents=True)
    python.touch()
    script = project / 'scripts' / 'explorer_launch.py'
    script.parent.mkdir()
    script.touch()
    entries = menu_entries(project)
    assert len(entries) == 4
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    split.restype = ctypes.POINTER(ctypes.c_wchar_p)
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    for key, command, icon in entries:
        target = 'D:\\' if '\\*\\' not in key else 'D:\\Photos & videos 日本\\a photo.jpg'
        command = command.replace('%V', target).replace('%1', target)
        count = ctypes.c_int()
        argv = split(command, ctypes.byref(count))
        try:
            args = [argv[i] for i in range(count.value)]
        finally:
            free(argv)
        assert args[:3] == [str(python), str(script), '--open-path']
        assert len(args) == 4
        assert Path(args[3]) == Path(target)


def test_explorer_launcher_works_outside_project(tmp_path):
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'explorer_launch.py'
    result = subprocess.run([sys.executable, str(script), '--help'], cwd=tmp_path,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert '--open-path' in result.stdout


def test_file_launch_opens_containing_folder(tmp_path):
    from PIL import Image
    folder = tmp_path / 'Photos & videos 日本'
    folder.mkdir()
    photo = folder / '20260614_120000.jpg'
    Image.new('RGB', (32, 32), 'blue').save(photo)
    original = photo.read_bytes()
    state = tmp_path / 'state'
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'explorer_launch.py'
    result = subprocess.run([sys.executable, str(script), '--open-path', str(photo),
                             '--state-dir', str(state), '--smoke-seconds', '2'],
                            cwd=tmp_path, env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    with sqlite3.connect(state / 'catalog.sqlite') as db:
        saved = db.execute("SELECT value FROM settings WHERE key='last_root'").fetchone()
    assert Path(json.loads(saved[0])) == folder
    assert photo.read_bytes() == original
