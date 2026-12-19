"""Reduced SQLite outbox from the tutoring workflow, with an injected clock."""
import sqlite3
from contextlib import contextmanager


class Outbox:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY, event TEXT NOT NULL UNIQUE,
                due INTEGER NOT NULL, expires INTEGER NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending', lease_until INTEGER,
                CHECK (due < expires)
            )
        """)

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def enqueue(self, event: str, due: int, expires: int):
        with self._transaction():
            self.db.execute("""
                INSERT INTO jobs (event, due, expires) VALUES (?, ?, ?)
                ON CONFLICT (event) DO NOTHING
            """, (event, due, expires))

    def claim(self, now: int, limit: int = 20):
        with self._transaction():
            # A worker could have sent a message before losing its connection.
            self.db.execute("""
                UPDATE jobs SET state='ambiguous'
                WHERE state='sending' AND lease_until<=?
            """, (now,))
            self.db.execute("""
                UPDATE jobs SET state='expired'
                WHERE state='pending' AND expires<=?
            """, (now,))
            rows = self.db.execute("""
                SELECT id, event FROM jobs WHERE state='pending' AND due<=?
                ORDER BY due, id LIMIT ?
            """, (now, max(0, min(100, limit)))).fetchall()
            self.db.executemany("""
                UPDATE jobs SET state='sending', lease_until=? WHERE id=?
            """, ((now + 60, key) for key, _ in rows))
            return rows

    def confirm(self, key: int):
        with self._transaction():
            return self.db.execute("""
                UPDATE jobs SET state='sent' WHERE id=? AND state='sending'
            """, (key,)).rowcount == 1


def retry_delay(attempts: int, retry_after: int = 0) -> int:
    """Backoff for a known rejection only, adapted from the Mini App bot."""
    if attempts < 0 or retry_after < 0:
        raise ValueError("Negative retry data")
    return max(min(3600, 2 ** (min(attempts, 10) + 2)), retry_after)
