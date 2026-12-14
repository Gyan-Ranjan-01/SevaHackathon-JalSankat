"""
Canonical ML & Hydrological Evaluation Configuration for JalSanket (v2).
Defined centrally BEFORE training/evaluation so code, replay UI, and generated docs stay in sync.
Note: Open-Meteo Flood API (GloFAS v4) returns non-null daily discharge starting 1997-01-01
(pre-1997 dates return nulls; v1 had inadvertently backfilled a flat constant across 1984-1996).
"""

from typing import Dict, List, Tuple

REQUEST_START_DATE = "1984-01-01"
DATA_START_DATE = "1997-01-01"  # Earliest genuine non-null GloFAS v4 record from Open-Meteo
DATA_END_DATE = "2026-12-04"

# Rule 4 Evaluation Protocols
WALK_FORWARD_YEARS: List[int] = list(range(2010, 2027))  # 2010..2026 inclusive (17 yrs)
LOYO_YEARS: List[int] = list(range(1998, 2027))          # Skip partial warmup year 1997; 1998..2026
LOYO_BUFFER_DAYS: int = 14

TRAINING_WINDOWS: List[str] = [
    "all_history",
    "last_20y",
    "last_10y",
    "all_recency_weighted",
]

# Legacy Protocol preserved solely for the "Previous Method" appendix in docs/model_card.md
LEGACY_SPLIT: Dict[str, Tuple[str, str]] = {
    "train": ("1984-01-01", "2016-12-31"),
    "val": ("2017-01-01", "2020-12-31"),
    "test": ("2021-01-01", "2025-12-31"),
}

# Operational Replay Bounds
REPLAY_MIN_DATE = "2010-01-01"
REPLAY_MAX_DATE = DATA_END_DATE
DEFAULT_REPLAY_DATE = "2024-09-16"
EVALUATION_WINDOW_LABEL = "2010–2026 Walk-Forward"

# Snapped Upstream GloFAS Channel Cells (same basin, verified upstream of target checkpoint)
UPSTREAM_CELLS: Dict[str, Dict[str, float | str]] = {
    "darakeswar_arambagh": {
        "lat": 23.175,
        "lon": 87.175,
        "note": "Upper Darakeswar near Bankura (~60 km upstream)",
    },
    "damodar_udaynarayanpur": {
        "lat": 23.475,
        "lon": 87.275,
        "note": "Damodar reach near Durgapur/Raniganj (~95 km upstream of Udaynarayanpur)",
    },
    "kosi_kursela": {
        "lat": 26.525,
        "lon": 86.875,
        "note": "Kosi main channel downstream of Birpur / Supaul (~125 km upstream of Kursela)",
    },
    "gandak_hajipur": {
        "lat": 27.425,
        "lon": 83.875,
        "note": "Gandak reach near Valmikinagar / Triveni (~235 km upstream of Hajipur)",
    },
}

MAX_FORECAST_AGE_HOURS: int = 24
DAILY_SMS_CAP: int = 50
