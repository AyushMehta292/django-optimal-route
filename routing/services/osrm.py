from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
import requests

from .geocoder import GeoPoint

METERS_PER_MILE = 1609.344

_session = requests.Session()
_session.headers.update({"User-Agent": "django-optimal-route/1.0"})


class RoutingServiceError(Exception):
    pass


@dataclass(frozen=True)
class RouteResult:
    distance_miles: float
    duration_seconds: float
    coordinates: list[tuple[float, float]]  # (lat, lon) pairs along the route
    geometry: dict


def fetch_driving_route(start: GeoPoint, finish: GeoPoint) -> RouteResult:
    """Fetch a single driving route between two US points from OSRM."""
    cache_key = (
        f"osrm:{start.latitude:.4f},{start.longitude:.4f}:"
        f"{finish.latitude:.4f},{finish.longitude:.4f}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    url = (
        f"{settings.OSRM_BASE_URL.rstrip('/')}/route/v1/driving/"
        f"{start.longitude:.6f},{start.latitude:.6f};"
        f"{finish.longitude:.6f},{finish.latitude:.6f}"
    )

    try:
        resp = _session.get(
            url,
            params={"overview": "full", "geometries": "geojson"},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingServiceError(f"Routing service request failed: {exc}") from exc

    if payload.get("code") != "Ok" or not payload.get("routes"):
        msg = payload.get("message") or payload.get("code") or "no route found"
        raise RoutingServiceError(f"Could not compute driving route: {msg}")

    route = payload["routes"][0]
    geometry = route.get("geometry") or {}
    raw_coords = geometry.get("coordinates") or []
    if len(raw_coords) < 2:
        raise RoutingServiceError("Routing service returned an empty route geometry.")

    # GeoJSON stores [lon, lat]; convert to (lat, lon) for internal spatial calculations.
    coords = [(float(lat), float(lon)) for lon, lat in raw_coords]
    result = RouteResult(
        distance_miles=float(route["distance"]) / METERS_PER_MILE,
        duration_seconds=float(route["duration"]),
        coordinates=coords,
        geometry=geometry,
    )

    cache.set(cache_key, result)
    return result
