"""
Station Service: reads metadata, return-period thresholds, and configured villages.
"""

import json
from pathlib import Path
from typing import Dict, Any, List, Optional

STATIONS_PATH = Path("data/stations.json")


class StationService:
    def __init__(self, stations_path: Path = STATIONS_PATH):
        self.stations_path = stations_path
        self._stations: Dict[str, Dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not self.stations_path.exists():
            raise FileNotFoundError(f"Missing stations file at {self.stations_path}")
        with open(self.stations_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            self._stations = {st["id"]: st for st in data}

    def list_stations(self) -> List[Dict[str, Any]]:
        return list(self._stations.values())

    def get_station(self, station_id: str) -> Optional[Dict[str, Any]]:
        return self._stations.get(station_id)
