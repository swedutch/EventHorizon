import json
import sqlite3
from pathlib import Path


class Catalog:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
          CREATE TABLE IF NOT EXISTS media(identity TEXT PRIMARY KEY, root TEXT, path TEXT,
            stamp REAL, signature TEXT, metadata TEXT);
          CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, state TEXT, manifest TEXT);
        ''')

    def get(self, key, default=None):
        row = self.db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (key, json.dumps(value)))

    def journal(self, ident, state, manifest):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO operations VALUES (?,?,?)',
                            (ident, state, json.dumps(manifest)))

    def operations(self):
        return [(i, s, json.loads(m)) for i, s, m in self.db.execute(
            'SELECT id,state,manifest FROM operations ORDER BY rowid')]

    def close(self):
        self.db.close()
