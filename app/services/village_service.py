"""
LGD Village Registry Service for JalSanket (Phase 2).
Models villages using Local Government Directory (LGD) hierarchy fields:
lgd_code, state, district, block, gram_panchayat, village, optional coordinates,
and explicit operator-assigned checkpoint link (`link_type="assigned"`).
Never scrapes external sites; imports team-supplied LGD CSV exports cleanly.
"""

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.db import Database
from app.schemas import _reject_unsafe_markup_or_formula


class VillageRegistryService:
    """SQLite-backed LGD village registry with CSV importer."""

    def __init__(self, db: Optional[Database] = None, stations_path: Path = Path("data/stations.json")) -> None:
        self._db = db
        self.stations_path = stations_path
        self._ensure_starter_seeded()

    def _get_db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    def _ensure_starter_seeded(self) -> None:
        """Seed initial starter placeholders ONLY if lgd_villages is empty."""
        if not self.stations_path.exists():
            return
        db = self._get_db()
        with db.connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM lgd_villages").fetchone()[0]
            if cnt > 0:
                return
            stations = json.loads(self.stations_path.read_text(encoding="utf-8"))
            now_utc = datetime.now(timezone.utc).isoformat()
            for st in stations:
                for idx, v_name in enumerate(st.get("villages", [])):
                    rec_id = f"starter_{st['id']}_{idx}"
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO lgd_villages
                        (id, lgd_code, state, district, block, gram_panchayat, village,
                         lat, lon, station_id, link_type, assigned_by, assigned_at, source_status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rec_id,
                            "PENDING-LGD-EXPORT",
                            st.get("state", ""),
                            st.get("district", ""),
                            "Pending LGD Export",
                            "Pending LGD Export",
                            v_name,
                            None,
                            None,
                            st["id"],
                            "assigned",
                            "system_starter_seed",
                            now_utc,
                            "starter_placeholder_awaiting_lgd_export",
                        ),
                    )

    def list_villages(self, station_id: Optional[str] = None) -> List[Dict[str, Any]]:
        db = self._get_db()
        sql = "SELECT * FROM lgd_villages"
        params: tuple[Any, ...] = ()
        if station_id:
            sql += " WHERE station_id = ?"
            params = (station_id,)
        sql += " ORDER BY state, district, village"
        with db.connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def import_lgd_csv(
        self,
        csv_text: str,
        valid_stations: Set[str],
        assigned_by: str,
        replace_placeholders: bool = True,
    ) -> Dict[str, Any]:
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        required = {"lgd_code", "state", "district", "block", "gram_panchayat", "village", "station_id"}
        if not reader.fieldnames or not required.issubset({f.strip().lower() for f in reader.fieldnames}):
            raise ValueError(
                "CSV must contain headers: lgd_code, state, district, block, gram_panchayat, village, station_id"
            )

        now_utc = datetime.now(timezone.utc).isoformat()
        imported = 0
        skipped = 0
        db = self._get_db()

        with db.connect() as conn:
            for raw in reader:
                if None in raw:
                    skipped += 1
                    continue
                row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
                st_id = row.get("station_id", "")
                lgd_code = row.get("lgd_code", "")
                if (st_id not in valid_stations or not lgd_code.isascii()
                        or not lgd_code.isdigit() or any(not row.get(k) for k in required)):
                    skipped += 1
                    continue
                try:
                    for fld in ("state", "district", "block", "gram_panchayat", "village", "lgd_code"):
                        _reject_unsafe_markup_or_formula(row.get(fld, ""))
                except ValueError:
                    skipped += 1
                    continue

                lat = float(row["lat"]) if row.get("lat") else None
                lon = float(row["lon"]) if row.get("lon") else None
                incomplete = (lat is None) != (lon is None)
                outside = lat is not None and lon is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180)
                if incomplete or outside:
                    raise ValueError("Provide a valid coordinate pair or leave both empty")
                if replace_placeholders:
                    conn.execute(
                        "DELETE FROM lgd_villages WHERE source_status = 'starter_placeholder_awaiting_lgd_export' AND station_id=?",
                        (st_id,),
                    )
                rec_id = f"lgd_{lgd_code}_{st_id}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO lgd_villages
                    (id, lgd_code, state, district, block, gram_panchayat, village,
                     lat, lon, station_id, link_type, assigned_by, assigned_at, source_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rec_id,
                        lgd_code,
                        row["state"],
                        row["district"],
                        row["block"],
                        row["gram_panchayat"],
                        row["village"],
                        lat,
                        lon,
                        st_id,
                        "assigned",
                        assigned_by,
                        now_utc,
                        "official_lgd_csv",
                    ),
                )
                imported += 1

        return {"imported": imported, "skipped": skipped}
