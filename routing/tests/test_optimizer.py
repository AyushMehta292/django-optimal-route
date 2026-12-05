from django.test import SimpleTestCase

from routing.services.optimizer import UnreachableRouteError, optimize_fuel_stops
from routing.services.spatial import RouteStation


def _make_station(opis_id: int, mile: float, price: float) -> RouteStation:
    return RouteStation(
        opis_id=opis_id,
        name=f"Station {opis_id}",
        address="I-80",
        city="Town",
        state="TX",
        retail_price=price,
        latitude=32.0,
        longitude=-97.0,
        mile_marker=mile,
        distance_from_route_miles=0.5,
    )


class FuelOptimizerTests(SimpleTestCase):
    def test_short_route_picks_single_cheapest_station(self):
        stations = [
            _make_station(1, 20.0, 3.40),
            _make_station(2, 120.0, 2.80),
            _make_station(3, 210.0, 3.10),
        ]
        plan = optimize_fuel_stops(stations, total_distance_miles=250.0, max_range_miles=500.0, mpg=10.0)

        self.assertEqual(len(plan.stops), 1)
        self.assertEqual(plan.stops[0].station.opis_id, 2)
        self.assertAlmostEqual(plan.total_gallons, 25.0, places=2)
        self.assertAlmostEqual(plan.total_cost_usd, 70.0, places=2)

    def test_multi_stop_partial_fill_to_cheaper_station_then_full_tank(self):
        # 900 mile trip (90 gal total):
        # Start at mi 10 ($3.50) -> buy just enough to reach cheaper mi 300 ($2.50) = 30 gal
        # At mi 300 ($2.50, cheapest in range) -> fill full 50 gal, drive to mi 750 ($3.20) with 5 gal left
        # At mi 750 ($3.20) -> 150 mi left (15 gal needed), 5 gal in tank -> buy 10 gal
        stations = [
            _make_station(1, 10.0, 3.50),
            _make_station(2, 300.0, 2.50),
            _make_station(3, 750.0, 3.20),
        ]
        plan = optimize_fuel_stops(stations, total_distance_miles=900.0, max_range_miles=500.0, mpg=10.0)

        self.assertEqual([s.station.opis_id for s in plan.stops], [1, 2, 3])
        self.assertAlmostEqual(plan.stops[0].gallons_to_fill, 30.0, places=2)
        self.assertAlmostEqual(plan.stops[1].gallons_to_fill, 50.0, places=2)
        self.assertAlmostEqual(plan.stops[2].gallons_to_fill, 10.0, places=2)
        self.assertAlmostEqual(plan.total_gallons, 90.0, places=2)
        self.assertAlmostEqual(plan.total_cost_usd, 30 * 3.50 + 50 * 2.50 + 10 * 3.20, places=2)

    def test_raises_unreachable_when_gap_exceeds_vehicle_range(self):
        stations = [
            _make_station(1, 10.0, 3.00),
            _make_station(2, 650.0, 3.00),
        ]
        with self.assertRaises(UnreachableRouteError):
            optimize_fuel_stops(stations, total_distance_miles=800.0, max_range_miles=500.0, mpg=10.0)
