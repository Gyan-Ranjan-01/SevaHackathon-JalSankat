"""
OASIS CAP 1.2 Official Alert Connector (NDMA SACHET & State Feeds) - Phase 2.
Live polling stays behind CAP_INGEST_ENABLED=false until official public XML/RSS URLs
are verified and configured by operators, while providing full verified XML normalization
and SQLite persistence tested against OASIS CAP 1.2 fixtures.
"""

import logging
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from app.db import Database

logger = logging.getLogger("jalsanket.cap")


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_cap_xml(xml_text: str, source_label: str = "NDMA SACHET CAP") -> List[Dict[str, Any]]:
    """Safely parse OASIS CAP 1.2 <alert> XML (rejecting XXE DOCTYPE declarations)."""
    if re.search(r"<!DOCTYPE|<!ENTITY", xml_text, re.I):
        raise ValueError("Rejected XML containing DOCTYPE or ENTITY declarations for XXE safety.")

    root = ET.fromstring(xml_text.strip())
    alerts: List[ET.Element] = []
    if _strip_ns(root.tag) == "alert":
        alerts = [root]
    else:
        for elem in root.iter():
            if _strip_ns(elem.tag) == "alert":
                alerts.append(elem)

    normalized: List[Dict[str, Any]] = []
    for al in alerts:
        fields = {_strip_ns(c.tag): (c.text or "").strip() for c in al}
        if (fields.get("status"), fields.get("scope"), fields.get("msgType")) != ("Actual", "Public", "Alert"):
            continue
        ident = ""
        sent = ""
        info_node: Optional[ET.Element] = None
        for child in al:
            nm = _strip_ns(child.tag)
            if nm == "identifier":
                ident = (child.text or "").strip()
            elif nm == "sent":
                sent = (child.text or "").strip()
            elif nm == "info" and info_node is None:
                info_node = child

        if info_node is None or not ident:
            continue

        event = ""
        severity = ""
        expires = ""
        web_link = ""
        areas: List[str] = []
        for ic in info_node:
            inm = _strip_ns(ic.tag)
            if inm == "event":
                event = (ic.text or "").strip()
            elif inm == "severity":
                severity = (ic.text or "").strip()
            elif inm == "expires":
                expires = (ic.text or "").strip()
            elif inm == "web":
                web_link = (ic.text or "").strip()
            elif inm == "area":
                for ac in ic:
                    if _strip_ns(ac.tag) == "areaDesc" and ac.text:
                        areas.append(ac.text.strip())

        if not (event and severity and areas and sent and fields.get("sender")):
            continue
        issued = datetime.fromisoformat(sent)
        end = datetime.fromisoformat(expires) if expires else None
        if issued.tzinfo is None or (end and (end.tzinfo is None or end <= issued)):
            continue
        normalized.append({
            "identifier": ident,
            "source": source_label,
            "sent_utc": issued.astimezone(timezone.utc).isoformat(),
            "expires_utc": end.astimezone(timezone.utc).isoformat() if end else None,
            "event": event,
            "severity": severity,
            "area_desc": "; ".join(areas),
            "link": web_link if web_link.startswith("https://") else "",
        })

    return normalized


class CapService:
    """Ingests and serves normalized official CAP advisories."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db

    def _get_db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    @staticmethod
    def is_live_ingest_enabled() -> bool:
        return os.getenv("CAP_INGEST_ENABLED", "false").strip().lower() in ("true", "1", "yes")

    def ingest_xml(self, xml_text: str, source_label: str = "NDMA SACHET CAP") -> Dict[str, Any]:
        alerts = parse_cap_xml(xml_text, source_label=source_label)
        now_utc = datetime.now(timezone.utc).isoformat()
        db = self._get_db()
        with db.connect() as conn:
            for al in alerts:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO cap_alerts
                    (identifier, source, sent_utc, expires_utc, event, severity, area_desc, link, ingested_utc)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        al["identifier"],
                        al["source"],
                        al["sent_utc"],
                        al["expires_utc"],
                        al["event"],
                        al["severity"],
                        al["area_desc"],
                        al["link"],
                        now_utc,
                    ),
                )
        return {"ingested": len(alerts), "alerts": alerts}

    def fetch_configured_feeds(self) -> Dict[str, Any]:
        if not self.is_live_ingest_enabled():
            return {"status": "disabled", "reason": "CAP_INGEST_ENABLED is false; set official XML feed URLs to enable.", "ingested": 0}
        urls = [u.strip() for u in os.getenv("CAP_FEED_URLS", "").split(",") if u.strip()]
        if not urls:
            return {"status": "skipped", "reason": "No CAP_FEED_URLS configured.", "ingested": 0}
        total = 0
        for url in urls:
            if not url.startswith("https://"):
                raise ValueError("HTTPS required")
            resp = requests.get(url, timeout=10, allow_redirects=False)
            resp.raise_for_status()
            if "xml" in (resp.headers.get("content-type") or "").lower() or resp.text.lstrip().startswith("<"):
                res = self.ingest_xml(resp.text, source_label=url)
                total += res["ingested"]
        return {"status": "ok", "ingested": total}

    def list_alerts(self, limit: int = 20) -> List[Dict[str, Any]]:
        db = self._get_db()
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cap_alerts ORDER BY sent_utc DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]
