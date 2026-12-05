from django.test import SimpleTestCase

from routing.services.spatial import (
    StationRecord,
    StationSpatialIndex,
    compute_cumulative_miles,
)


class SpatialIndexTests(SimpleTestCase):
    def test_cumulative_miles_scales_to_target_total(self):
        coords = [(30.0, -97.0), (31.0, -97.0), (32.0, -97.0)]
        cum = compute_cumulative_miles(coords, target_total_miles=150.0)
        self.assertAlmostEqual(cum[0], 0.0, places=5)
        self.assertAlmostEqual(cum[-1], 150.0, places=5)
        self.assertTrue(cum[1] > 0.0 and cum[1] < 150.0)

    def test_corridor_filter_excludes_distant_stations_and_orders_by_milepost(self):
        stations = [
            StationRecord(1, "Near Start", "I-35", "Austin", "TX", 3.10, 30.27, -97.74),
            StationRecord(2, "Mid Route", "I-35", "Waco", "TX", 2.85, 31.55, -97.15),
            StationRecord(3, "Way Off Route", "I-10", "El Paso", "TX", 2.50, 31.76, -106.48),
        ]
        index = StationSpatialIndex(stations)

        route_coords = [
            (30.2672, -97.7431),
            (31.0000, -97.4500),
            (31.5493, -97.1467),
            (32.7767, -96.7970),
        ]
        hits = index.find_along_route(route_coords, total_distance_miles=195.0, corridor_miles=15.0)
        opis_ids = [h.opis_id for h in hits]

        self.assertEqual(opis_ids, [1, 2])
        self.assertLess(hits[0].mile_marker, hits[1].mile_marker)
        self.assertLessEqual(hits[0].distance_from_route_miles, 15.0)
