"""Fetch public NWDP station snapshots. No matching to forecast points or alert decisions."""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from app.services.auth_service import is_demo_mode

CACHE = Path("data/gauge_cache")
LEVEL = "River Water Level Telemetry Hourly (meter)"
# Public CSV resources linked from the respective NWDP catalogue pages.
FEEDS = {
    "cwc": ("CWC", "https://nwdp.nwic.gov.in/dataset/68600163-c5a0-4327-aa1a-fa7157b86cce/resource/1e23cbb8-c1ce-4434-a635-8231535305f3/download/rwl_tel_hr_cwc_003_2026_2030.csv"),
    "bihar": ("Bihar", "https://nwdp.nwic.gov.in/dataset/a9f05d4d-aa2e-4671-baff-b461760ec89e/resource/a169bbc1-0b1b-4c90-beaa-18948460407c/download/rwl_tel_hr_bihar_999_2026_2030.csv"),
    "wb": ("West Bengal-Surface Water (Bengal-SW)", "https://nwdp.nwic.gov.in/dataset/e5ccd0c1-eec5-44ad-85e6-5482f643577c/resource/8f85a8d1-4fe7-454b-8350-0578f23ff71c/download/rwl_tel_hr_west_bengal-surface_water_bengal-sw_003_2026_2030.csv"),
}
LIMIT = 64 * 1024 * 1024


def parse_csv(content: bytes, agency: str) -> dict[str, Any]:
    rows = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    required = {"Station", "Agency", "Latitude", "Longitude", "District", "State", "Data Acquisition Time", LEVEL}
    if not required.issubset(rows.fieldnames or []):
        raise ValueError("Unexpected NWDP schema")
    latest: dict[tuple, dict[str, Any]] = {}
    skipped = 0
    for row in rows:
        if row["Agency"] != agency:
            raise ValueError("Unexpected data producer")
        try:
            name = row["Station"].strip()
            lat, lon = float(row["Latitude"]), float(row["Longitude"])
            stamp = datetime.strptime(row["Data Acquisition Time"], "%d-%m-%Y %H:%M").isoformat(timespec="minutes")
            if not name or not (17 <= lat <= 31 and 79 <= lon <= 95):
                raise ValueError
        except (TypeError, AttributeError, ValueError):
            skipped += 1
            continue
        key = (name, lat, lon)
        previous = latest.get(key)
        if previous and previous["time"] > stamp:
            continue
        try:
            value = float(row[LEVEL])
            if not math.isfinite(value):
                raise ValueError
        except (TypeError, ValueError):
            value = None
        if previous and previous["time"] == stamp:
            if previous["stage_m"] != value:
                previous.update(stage_m=None, quality="conflicting or missing samples")
            continue
        latest[key] = {
            "station": name, "lat": lat, "lon": lon, "district": row["District"], "state": row["State"],
            "river": row.get("River") or "-", "time": stamp, "stage_m": value,
            "quality": "raw, unchecked" if value is not None else "missing sample",
        }
    if not latest:
        raise ValueError("No stations in regional extent")
    return {"stations": list(latest.values()), "skipped": skipped, "sha256": hashlib.sha256(content).hexdigest()}


def download(url: str) -> bytes:
    with requests.get(url, stream=True, timeout=(5, 30), allow_redirects=False) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Expected a direct CSV response")
        buf = bytearray()
        for part in response.iter_content(65536):
            if len(buf) + len(part) > LIMIT:
                raise ValueError("NWDP file exceeds size limit")
            buf.extend(part)
        return bytes(buf)


def refresh(feed: str, folder: Path = CACHE) -> int:
    if is_demo_mode():
        raise ValueError("Network refresh disabled in the offline demo")
    agency, url = FEEDS[feed]
    data = parse_csv(download(url), agency)
    data.update(fetched_at=datetime.now(timezone.utc).isoformat(), agency=agency, url=url)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", delete=False, dir=folder) as tmp:
        json.dump(data, tmp, allow_nan=False)
    os.replace(tmp.name, folder / (feed + ".json"))
    return len(data["stations"])


def snapshots(folder: Path = CACHE) -> dict[str, Any]:
    results = {}
    for key, (agency, url) in FEEDS.items():
        try:
            data = json.loads((folder / (key + ".json")).read_text(encoding="utf8"))
            if data["agency"] != agency or data["url"] != url:
                raise ValueError
            results[key] = data
        except (OSError, ValueError, KeyError):
            results[key] = {"agency": agency, "url": url, "stations": [], "fetched_at": None}
    return {"feeds": results, "mode": "archive", "used_for_alerts": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", choices=FEEDS)
    args = parser.parse_args()
    failed = False
    for key in [args.feed] if args.feed else FEEDS:
        try:
            print(key, refresh(key), "regional stations")
        except (ValueError, OSError, csv.Error) as exc:
            failed = True
            print(key, "refresh failed, previous archive retained:", exc)
    raise SystemExit(int(failed))
