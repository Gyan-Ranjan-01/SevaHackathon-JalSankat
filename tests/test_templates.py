"""
Unit test: Template Rendering and Segment Limit Verification.
Proves that every alert template across all 3 levels and 5 languages
renders completely and fits strictly within 2 UCS-2 segments (<= 134 characters) or 2 GSM-7 segments.
"""

import json
from pathlib import Path
import pytest
from app.services.alert_service import AlertService, compute_sms_segments


@pytest.fixture
def alert_service():
    return AlertService(Path("app/alerts/templates.json"))


def test_all_templates_render_and_fit_two_segments(alert_service):
    """
    Checks all combinations of:
    - Levels: watch, warning, danger
    - Languages: en, bn, hi, bho, mai
    - Configured station villages + rivers + localized forecast windows
    """
    with open(Path("data/stations.json"), "r", encoding="utf-8") as f:
        stations = json.load(f)

    levels = ["watch", "warning", "danger"]
    languages = ["en", "bn", "hi", "bho", "mai"]
    windows = ["Within 0 to 24 hours", "Within 24 to 48 hours", "Within 48 to 72 hours"]

    for st in stations:
        river = st["river"]
        for village in st["villages"]:
            for level in levels:
                for lang in languages:
                    for win in windows:
                        result = alert_service.render(
                            level=level,
                            lang=lang,
                            village=village,
                            river=river,
                            window=win,
                            emergency="112"
                        )

                        rendered = result["rendered_text"]
                        seg_info = result["segment_info"]

                        # 1. No leftover unpopulated placeholders
                        assert "{" not in rendered and "}" not in rendered, (
                            f"Unfilled placeholder in {level}/{lang}: {rendered}"
                        )

                        # 2. National emergency number present and DRAFT label preserved
                        assert "112" in rendered, f"Emergency number 112 missing from {level}/{lang}: {rendered}"
                        assert "DRAFT" in result["status_banner"], f"Missing DRAFT review notice on {level}/{lang}"

                        # 3. Non-English scripts must not inject English 'hrs'
                        if lang != "en":
                            assert "hrs" not in rendered.lower(), (
                                f"Unlocalized English 'hrs' found in {level}/{lang}: {rendered}"
                            )

                        # 4. Fits in <= 2 segments
                        assert seg_info["segments"] <= 2, (
                            f"Template exceeded 2 SMS segments ({seg_info['segments']} segments, "
                            f"{seg_info['char_count']} chars, encoding={seg_info['encoding']}) for {level}/{lang}: {rendered}"
                        )
                        assert seg_info["fits_in_two_segments"] is True


def test_ucs2_character_counter_exactness():
    """Verifies standard 3GPP SMS boundary arithmetic for UCS-2."""
    # 70 unicode characters should be exactly 1 segment
    text_70 = "আ" * 70
    info_70 = compute_sms_segments(text_70)
    assert info_70["encoding"] == "UCS-2"
    assert info_70["segments"] == 1
    assert info_70["remaining_in_segment"] == 0
    
    # 71 unicode characters concatenates -> 2 segments (each up to 67)
    text_71 = "আ" * 71
    info_71 = compute_sms_segments(text_71)
    assert info_71["encoding"] == "UCS-2"
    assert info_71["segments"] == 2
    
    # 134 unicode characters is the 2-segment maximum (67 * 2 = 134)
    text_134 = "আ" * 134
    info_134 = compute_sms_segments(text_134)
    assert info_134["segments"] == 2
    assert info_134["fits_in_two_segments"] is True
    assert info_134["remaining_in_segment"] == 0
    
    # 135 unicode characters spills into 3 segments
    text_135 = "আ" * 135
    info_135 = compute_sms_segments(text_135)
    assert info_135["segments"] == 3
    assert info_135["fits_in_two_segments"] is False
