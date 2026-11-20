"""Reproducible 10,000-file catalog benchmark; always uses a disposable root."""
import io
import json
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from event_horizon.catalog import Catalog
from event_horizon.indexer import Indexer

with tempfile.TemporaryDirectory(prefix='event-horizon-benchmark-') as directory:
    root = Path(directory) / 'synthetic 10000'
    root.mkdir()
    buffer = io.BytesIO()
    Image.new('RGB', (32, 24), 'navy').save(buffer, format='JPEG')
    for n in range(10000):
        folder = root / f'Camera {n % 5}'
        folder.mkdir(exist_ok=True)
        (folder / f'frame-{n:05}.jpg').write_bytes(buffer.getvalue())
    catalog = Catalog(Path(directory) / 'state.sqlite')
    indexer = Indexer(root, catalog)
    indexer.scan()
    time.sleep(1.1)
    started = time.perf_counter()
    items = indexer.scan()
    cold = time.perf_counter() - started
    started = time.perf_counter()
    repeated = indexer.scan()
    warm = time.perf_counter() - started
    assert len(items) == len(repeated) == 10000
    catalog.close()
    print(json.dumps({'files': len(items), 'cold_index_seconds': cold, 'warm_reconciliation_seconds': warm}, indent=2))
