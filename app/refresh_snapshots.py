"""
Daily Freshness & Static Snapshot Fallback Generator for JalSanket.
Fetches current live forecasts across all 4 basins, persists daily SQLite snapshots,
and writes web/data/fallback_snapshot.json so the PWA / Vercel frontend always has
a labelled non-blank fallback while the free-tier backend wakes up or offline.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from app.services.forecast_service import ForecastService
from app.services.open_meteo_client import OpenMeteoClient
from app.services.snapshot_service import SnapshotService
from app.services.station_service import StationService
from app.services.verification_service import VerificationService
from app.services.policy_service import PolicyService

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.refresh")


def refresh_all(out_path: Path = Path("web/data/fallback_snapshot.json")) -> Path:
    st_svc = StationService()
    client = OpenMeteoClient()
    fc_svc = ForecastService(station_service=st_svc, client=client)
    snap_svc = SnapshotService()

    bundle: Dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "stations": st_svc.list_stations(),
        "live": {},
    }
    for st in bundle["stations"]:
        st_id = st["id"]
        try:
            live = fc_svc.get_live_forecast(st_id)
            snap_svc.record_snapshot(live)
            bundle["live"][st_id] = live
            logger.info("Refreshed live snapshot for %s (as_of=%s)", st_id, live.get("data_as_of"))
        except Exception as exc:
            logger.warning("Failed to refresh %s: %s", st_id, exc)

    logger.info("Verification %s", VerificationService().score_due_snapshots())
    logger.info("Approval maintenance %s", PolicyService().run_maintenance())
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Saved static fallback bundle to %s", out_path)
    return out_path


if __name__ == "__main__":
    refresh_all()
