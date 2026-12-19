import hashlib
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from cursor import InvalidInput, pack_cursor, unpack_cursor
from delivery import Outbox, retry_delay


class TestWorkflows(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.queue = Outbox(self.db)

    def test_query_scope_and_bounds(self):
        data = dict(v=1, q=hashlib.sha256(b"test").hexdigest(), id=5, rate=0, peer=42)
        encoded = pack_cursor(data)
        self.assertEqual(unpack_cursor(encoded, "test"), data)
        with self.assertRaises(InvalidInput):
            unpack_cursor(encoded, "other")
        for item in [dict(id=True), dict(v=True), dict(peer=0), dict(rate=-1)]:
            with self.assertRaises(InvalidInput):
                unpack_cursor(pack_cursor({**data, **item}), "test")

    def test_lease_expiry_does_not_resend(self):
        self.queue.enqueue("a", 0, 1000)
        self.queue.enqueue("a", 1, 999)
        self.assertEqual(self.queue.claim(2), [(1, "a")])
        self.assertEqual(self.queue.claim(62), [])
        self.assertFalse(self.queue.confirm(1))
        self.assertEqual(self.db.execute("SELECT state FROM jobs").fetchone(), ("ambiguous",))

    def test_expiry_and_acknowledgement(self):
        self.queue.enqueue("old", 0, 2)
        self.queue.enqueue("new", 3, 5)
        self.assertEqual(self.queue.claim(2), [])
        self.assertEqual(self.queue.claim(3), [(2, "new")])
        self.assertTrue(self.queue.confirm(2))
        self.assertFalse(self.queue.confirm(2))

    def test_two_independent_connections(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "queue.sqlite"
            with closing(sqlite3.connect(path)) as db:
                Outbox(db).enqueue("one", 0, 100)

            def worker(_):
                with closing(sqlite3.connect(path)) as db:
                    return Outbox(db).claim(1)

            with ThreadPoolExecutor(max_workers=2) as pool:
                rows = [row for batch in pool.map(worker, range(2)) for row in batch]
            self.assertEqual(rows, [(1, "one")])

    def test_retry_honours_server_delay(self):
        self.assertEqual(retry_delay(0), 4)
        self.assertEqual(retry_delay(20), 3600)
        self.assertEqual(retry_delay(2, 5000), 5000)
