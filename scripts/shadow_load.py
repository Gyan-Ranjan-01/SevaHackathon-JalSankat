"""Synthetic local queue benchmark only. No app DB, network, or provider."""
import sqlite3
import tempfile
import time
from pathlib import Path

from app.services.outbox import SCHEMA, enqueue


def benchmark(count: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        con = sqlite3.connect(Path(tmp) / "queue.db")
        try:
            con.execute(SCHEMA)
            start = time.perf_counter()
            with con:
                enqueue(con, (f"fixture-{i:09d}" for i in range(count)))
            elapsed = time.perf_counter() - start
            total = con.execute("SELECT count(*) FROM shadow_outbox").fetchone()[0]
            assert total == count
            print(f"{total} committed synthetic keys in {elapsed:.2f} seconds ({total/elapsed:.0f} keys/s)")
        finally:
            con.close()


if __name__ == "__main__":
    benchmark(1_000_000)
