"""Copy-first batch transactions. Never clean a source before the entire batch verifies."""
import ctypes
import hashlib
import os
import re
import shutil
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path


def shared_read(path):
    if os.name != 'nt':
        return open(path, 'rb')
    import msvcrt
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    handle = k.CreateFileW(str(path), 0x80000000, 7, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), 'rb')


def digest(path):
    h = hashlib.sha256()
    with shared_read(path) as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def signature(path):
    s = Path(path).stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]


def safe_path(root, value):
    root = Path(root).absolute()
    p = Path(value).absolute()
    if not p.is_relative_to(root) or p == root or '..' in p.parts:
        raise ValueError(f'Path is outside selected root: {p}')
    for component in p.relative_to(root).parts:
        if re.search(r'[<>:"|?*\x00-\x1f]', component) or component.endswith((' ', '.')):
            raise ValueError('Unsafe Windows path component')
        if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', component, re.I):
            raise ValueError('Reserved Windows path component')
    for part in [root, *p.parents, p]:
        if part == root or part.is_relative_to(root):
            if part.is_symlink() or part.is_junction():
                raise ValueError(f'Links and junctions are not permitted: {part}')
    if not p.resolve().is_relative_to(root.resolve()):
        raise ValueError('Resolved path escapes root')
    return p


def publish(temporary, destination):
    """Publish the verified temporary copy without replacing an existing filename."""
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    kernel.MoveFileExW.restype = wintypes.BOOL
    # WRITE_THROUGH; deliberately omit REPLACE_EXISTING and COPY_ALLOWED.
    if not kernel.MoveFileExW(str(temporary), str(destination), 8):
        raise ctypes.WinError(ctypes.get_last_error())


@contextmanager
def protected_directory(path):
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(path), 0x80, 3, None, 3, 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def protected_source(path):
    """Windows handle denies concurrent writes/renames and supports deleting THIS file."""
    if os.name != 'nt':
        raise RuntimeError('Verified source cleanup requires Windows handle locking.')
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    handle = k.CreateFileW(str(path), 0x80000000 | 0x10000, 1, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())

    def remove():
        flag = wintypes.BOOL(1)
        if not k.SetFileInformationByHandle(handle, 4, ctypes.byref(flag), ctypes.sizeof(flag)):
            raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield remove
    finally:
        k.CloseHandle(handle)


