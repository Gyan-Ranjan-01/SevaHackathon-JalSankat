"""Clip Natural Earth 1:10m shapefiles for the offline map. Build-only dependencies: pyshp, shapely."""
import json
import sys
from pathlib import Path

import shapefile
from shapely.geometry import box, mapping, shape
from shapely import set_precision

extent = [79, 17, 95, 31]
frame = box(*extent)


def build(folder: Path) -> dict:
    features = []
    for kind, layer in (("land", "land"), ("river", "rivers_lake_centerlines"), ("town", "populated_places")):
        with shapefile.Reader(str(folder / (layer + ".zip"))) as reader:
            for row in reader.iterShapeRecords(bbox=extent):
                props = {k.lower(): v for k, v in row.record.as_dict().items()}
                geom = shape(row.shape.__geo_interface__)
                if not geom.intersects(frame):
                    continue
                cut = set_precision(geom.intersection(frame).simplify(0.002), 0.0001)
                if cut.is_empty:
                    continue
                features.append({
                    "type": "Feature",
                    "geometry": mapping(cut),
                    "properties": {"kind": kind, "name": props.get("name_en") or props.get("name") or "",
                                   "rank": props.get("scalerank", 9), "pop": props.get("pop_max", 0)},
                })
    return {"type": "FeatureCollection", "features": features}


if __name__ == "__main__":
    out = Path("web/data/regional-map.json")
    out.write_text(json.dumps(build(Path(sys.argv[1])), separators=(",", ":")) + "\n", encoding="utf8")
