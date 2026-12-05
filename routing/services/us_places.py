import re
from functools import lru_cache

import pgeocode

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]")
_PREFIX_SUBS = (
    (re.compile(r"^st\.?\s+"), "saint "),
    (re.compile(r"^mt\.?\s+"), "mount "),
    (re.compile(r"^ft\.?\s+"), "fort "),
)


def normalize_city_key(city: str) -> str:
    """Collapse punctuation, hyphens, and whitespace so variants like 'Winston Salem' and 'De Forest' match."""
    cleaned = city.strip().lower()
    for pattern, repl in _PREFIX_SUBS:
        cleaned = pattern.sub(repl, cleaned)
    return _NON_ALNUM_RE.sub("", cleaned)


@lru_cache(maxsize=1)
def get_us_city_coords() -> dict[tuple[str, str], tuple[float, float]]:
    """Build an offline (normalized_city, state_upper) -> (lat, lon) lookup from GeoNames US postal data."""
    nomi = pgeocode.Nominatim("US")
    df = nomi._data[["place_name", "state_code", "latitude", "longitude"]].dropna()

    grouped = (
        df.assign(
            city_key=df["place_name"].map(normalize_city_key),
            state_key=df["state_code"].str.strip().str.upper(),
        )
        .groupby(["city_key", "state_key"], as_index=False)[["latitude", "longitude"]]
        .mean()
    )

    return {
        (row.city_key, row.state_key): (float(row.latitude), float(row.longitude))
        for row in grouped.itertuples(index=False)
    }


@lru_cache(maxsize=1)
def get_us_zip_coords() -> dict[str, tuple[float, float]]:
    """Build an offline 5-digit US postal_code -> (lat, lon) lookup."""
    nomi = pgeocode.Nominatim("US")
    df = nomi._data[["postal_code", "latitude", "longitude"]].dropna()
    return {
        str(row.postal_code).strip().zfill(5): (float(row.latitude), float(row.longitude))
        for row in df.itertuples(index=False)
    }


def lookup_city_coords(city: str, state: str) -> tuple[float, float] | None:
    index = get_us_city_coords()
    return index.get((normalize_city_key(city), state.strip().upper()))
