import json
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path


class Store:
    """One transactional aggregate for a deliberately single-process booth controller.

    BEGIN IMMEDIATE also protects atomic redemption if another process opens the database.
    Live jobs/invitation rendering belong to one controller process, never multiple web workers.
    """

    def __init__(self, path: Path, initial: dict):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = path
        self.lock = threading.RLock()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO state VALUES (1, ?)", (json.dumps(initial),))
        path.chmod(0o600)

    @contextmanager
    def transaction(self):
        with self.lock, closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = json.loads(db.execute("SELECT body FROM state WHERE id=1").fetchone()[0])
            yield value
            db.execute("UPDATE state SET body=? WHERE id=1", (json.dumps(value),))

    def read(self):
        with self.lock, closing(sqlite3.connect(self.path, timeout=5)) as db:
            return json.loads(db.execute("SELECT body FROM state WHERE id=1").fetchone()[0])
