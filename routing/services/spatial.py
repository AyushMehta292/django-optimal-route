from dataclasses import dataclass
import math
import threading

import numpy as np
from scipy.spatial import cKDTree

from routing.models import FuelStation

EARTH_RADIUS_MILES = 3958.7613


@dataclass(frozen=True)
class StationRecord:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    retail_price: float
    latitude: float
    longitude: float


@dataclass(frozen=True)
class RouteStation:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    retail_price: float
    latitude: float
    longitude: float
    mile_marker: float
    distance_from_route_miles: float


def _latlon_to_ecef_miles(lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    """Project (lat, lon) in degrees to 3D sphere coordinates scaled to miles."""
    lat_r = np.radians(lats)
    lon_r = np.radians(lons)
    cos_lat = np.cos(lat_r)
    x = EARTH_RADIUS_MILES * cos_lat * np.cos(lon_r)
    y = EARTH_RADIUS_MILES * cos_lat * np.sin(lon_r)
    z = EARTH_RADIUS_MILES * np.sin(lat_r)
    return np.column_stack((x, y, z))


def chord_to_arc_miles(chord: float) -> float:
    ratio = min(1.0, max(-1.0, chord / (2.0 * EARTH_RADIUS_MILES)))
    return 2.0 * EARTH_RADIUS_MILES * math.asin(ratio)


def compute_cumulative_miles(
    coordinates: list[tuple[float, float]],
    target_total_miles: float | None = None,
) -> np.ndarray:
    """Return cumulative distance in miles for each (lat, lon) vertex along the polyline."""
    arr = np.asarray(coordinates, dtype=np.float64)
    if len(arr) <= 1:
        return np.zeros(len(arr), dtype=np.float64)

    lat_r = np.radians(arr[:, 0])
    lon_r = np.radians(arr[:, 1])
    dlat = np.diff(lat_r)
    dlon = np.diff(lon_r)
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat_r[:-1]) * np.cos(lat_r[1:]) * np.sin(dlon / 2.0) ** 2
    seg_miles = 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))

    cum = np.concatenate(([0.0], np.cumsum(seg_miles)))
    if target_total_miles is not None and cum[-1] > 0:
        cum *= target_total_miles / cum[-1]
    return cum


def _sample_route_indices(cum_miles: np.ndarray, step_miles: float = 2.0) -> np.ndarray:
    """Subsample dense OSRM polylines to roughly one point per step_miles, always keeping endpoints."""
    n = len(cum_miles)
    if n <= 2:
        return np.arange(n)

    indices = [0]
    last_mile = 0.0
    for idx in range(1, n - 1):
        if cum_miles[idx] - last_mile >= step_miles:
            indices.append(idx)
            last_mile = cum_miles[idx]
    indices.append(n - 1)
    return np.asarray(indices, dtype=np.int64)


class StationSpatialIndex:
    """In-memory cKDTree index over geocoded FuelStation rows."""

    def __init__(self, stations: list[StationRecord]):
        self.stations = stations
        if stations:
            lats = np.array([s.latitude for s in stations], dtype=np.float64)
            lons = np.array([s.longitude for s in stations], dtype=np.float64)
            self.xyz = _latlon_to_ecef_miles(lats, lons)
            self.tree = cKDTree(self.xyz)
        else:
            self.xyz = np.empty((0, 3), dtype=np.float64)
            self.tree = None

    @classmethod
    def from_database(cls) -> "StationSpatialIndex":
        rows = (
            FuelStation.objects.filter(latitude__isnull=False, longitude__isnull=False)
            .values_list(
                "opis_id", "name", "address", "city", "state",
                "retail_price", "latitude", "longitude",
            )
        )
        records = [
            StationRecord(
                opis_id=r[0],
                name=r[1],
                address=r[2],
                city=r[3],
                state=r[4],
                retail_price=float(r[5]),
                latitude=float(r[6]),
                longitude=float(r[7]),
            )
            for r in rows
        ]
        return cls(records)

    def find_along_route(
        self,
        coordinates: list[tuple[float, float]],
        total_distance_miles: float,
        corridor_miles: float = 15.0,
    ) -> list[RouteStation]:
        if not self.tree or len(coordinates) < 2:
            return []

        cum_miles = compute_cumulative_miles(coordinates, target_total_miles=total_distance_miles)
        sample_idx = _sample_route_indices(cum_miles, step_miles=2.0)

        sampled_coords = np.asarray([coordinates[i] for i in sample_idx], dtype=np.float64)
        sampled_miles = cum_miles[sample_idx]
        route_xyz = _latlon_to_ecef_miles(sampled_coords[:, 0], sampled_coords[:, 1])

        # Chord length for the corridor radius (slightly padded for 2-mile sampling interval).
        search_radius = corridor_miles + 1.5
        hits_per_point = self.tree.query_ball_point(route_xyz, r=search_radius)

        candidate_ids: set[int] = set()
        for hit_list in hits_per_point:
            candidate_ids.update(hit_list)

        if not candidate_ids:
            return []

        route_tree = cKDTree(route_xyz)
        cand_idx = np.fromiter(candidate_ids, dtype=np.int64)
        dists, nearest_route_pos = route_tree.query(self.xyz[cand_idx], k=1)

        results: list[RouteStation] = []
        for s_idx, chord_dist, r_pos in zip(cand_idx, dists, nearest_route_pos):
            arc_miles = chord_to_arc_miles(float(chord_dist))
            if arc_miles > corridor_miles:
                continue
            st = self.stations[int(s_idx)]
            results.append(
                RouteStation(
                    opis_id=st.opis_id,
                    name=st.name,
                    address=st.address,
                    city=st.city,
                    state=st.state,
                    retail_price=st.retail_price,
                    latitude=st.latitude,
                    longitude=st.longitude,
                    mile_marker=float(sampled_miles[int(r_pos)]),
                    distance_from_route_miles=round(arc_miles, 2),
                )
            )

        results.sort(key=lambda s: (s.mile_marker, s.retail_price))
        return results


_index_lock = threading.Lock()
_cached_index: StationSpatialIndex | None = None


def get_station_index() -> StationSpatialIndex:
    global _cached_index
    if _cached_index is None:
        with _index_lock:
            if _cached_index is None:
                _cached_index = StationSpatialIndex.from_database()
    return _cached_index


def reset_station_index() -> None:
    global _cached_index
    with _index_lock:
        _cached_index = None
