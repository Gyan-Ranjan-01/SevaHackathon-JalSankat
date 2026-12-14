"""
Alert Service: Template rendering, UCS-2 segment counting, and SQLite template versioning.
"""

import json
import math
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import Database

TEMPLATES_PATH = Path("app/alerts/templates.json")

GSM_BASIC = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)


def is_gsm_7bit(text: str) -> bool:
    for char in text:
        if char not in GSM_BASIC:
            return False
    return True


def compute_sms_segments(text: str) -> Dict[str, Any]:
    norm_text = unicodedata.normalize("NFC", text)
    length = len(norm_text)

    if is_gsm_7bit(norm_text):
        encoding = "GSM-7"
        single_limit = 160
        multi_limit = 153
    else:
        encoding = "UCS-2"
        single_limit = 70
        multi_limit = 67

    if length == 0:
        segments = 0
        remaining = single_limit
    elif length <= single_limit:
        segments = 1
        remaining = single_limit - length
    else:
        segments = math.ceil(length / multi_limit)
        max_capacity = segments * multi_limit
        remaining = max_capacity - length

    return {
        "char_count": length,
        "encoding": encoding,
        "segments": segments,
        "single_limit": single_limit,
        "multi_limit": multi_limit,
        "remaining_in_segment": remaining,
        "fits_in_two_segments": segments <= 2,
    }


