"""Concurrent in-process dashboard HTML requests. No sockets, assets, providers or external load."""
import asyncio
import logging
import os
import tempfile
import time
from pathlib import Path

import httpx


async def benchmark(count: int) -> None:
    from app.main import app

    logging.disable(logging.INFO)
    start_gate = asyncio.Event()
    in_flight = asyncio.Semaphore(128)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
        async def reader() -> float:
            await start_gate.wait()
            async with in_flight, client.stream("GET", "/") as result:
                result.raise_for_status()
                size = sum([len(block) async for block in result.aiter_bytes()])
                if size != expected:
                    raise RuntimeError("Incomplete response")
            return time.perf_counter() - start

        expected = Path("web/index.html").stat().st_size
        tasks = [asyncio.create_task(reader()) for _ in range(count)]
        await asyncio.sleep(0)
        start = time.perf_counter()
        start_gate.set()
        elapsed = sorted(await asyncio.gather(*tasks))
        print(f"Dashboard HTML only: {len(elapsed)} completed in {elapsed[-1]:.2f}s, p95 {elapsed[int(.95*count)-1]:.2f}s")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(JALSANKET_DB_PATH=str(Path(tmp) / "bench.db"), JALSANKET_ISOLATED_DEMO="1",
                          PYTHON_DOTENV_DISABLED="1", JALSANKET_DEMO_MODE="true")
        asyncio.run(benchmark(10000))
