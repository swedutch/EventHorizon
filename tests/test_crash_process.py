"""Abrupt process exit tests bypass Python finally blocks and close the SQLite client."""
import os
import subprocess
import sys
from pathlib import Path
import pytest
from event_horizon.catalog import Catalog
from event_horizon.transfers import TransferEngine, digest


@pytest.mark.parametrize('phase', ['planned', 'hashed', 'verified', 'finalizing', 'finalized', 'cleaning'])
def test_abrupt_process_exit_and_reopened_journal(tmp_path, phase):
    root = tmp_path / 'synthetic'
    root.mkdir()
    source = root / 'source.jpg'
    source.write_bytes(b'synthetic media' * 1024)
    expected = digest(source)
    database = tmp_path / 'journal.sqlite'
    script = '''
import os, sys
from pathlib import Path
from event_horizon.catalog import Catalog
from event_horizon.transfers import TransferEngine
root, database, phase = sys.argv[1:]
root = Path(root)
def fault(state, manifest):
    if state == phase:
        os._exit(77)
TransferEngine(root, Catalog(database), fault=fault).transfer([(root / 'source.jpg', root / '2026 Event' / 'source.jpg')])
'''
    result = subprocess.run([sys.executable, '-c', script, str(root), str(database), phase], timeout=30,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 77
    destination = root / '2026 Event' / 'source.jpg'
    assert (source.exists() and digest(source) == expected) or (destination.exists() and digest(destination) == expected)
    catalog = Catalog(database)
    try:
        assert TransferEngine(root, catalog).recovery_report()
    finally:
        catalog.close()
