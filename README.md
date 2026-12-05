# Django Optimal Fuel Route API

Django REST API that calculates a driving route between two US locations, selects cost-optimal fuel stops along the route using the OPIS fuel price dataset, and returns the route GeoJSON, total fuel spend, and an interactive Leaflet map view.

Assumptions from the specification:
- **Vehicle max range**: 500 miles (50-gallon tank)
- **Fuel economy**: 10 MPG
- **Scope**: Start and finish locations within the United States

## Setup

Requires Python 3.12+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python manage.py migrate
python manage.py load_fuel_prices
python manage.py runserver
```

`load_fuel_prices` parses `data/fuel-prices-for-be-assessment.csv`, filters out non-US rows, deduplicates stations by `OPIS Truckstop ID` (keeping the lowest retail price), and resolves station coordinates offline via GeoNames US postal data (`pgeocode`). All 6,626 US stations import in a few seconds with no external API calls.

## API Usage

### `POST /api/route/` (or `GET /api/route/?start=...&finish=...`)

Accepts US city/state strings (`"New York, NY"`), 5-digit ZIP codes (`"10001"`), `lat,lon` pairs, or street addresses.

```bash
curl -X POST http://127.0.0.1:8000/api/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "New York, NY", "finish": "Los Angeles, CA"}'
```

Example response (geometry truncated):

```json
{
  "start": {
    "query": "New York, NY",
    "label": "New York, NY",
    "latitude": 40.753685,
    "longitude": -73.999164
  },
  "finish": {
    "query": "Los Angeles, CA",
    "label": "Los Angeles, CA",
    "latitude": 34.033722,
    "longitude": -118.281347
  },
  "route": {
    "distance_miles": 2799.0,
    "duration_hours": 42.31,
    "geometry": {
      "type": "LineString",
      "coordinates": [[-73.9992, 40.7537], "..."]
    }
  },
  "fuel_summary": {
    "total_fuel_cost_usd": 854.96,
    "total_gallons": 279.9,
    "average_price_per_gallon": 3.0545,
    "mpg": 10.0,
    "max_range_miles": 500.0,
    "stops_count": 11
  },
  "fuel_stops": [
    {
      "opis_id": 68142,
      "name": "7-ELEVEN #40084",
      "address": "US-46",
      "city": "Palisades Park",
      "state": "NJ",
      "retail_price": 3.099,
      "gallons_to_fill": 39.24,
      "cost_usd": 121.61,
      "mile_marker": 6.6,
      "distance_from_route_miles": 4.2,
      "latitude": 40.8482,
      "longitude": -73.9974
    }
  ],
  "map_url": "http://127.0.0.1:8000/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA"
}
```

### Interactive Map View

Open `http://127.0.0.1:8000/` (or follow the `map_url` returned by the API) to view the route polyline, numbered fuel stop markers, and trip cost breakdown on a Leaflet map.

## Architecture & Tradeoffs

- **External API budget (1 call typical)**: Standard US city/ZIP inputs resolve locally via the in-memory GeoNames index (0 calls), followed by a single call to the public OSRM driving route API (`router.project-osrm.org`). Only arbitrary street addresses fall back to Photon/Nominatim, and both geocoding and routing responses are cached.
- **Fast corridor lookup**: Geocoded stations are indexed in memory with `scipy.spatial.cKDTree` over 3D sphere coordinates (miles). Filtering 6,626 stations against a ~2,800-mile polyline takes ~35 ms.
- **Fuel optimization**: Uses greedy lookahead along the 1D route mileposts — buying just enough fuel to reach a cheaper station within 500 miles, or filling the tank at the cheapest reachable station otherwise. All gallons consumed (`distance / 10`) are accounted for, including trips under 500 miles. On sparse highway stretches, the corridor automatically widens from 15 mi to 25 mi or 40 mi.

## Running Tests

```bash
python manage.py test routing -v 2
```
