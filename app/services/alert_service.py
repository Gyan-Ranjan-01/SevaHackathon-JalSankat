"""
Alert Service: Template rendering, UCS-2 segment counting, and alert dispatch.
"""

import json
import math
import unicodedata
from pathlib import Path
from typing import Dict, Any, Optional, List

TEMPLATES_PATH = Path("app/alerts/templates.json")

# Standard GSM 03.38 Basic Character Set
GSM_BASIC = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)


def is_gsm_7bit(text: str) -> bool:
    """Checks if the string can be represented strictly in 7-bit GSM alphabet."""
    for char in text:
        if char not in GSM_BASIC:
            return False
    return True


def compute_sms_segments(text: str) -> Dict[str, Any]:
    """
    Computes exact SMS segment length and encoding according to 3GPP standards.
    - GSM-7: 160 chars for 1st segment; 153 chars per segment when concatenated.
    - UCS-2 (Bengali/Devanagari/Unicode): 70 chars for 1st segment; 67 chars per segment concatenated.
    """
    # Normalize unicode to NFC for consistent character count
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
        
    fits_two = segments <= 2
    
    return {
        "char_count": length,
        "encoding": encoding,
        "segments": segments,
        "single_limit": single_limit,
        "multi_limit": multi_limit,
        "remaining_in_segment": remaining,
        "fits_in_two_segments": fits_two
    }


class AlertService:
    def __init__(self, templates_file: Path = TEMPLATES_PATH):
        self.templates_file = templates_file
        self.data = self._load_templates()
        
    def _load_templates(self) -> Dict[str, Any]:
        if not self.templates_file.exists():
            raise FileNotFoundError(f"Templates file not found at {self.templates_file}")
        with open(self.templates_file, "r", encoding="utf-8") as f:
            return json.load(f)
            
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
        if "0" in win_lower and "24" in win_lower and "48" not in win_lower:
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
        emergency: str = "112"
    ) -> Dict[str, Any]:
        level_key = level.lower().strip()
        lang_key = lang.lower().strip()
        
        templates = self.data.get("templates", {})
        if level_key not in templates:
            raise ValueError(f"Unknown alert level: '{level}'. Valid: watch, warning, danger")
            
        lang_templates = templates[level_key]
        if lang_key not in lang_templates:
            raise ValueError(f"Language '{lang}' not available for level '{level}'. Valid: {list(lang_templates.keys())}")
            
        tpl = lang_templates[lang_key]
        raw_text = tpl["text"]
        localized = self._localize_placeholders(lang_key, village, river, window)
        
        # Safe replacement of localized placeholders
        rendered = raw_text.format(
            village=localized["village"],
            river=localized["river"],
            window=localized["window"],
            emergency=emergency,
            level=level.upper()
        )
        
        segment_info = compute_sms_segments(rendered)
        
        # Audio voice support note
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
            "status_banner": tpl.get("status", "DRAFT - needs native-speaker review"),
            "rendered_text": rendered,
            "placeholders": {
                "village": village,
                "river": river,
                "window": window,
                "emergency": emergency
            },
            "segment_info": segment_info,
            "voice": {
                "lang_code": voice_lang,
                "fallback_note": voice_fallback_note
            },
            "disclaimer": "Prototype for demonstration. Not an official warning. Follow IMD, CWC and State Disaster Management Authority advisories."
        }
