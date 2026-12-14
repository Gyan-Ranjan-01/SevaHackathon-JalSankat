"""
Observed Gauge / Discharge CSV Importer for JalSanket (Phase 1).
Supports CWC or state water department CSV uploads with documented unit conversion
(m3s / cumec / cusec / cfs -> m3/s), quality flag gating, and zero fabrication/interpolation of gaps.
"""

import csv
import io
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.db import Database

logger = logging.getLogger("jalsanket.observed")

CUSEC_TO_M3S = 0.028316846592
FT_TO_M = 0.3048
ALLOWED_QUALITY_FLAGS = {"good", "provisional", "verified", "ok"}


def convert_discharge_to_m3s(value: float, unit: str) -> float:
    norm = unit.strip().lower()
    if norm in ("m3s", "m3/s", "m³/s", "cumec", "cumecs", "cms"):
        return round(float(value), 4)
    if norm in ("cusec", "cusecs", "cfs", "ft3/s"):
        return round(float(value) * CUSEC_TO_M3S, 4)
    raise ValueError(f"Unsupported discharge unit '{unit}'. Allowed: m3s, cumec, cusec, cfs.")


def convert_stage_to_m(value: float, unit: str) -> float:
    norm = unit.strip().lower()
    if norm in ("m", "meter", "meters", "metre", "metres"):
        return round(float(value), 4)
    if norm in ("cm", "centimeter", "centimetres"):
        return round(float(value) / 100.0, 4)
    if norm in ("ft", "feet", "foot"):
        return round(float(value) * FT_TO_M, 4)
    raise ValueError(f"Unsupported stage unit '{unit}'. Allowed: m, cm, ft.")


class ObservedService:
    """Imports and serves quality-checked CWC/state gauge observations."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db

    def _get_db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    def import_csv(
        self,
        csv_text: str,
        valid_stations: Set[str],
        default_source: str = "CWC/State CSV Upload",
    ) -> Dict[str, Any]:
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        required = {"date", "station_id"}
        if not reader.fieldnames or not required.issubset({f.strip().lower() for f in reader.fieldnames}):
            raise ValueError("CSV must contain headers: date, station_id (plus discharge and/or stage_m).")

        imported = 0
        skipped_quality = 0
        skipped_invalid = 0
        now_utc = datetime.now(timezone.utc).isoformat()
        db = self._get_db()

        with db.connect() as conn:
            for raw_row in reader:
                row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items()}
                st_id = row.get("station_id", "")
                dt_str = row.get("date", "")
                if st_id not in valid_stations or len(dt_str) != 10:
                    skipped_invalid += 1
                    continue

                qflag = (row.get("quality_flag") or "good").lower()
                if qflag not in ALLOWED_QUALITY_FLAGS:
                    skipped_quality += 1
                    continue

                raw_q = row.get("discharge_val") or row.get("discharge_m3s") or row.get("discharge")
                q_unit = row.get("discharge_unit") or "m3s"
                raw_stage = row.get("stage_val") or row.get("stage_m")
                stage_unit = row.get("stage_unit") or "m"
                src = row.get("source") or default_source

                q_m3s: Optional[float] = None
                orig_val: Optional[float] = None
                if raw_q:
                    try:
                        orig_val = float(raw_q)
                        q_m3s = convert_discharge_to_m3s(orig_val, q_unit)
                    except (ValueError, TypeError):
                        skipped_invalid += 1
                        continue

                stage_m: Optional[float] = None
                if raw_stage:
                    try:
                        stage_m = convert_stage_to_m(float(raw_stage), stage_unit)
                    except (ValueError, TypeError):
                        skipped_invalid += 1
                        continue

                if q_m3s is None and stage_m is None:
                    skipped_invalid += 1
                    continue

                conn.execute(
                    """
                    INSERT OR REPLACE INTO observed_readings
                    (station_id, date, discharge_m3s, stage_m, original_value, original_unit, quality_flag, source, imported_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (st_id, dt_str, q_m3s, stage_m, orig_val, q_unit if raw_q else stage_unit, qflag, src, now_utc),
                )
                imported += 1

        return {
            "imported": imported,
            "skipped_quality_flag": skipped_quality,
            "skipped_invalid_or_unknown": skipped_invalid,
        }

    def list_readings(self, station_id: str, limit: int = 200) -> List[Dict[str, Any]]:
        db = self._get_db()
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT station_id, date, discharge_m3s, stage_m, original_value, original_unit, quality_flag, source, imported_at
                FROM observed_readings
                WHERE station_id = ?
                ORDER BY date DESC
                LIMIT ?
                """,
                (station_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def load_directory_into_db(self, observed_dir: Path, valid_stations: Set[str]) -> Dict[str, Any]:
        """Scan data/observed/*.csv and import all valid observed files without gap interpolation."""
        if not observed_dir.exists():
            return {"status": "skipped", "reason": f"Directory {observed_dir} not found.", "files": 0}
        csv_files = sorted(observed_dir.glob("*.csv"))
        if not csv_files:
            return {"status": "skipped", "reason": f"No observed CSV files found in {observed_dir}.", "files": 0}

        totals = {"files": len(csv_files), "imported": 0, "skipped_quality_flag": 0, "skipped_invalid_or_unknown": 0}
        for p in csv_files:
            res = self.import_csv(p.read_text(encoding="utf-8"), valid_stations=valid_stations, default_source=p.name)
            totals["imported"] += res["imported"]
            totals["skipped_quality_flag"] += res["skipped_quality_flag"]
            totals["skipped_invalid_or_unknown"] += res["skipped_invalid_or_unknown"]
        return {"status": "imported", **totals}
