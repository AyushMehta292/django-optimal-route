from decimal import Decimal
from unittest.mock import patch

from rest_framework.test import APITestCase

from routing.models import FuelStation
from routing.services.osrm import RouteResult, RoutingServiceError
from routing.services.spatial import reset_station_index


def _mock_austin_to_dallas_route() -> RouteResult:
    coords = [
        (30.2672, -97.7431),
        (30.8000, -97.5000),
        (31.5493, -97.1467),
        (32.2000, -96.9500),
        (32.7767, -96.7970),
    ]
    return RouteResult(
        distance_miles=195.0,
        duration_seconds=10800.0,
        coordinates=coords,
        geometry={
            "type": "LineString",
            "coordinates": [[lon, lat] for lat, lon in coords],
        },
    )


class RouteAPITests(APITestCase):
    def setUp(self):
        reset_station_index()
        FuelStation.objects.create(
            opis_id=1001,
            name="AUSTIN TRAVEL CENTER",
            address="I-35 EXIT 230",
            city="Austin",
            state="TX",
            rack_id=10,
            retail_price=Decimal("3.1990"),
            latitude=30.27,
            longitude=-97.74,
        )
        FuelStation.objects.create(
            opis_id=1002,
            name="WACO FUEL STOP",
            address="I-35 EXIT 335",
            city="Waco",
            state="TX",
            rack_id=10,
            retail_price=Decimal("2.7990"),
            latitude=31.55,
            longitude=-97.15,
        )

    def tearDown(self):
        reset_station_index()

    @patch("routing.views.fetch_driving_route", return_value=_mock_austin_to_dallas_route())
    def test_post_route_returns_optimal_stop_and_cost(self, mock_route):
        resp = self.client.post(
            "/api/route/",
            {"start": "Austin, TX", "finish": "Dallas, TX"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        self.assertEqual(data["route"]["distance_miles"], 195.0)
        self.assertEqual(data["fuel_summary"]["stops_count"], 1)
        self.assertEqual(data["fuel_stops"][0]["opis_id"], 1002)
        self.assertAlmostEqual(data["fuel_summary"]["total_gallons"], 19.5, places=2)
        self.assertAlmostEqual(data["fuel_summary"]["total_fuel_cost_usd"], 54.58, places=2)
        self.assertIn("/map/?", data["map_url"])
        mock_route.assert_called_once()

    @patch("routing.views.fetch_driving_route", return_value=_mock_austin_to_dallas_route())
    def test_get_route_accepts_query_params(self, _mock_route):
        resp = self.client.get("/api/route/?start=Austin,+TX&finish=Dallas,+TX")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["fuel_stops"][0]["city"], "Waco")

    def test_rejects_same_start_and_finish(self):
        resp = self.client.post(
            "/api/route/",
            {"start": "Austin, TX", "finish": "austin, tx"},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)

    def test_rejects_coordinates_outside_us(self):
        resp = self.client.post(
            "/api/route/",
            {"start": "48.8566, 2.3522", "finish": "Austin, TX"},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("outside the United States", resp.json()["error"])

    @patch("routing.views.fetch_driving_route", side_effect=RoutingServiceError("OSRM timeout"))
    def test_returns_502_when_routing_provider_fails(self, _mock_route):
        resp = self.client.post(
            "/api/route/",
            {"start": "Austin, TX", "finish": "Dallas, TX"},
            format="json",
        )
        self.assertEqual(resp.status_code, 502)
        self.assertIn("OSRM timeout", resp.json()["error"])

    def test_map_views_render_successfully(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        resp = self.client.get("/map/?start=Austin,+TX&finish=Dallas,+TX")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Austin, TX")