class TransferEngine:
    def __init__(self, root, catalog, fault=None, retain_sources=False, progress=None):
        configured_root = Path(root).absolute()
        if configured_root.is_symlink() or configured_root.is_junction():
            raise ValueError('Select a physical root directory, not a link or junction.')
        self.root = configured_root.resolve()
        self.catalog = catalog
        self.fault = fault or (lambda phase, manifest: None)
        self.retain_sources = retain_sources
        self.progress = progress or (lambda text: None)

    def report(self, text):
        # Presentation must never affect transaction safety or recovery.
        try:
            self.progress(text)
        except Exception:
            pass

    def transfer(self, pairs, kind='assignment', expected=None, undo_of=None):
        self.report('Checking transfer paths and available space…')
        ident = uuid.uuid4().hex
        manifest = {'root': str(self.root), 'kind': kind, 'files': [], 'retain_sources': self.retain_sources, 'undo_of': undo_of}
        sources, destinations = set(), set()
        for source, destination in pairs:
            src, dst = safe_path(self.root, source), safe_path(self.root, destination)
            sk, dk = str(src).casefold(), str(dst).casefold()
            if sk == dk or sk in sources or dk in destinations or dst.exists() or not src.is_file():
                raise ValueError(f'Identity, duplicate, missing source, or collision: {src} → {dst}')
            sources.add(sk)
            destinations.add(dk)
            manifest['files'].append({'source': str(src), 'destination': str(dst),
                'temporary': str(dst.parent / ('.eh-transfer-' + ident + '-' + str(len(sources)))),
                'signature': signature(src), 'hash': None, 'cleaned': False})
        if not sources or sources & destinations:
            raise ValueError('Empty or overlapping transfer')
        if sum(f['signature'][2] for f in manifest['files']) > shutil.disk_usage(self.root).free:
            raise OSError('Insufficient free space for complete verified batch')

        def state(phase):
            self.catalog.journal(ident, phase, manifest)
            self.fault(phase, manifest)
            labels = {'verified': 'All temporary copies verified. Publishing destinations…',
                      'finalizing': 'Verifying published destinations…',
                      'finalized': 'All destinations verified. Locking copies before source cleanup…',
                      'cleaning': 'Removing verified sources…', 'complete': 'Transfer complete.'}
            if phase in labels:
                self.report(labels[phase])

        state('planned')
        try:
            with ExitStack() as locks:
                # Protect directory boundaries against rename/junction substitution.
                directories = {self.root}
                for f in manifest['files']:
                    destination = safe_path(self.root, f['destination'])
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    for path in (Path(f['source']), destination):
                        directories.update(p for p in path.parents if p == self.root or p.is_relative_to(self.root))
                for directory in sorted(directories, key=lambda p: len(p.parts)):
                    if directory != self.root:
                        safe_path(self.root, directory)
                    locks.enter_context(protected_directory(directory))
                cleanup = []
                for number, f in enumerate(manifest['files'], 1):
                    src = safe_path(self.root, f['source'])
                    self.report(f"Hashing source {number}/{len(manifest['files'])}: {src.name}")
                    cleanup.append(locks.enter_context(protected_source(src)))
                    if signature(src) != f['signature']:
                        raise OSError('Source changed before lock')
                    f['hash'] = digest(src)
                    if expected and expected.get(str(src)) != f['hash']:
                        raise OSError('Source differs from the journal checksum; preserved')
                state('hashed')
                for number, f in enumerate(manifest['files'], 1):
                    dst = safe_path(self.root, f['destination'])
                    self.report(f"Copying and verifying {number}/{len(manifest['files'])}: {dst.name}")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    safe_path(self.root, dst)
                    with shared_read(f['source']) as source, open(f['temporary'], 'xb') as target:
                        shutil.copyfileobj(source, target, 1024 * 1024)
                        target.flush()
                        os.fsync(target.fileno())
                    shutil.copystat(f['source'], f['temporary'], follow_symlinks=False)
                    self.fault('copied_file', manifest)
                    if Path(f['temporary']).stat().st_size != f['signature'][2] or digest(f['temporary']) != f['hash']:
                        raise OSError('Destination checksum or size mismatch')
                    if signature(f['source']) != f['signature'] or digest(f['source']) != f['hash']:
                        raise OSError('Source changed during transfer')
                state('verified')
                for f in manifest['files']:
                    safe_path(self.root, f['destination'])
                    publish(f['temporary'], f['destination'])
                    state('finalizing')
                # Independently recheck all published files before source cleanup.
                for f in manifest['files']:
                    if digest(f['destination']) != f['hash']:
                        raise OSError('Published destination failed verification')
                state('finalized')
                if not self.retain_sources:
                    # Lock destination copies too, keeping verified bytes immutable through cleanup.
                    for f in manifest['files']:
                        locks.enter_context(protected_source(f['destination']))
                        if digest(f['destination']) != f['hash']:
                            raise OSError('Destination changed before cleanup')
                    for f, remove in zip(manifest['files'], cleanup):
                        safe_path(self.root, f['source'])
                        remove()
                        f['cleaned'] = True
                        state('cleaning')
            state('complete')
            return ident
        except Exception as exc:
            manifest['error'] = str(exc)
            self.catalog.journal(ident, 'attention', manifest)
            raise

    def undo(self):
        operations = self.catalog.operations()
        undone = {m.get('undo_of') for _, s, m in operations if s == 'complete'}
        for ident, state, manifest in reversed(operations):
            if state == 'complete' and manifest['kind'] != 'undo' and ident not in undone and manifest['root'] == str(self.root):
                if manifest.get('retain_sources'):
                    raise ValueError('Retained-source transactions require manual duplicate review.')
                pairs = [(f['destination'], f['source']) for f in manifest['files']]
                expected = {f['destination']: f['hash'] for f in manifest['files']}
                return self.transfer(pairs, 'undo', expected, undo_of=ident)
        raise ValueError('No completed operation is available to undo.')

    def recovery_report(self):
        reports = []
        for ident, state, manifest in self.catalog.operations():
            if state == 'complete' or manifest['root'] != str(self.root):
                continue
            lines = [f'{ident}: {state}', manifest.get('error', '')]
            for f in manifest['files']:
                for key in ('source', 'destination', 'temporary'):
                    p = safe_path(self.root, f[key])
                    try:
                        status = ('checksum matches' if f['hash'] and digest(p) == f['hash'] else 'UNVERIFIED') if p.is_file() else 'absent'
                    except OSError as exc:
                        status = str(exc)
                    lines.append(f'{key}: {p}\n  {status}')
            reports.append('\n'.join(lines))
        return reports
