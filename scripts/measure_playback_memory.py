#!/usr/bin/env python3
"""Measure one playback workload in a fresh Linux or macOS process, offline."""

import argparse
import asyncio
import resource
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from immich_frames.app import FrameApp
from immich_frames.models import FrameConfig


async def measure(image: Path, frames: int, paired: bool, rounds: int) -> None:
    async def request(method, path, **kwargs):
        if path == "/api/search/metadata":
            # Use portrait metadata so pair selection always exercises both tiles.
            return {
                "assets": {
                    "items": [
                        {
                            "id": str(i),
                            "width": 3000,
                            "height": 4000,
                            "localDateTime": "2025-03-01",
                        }
                        for i in range(200)
                    ]
                }
            }
        if kwargs.get("params", {}).get("size") != "fullsize":
            raise ValueError("The test photo must decode without preview fallback")
        return image.read_bytes()

    with tempfile.TemporaryDirectory() as folder:
        app = FrameApp({}, Path(folder))
        sessions = []
        for index in range(frames):
            key = str(index)
            app.storage.save_connection(key, key, "http://offline.invalid", "test")
            app._client_for(key)._request = request
            frame = FrameConfig(
                key, key, connection_id=key, mode="pairs" if paired else "single"
            )
            sessions.append(app._session_for(frame))
        try:
            start = time.monotonic()
            for turn in range(1, rounds + 1):
                slides = await asyncio.gather(
                    *(session.refresh() for session in sessions)
                )
                for slide in slides:
                    assert slide.generation == turn and not slide.using_cache
                    assert len(slide.photos) == (2 if paired else 1)
                if turn in (1, 20, rounds):
                    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    peak_mib = peak / (1024**2 if sys.platform == "darwin" else 1024)
                    retained = sum(
                        len(s.image) for session in sessions for s in session.history
                    )
                    print(
                        f"Refresh {turn} in {time.monotonic() - start:.2f}s, "
                        f"peak RSS {peak_mib:.1f} MiB, "
                        f"history JPEGs {retained / 1024**2:.2f} MiB across {frames} frame(s)"
                    )
        finally:
            await app.shutdown(None)
            app.storage.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "image", type=Path, help="Local source photo used for every tile"
    )
    parser.add_argument("--frames", type=int, default=1)
    parser.add_argument("--paired", action="store_true")
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args()
    if args.frames < 1 or args.rounds < 1:
        parser.error("frames and rounds must be positive")
    asyncio.run(measure(args.image, args.frames, args.paired, args.rounds))