class AlertService:
    def __init__(self, templates_file: Path = TEMPLATES_PATH, db: Optional[Database] = None):
        self.templates_file = templates_file
        self._db = db
        self.data = self._load_templates()

    def _get_db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    def _load_templates(self) -> Dict[str, Any]:
        if not self.templates_file.exists():
            raise FileNotFoundError(f"Templates file not found at {self.templates_file}")
        with open(self.templates_file, "r", encoding="utf-8") as f:
            return json.load(f)

    def _get_latest_override(self, level_key: str, lang_key: str) -> Optional[Dict[str, Any]]:
        try:
            db = self._get_db()
            with db.connect() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM template_versions
                    WHERE level = ? AND language = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (level_key, lang_key),
                ).fetchone()
            return dict(row) if row else None
        except Exception:
            return None

    def list_templates(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        templates = self.data.get("templates", {})
        for lvl, langs in templates.items():
            for lang_code, tpl in langs.items():
                ov = self._get_latest_override(lvl, lang_code)
                text = ov["body_template"] if ov else tpl["text"]
                rev_status = ov["review_status"] if ov else "draft"
                banner = (
                    "Native-speaker reviewed template (verify district/CWC advisories)"
                    if rev_status == "native_reviewed"
                    else tpl.get("status", "DRAFT - needs native-speaker review")
                )
                out.append(
                    {
                        "level": lvl,
                        "language": lang_code,
                        "language_name": tpl.get("language_name", lang_code),
                        "script": tpl.get("script", ""),
                        "text": text,
                        "review_status": rev_status,
                        "status_banner": banner,
                        "edited_by": ov["edited_by"] if ov else None,
                        "updated_at": ov["created_at"] if ov else None,
                    }
                )
        return out

    def review(self, level: str, language: str, text: str, reviewer: str) -> Dict[str, Any]:
        with self._get_db().connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            item = next((t for t in self.list_templates() if t["level"] == level and t["language"] == language), None)
            if not item or item["text"] != text:
                raise ValueError("Template changed. Export the current text for review.")
            if item["review_status"] != "draft" or (item["edited_by"] or "").casefold() == reviewer.casefold():
                raise ValueError("An independent reviewer must review a draft")
            conn.execute(
                """INSERT INTO template_versions
                (level, language, status_banner, body_template, voice_template, review_status, edited_by, created_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (level, language, "Native review recorded", text, text, "native_reviewed", reviewer,
                 datetime.now(timezone.utc).isoformat()),
            )
        return {"review_status": "native_reviewed", "reviewer": reviewer}

    def update_template(
        self,
        level: str,
        language: str,
        text: str,
        review_status: str,
        edited_by: str,
    ) -> Dict[str, Any]:
        lvl = level.lower().strip()
        lang_key = language.lower().strip()
        templates = self.data.get("templates", {})
        if lvl not in templates or lang_key not in templates[lvl]:
            raise ValueError(f"Unknown template key: {lvl}/{lang_key}")
        if review_status not in ("draft", "native_reviewed"):
            raise ValueError("review_status must be 'draft' or 'native_reviewed'")

        # Validate template renders cleanly with sample placeholders and compute segment info
        localized = self._localize_placeholders(lang_key, "Arambagh", "Darakeswar", "24-48 hrs")
        rendered_sample = text.format(
            village=localized["village"],
            river=localized["river"],
            window=localized["window"],
            emergency="112",
            level=lvl.upper(),
        )
        seg = compute_sms_segments(rendered_sample)
        now_utc = datetime.now(timezone.utc).isoformat()
        tpl_meta = templates[lvl][lang_key]

        db = self._get_db()
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO template_versions
                (level, language, status_banner, body_template, voice_template, review_status, edited_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lvl,
                    lang_key,
                    tpl_meta.get("status", "DRAFT - needs native-speaker review"),
                    text,
                    text,
                    review_status,
                    edited_by,
                    now_utc,
                ),
            )
        return {
            "level": lvl,
            "language": lang_key,
            "text": text,
            "review_status": review_status,
            "edited_by": edited_by,
            "created_at": now_utc,
            "sample_segment_info": seg,
        }

    def get_template_history(self, level: str, language: str, limit: int = 20) -> List[Dict[str, Any]]:
        db = self._get_db()
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM template_versions
                WHERE level = ? AND language = ?
                ORDER BY id DESC LIMIT ?
                """,
                (level.lower().strip(), language.lower().strip(), limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def _localize_placeholders(self, lang_key: str, village: str, river: str, window: str) -> Dict[str, str]:
        if lang_key == "en":
            return {"village": village, "river": river, "window": window}

        script_bucket = "bn" if lang_key == "bn" else "devanagari"
        loc = self.data.get("localization", {})
        loc_river = loc.get("rivers", {}).get(script_bucket, {}).get(river, river)
        loc_village = loc.get("villages", {}).get(script_bucket, {}).get(village, village)

        win_lower = window.lower().strip()
        win_map = loc.get("windows", {}).get(script_bucket, {})
        loc_window = window
        if ("0" in win_lower or "within" in win_lower) and "24" in win_lower and "48" not in win_lower:
            loc_window = win_map.get("0-24", window)
        elif "24" in win_lower and "48" in win_lower:
            loc_window = win_map.get("24-48", window)
        elif "48" in win_lower and "72" in win_lower:
            loc_window = win_map.get("48-72", window)

        return {"village": loc_village, "river": loc_river, "window": loc_window}

    def render(
        self,
        level: str,
        lang: str,
        village: str,
        river: str,
        window: str = "24-48 hrs",
        emergency: str = "112",
    ) -> Dict[str, Any]:
        level_key = level.lower().strip()
        lang_key = lang.lower().strip()

        templates = self.data.get("templates", {})
        if level_key not in templates:
            raise ValueError(f"Unknown alert level: '{level}'. Valid: watch, warning, danger")

        lang_templates = templates[level_key]
        if lang_key not in lang_templates:
            raise ValueError(
                f"Language '{lang}' not available for level '{level}'. Valid: {list(lang_templates.keys())}"
            )

        tpl = lang_templates[lang_key]
        ov = self._get_latest_override(level_key, lang_key)
        raw_text = ov["body_template"] if ov else tpl["text"]
        review_status = ov["review_status"] if ov else "draft"
        status_banner = (
            "Native-speaker reviewed template (verify district/CWC advisories)"
            if review_status == "native_reviewed"
            else tpl.get("status", "DRAFT - needs native-speaker review")
        )

        localized = self._localize_placeholders(lang_key, village, river, window)
        rendered = raw_text.format(
            village=localized["village"],
            river=localized["river"],
            window=localized["window"],
            emergency=emergency,
            level=level.upper(),
        )

        segment_info = compute_sms_segments(rendered)

        voice_lang = "en-IN"
        if lang_key == "bn":
            voice_lang = "bn-IN"
        elif lang_key in ("hi", "bho", "mai"):
            voice_lang = "hi-IN"

        voice_fallback_note = None
        if lang_key in ("bho", "mai"):
            voice_fallback_note = f"Speech synthesis fallback: using Hindi (hi-IN) voice for {tpl['language_name']}."

        return {
            "level": level_key,
            "language": lang_key,
            "language_name": tpl["language_name"],
            "script": tpl["script"],
            "review_status": review_status,
            "status_banner": status_banner,
            "rendered_text": rendered,
            "placeholders": {
                "village": village,
                "river": river,
                "window": window,
                "emergency": emergency,
            },
            "segment_info": segment_info,
            "voice": {
                "lang_code": voice_lang,
                "fallback_note": voice_fallback_note,
            },
            "disclaimer": "Prototype for demonstration. Not an official warning. Follow IMD, CWC and State Disaster Management Authority advisories.",
        }
