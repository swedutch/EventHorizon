"""Per-user Explorer integration; no elevation or file-association changes."""
import argparse
from pathlib import Path
import subprocess


VERB = 'EventHorizon.Open'


def folder_for_path(value):
    path = Path(value).resolve(strict=True)
    if path.is_file():
        return path.parent
    if path.is_dir():
        return path
    raise ValueError('Choose an existing file or folder.')


def menu_entries(project):
    project = Path(project).resolve()
    interpreter = project / '.venv' / 'Scripts' / 'pythonw.exe'
    launcher = project / 'scripts' / 'explorer_launch.py'
    if not interpreter.is_file() or not launcher.is_file():
        raise FileNotFoundError('Run Setup.cmd before installing the right-click menu.')
    prefix = subprocess.list2cmdline([str(interpreter), str(launcher), '--open-path'])
    # Append \. to directory arguments so drive roots cannot end in a backslash
    # immediately before a closing quote in the Windows command line.
    return [(fr'Software\Classes\{kind}\shell\{VERB}',
             f'{prefix} "{argument}"', str(interpreter))
            for kind, argument in [('Directory', '%1\\.'),
                                   ('Directory\\Background', '%V\\.'),
                                   ('Drive', '%1\\.'), ('*', '%1')]]


def install(project):
    import winreg
    entries = menu_entries(project)
    for path, command, icon in entries:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            winreg.SetValueEx(key, '', 0, winreg.REG_SZ, 'Open in Event Horizon')
            winreg.SetValueEx(key, 'Icon', 0, winreg.REG_SZ, f'"{icon}",0')
            if r'\Directory\Background\shell' in path:
                # A background menu has no selected item. Single hides this verb.
                # Delete the old value as well when upgrading an existing install.
                try:
                    winreg.DeleteValue(key, 'MultiSelectModel')
                except FileNotFoundError:
                    pass
            else:
                winreg.SetValueEx(key, 'MultiSelectModel', 0, winreg.REG_SZ, 'Single')
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path + r'\command') as key:
            winreg.SetValueEx(key, '', 0, winreg.REG_SZ, command)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path + r'\command') as key:
            if winreg.QueryValueEx(key, '')[0] != command:
                raise RuntimeError('Explorer command registration did not verify.')
    notify_shell()


def uninstall():
    import winreg
    for kind in ('Directory', r'Directory\Background', 'Drive', '*'):
        path = fr'Software\Classes\{kind}\shell\{VERB}'
        for target in (path + r'\command', path):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, target)
            except FileNotFoundError:
                pass
    notify_shell()


def notify_shell():
    import ctypes
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--install', action='store_true')
    actions.add_argument('--uninstall', action='store_true')
    args = parser.parse_args()
    if args.install:
        install(Path(__file__).resolve().parents[1])
        print('Installed Open in Event Horizon for this Windows user.')
        print('On Windows 11, look under Show more options if needed.')
    else:
        uninstall()
        print('Removed the Event Horizon right-click menu entries.')


if __name__ == '__main__':
    main()
