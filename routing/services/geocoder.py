from dataclasses import dataclass
import hashlib
import re

from django.conf import settings
from django.core.cache import cache
import requests

from .us_places import get_us_zip_coords, lookup_city_coords

_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
_ZIP_RE = re.compile(r"^\s*(\d{5})(?:-\d{4})?\s*$")

STATE_NAME_TO_CODE = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT",
    "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV",
    "wisconsin": "WI", "wyoming": "WY", "district of columbia": "DC",
}
VALID_STATE_CODES = frozenset(STATE_NAME_TO_CODE.values())

_session = requests.Session()
_session.headers.update({"User-Agent": "django-optimal-route/1.0"})


class LocationNotFoundError(Exception):
    pass


class OutsideUSBoundsError(Exception):
    pass


# (min_lat, max_lat, min_lon, max_lon) for CONUS, Alaska, and Hawaii
US_BOUNDING_BOXES = (
    (24.396308, 49.384358, -125.0, -66.93457),
    (51.2, 71.5, -179.2, -129.9),
    (18.9, 22.3, -160.3, -154.8),
)


def is_within_us_bounds(lat: float, lon: float) -> bool:
    return any(
        min_lat <= lat <= max_lat and min_lon <= lon <= max_lon
        for min_lat, max_lat, min_lon, max_lon in US_BOUNDING_BOXES
    )


@dataclass(frozen=True)
class GeoPoint:
    query: str
    label: str
    latitude: float
    longitude: float
    source: str


def _try_parse_coords(raw: str) -> GeoPoint | None:
    match = _COORD_RE.match(raw)
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return GeoPoint(query=raw, label=f"{lat:.5f}, {lon:.5f}", latitude=lat, longitude=lon, source="coords")


def _try_local_zip(raw: str) -> GeoPoint | None:
    match = _ZIP_RE.match(raw)
    if not match:
        return None
    zip_code = match.group(1)
    coords = get_us_zip_coords().get(zip_code)
    if coords is None:
        return None
    return GeoPoint(query=raw, label=f"US {zip_code}", latitude=coords[0], longitude=coords[1], source="local_zip")


def _try_local_city(raw: str) -> GeoPoint | None:
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) < 2:
        return None

    # Strip trailing country token like "USA" or "United States".
    if parts[-1].lower() in ("us", "usa", "united states", "united states of america"):
        parts = parts[:-1]
    if len(parts) != 2:
        return None

    city, state_part = parts
    state_code = state_part.upper() if len(state_part) == 2 else STATE_NAME_TO_CODE.get(state_part.lower())
    if state_code not in VALID_STATE_CODES:
        return None

    coords = lookup_city_coords(city, state_code)
    if coords is None:
        return None
    return GeoPoint(
        query=raw,
        label=f"{city.title()}, {state_code}",
        latitude=coords[0],
        longitude=coords[1],
        source="local_city",
    )


def _geocode_photon(query: str) -> GeoPoint | None:
    try:
        resp = _session.get(
            f"{settings.PHOTON_BASE_URL.rstrip('/')}/api/",
            params={"q": query, "limit": 5},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        features = resp.json().get("features") or []
    except (requests.RequestException, ValueError):
        return None

    for feat in features:
        props = feat.get("properties") or {}
        if (props.get("countrycode") or "").upper() != "US":
            continue
        lon, lat = feat["geometry"]["coordinates"]
        label_parts = [props.get("name"), props.get("city"), props.get("state")]
        label = ", ".join(p for p in label_parts if p) or query
        return GeoPoint(query=query, label=label, latitude=float(lat), longitude=float(lon), source="photon")
    return None


def _geocode_nominatim(query: str) -> GeoPoint | None:
    try:
        resp = _session.get(
            f"{settings.NOMINATIM_BASE_URL.rstrip('/')}/search",
            params={"q": query, "format": "json", "limit": 1, "countrycodes": "us"},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        results = resp.json()
    except (requests.RequestException, ValueError):
        return None

    if not results:
        return None
    top = results[0]
    return GeoPoint(
        query=query,
        label=top.get("display_name") or query,
        latitude=float(top["lat"]),
        longitude=float(top["lon"]),
        source="nominatim",
    )


def geocode_us_location(location: str) -> GeoPoint:
    raw = (location or "").strip()
    if not raw:
        raise LocationNotFoundError("Location cannot be empty.")

    for resolver in (_try_parse_coords, _try_local_zip, _try_local_city):
        point = resolver(raw)
        if point is not None:
            if not is_within_us_bounds(point.latitude, point.longitude):
                raise OutsideUSBoundsError(f"Location '{raw}' is outside the United States.")
            return point

    cache_key = f"geocode:{hashlib.sha256(raw.lower().encode()).hexdigest()[:24]}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    point = _geocode_photon(raw) or _geocode_nominatim(raw)
    if point is None:
        raise LocationNotFoundError(f"Could not resolve US location: '{raw}'.")
    if not is_within_us_bounds(point.latitude, point.longitude):
        raise OutsideUSBoundsError(f"Location '{raw}' is outside the United States.")

    cache.set(cache_key, point)
    return point
