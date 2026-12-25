"""A synthetic rectangle near Hefei. Not a surveyed campus or running route."""
import copy

COORDINATES = [[117.2, 31.77], [117.201, 31.77], [117.201, 31.771], [117.2, 31.771], [117.2, 31.77]]


def route_fixture(cfg):
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": copy.deepcopy(COORDINATES)},
            "properties": {"school_id": str(cfg.get("school_id") or ""),
                           "school_name": cfg.get("school_name") or "",
                           "campus": "本地测试矩形（非实地路线）", "confirmed": True, "crs": "WGS84"}}
