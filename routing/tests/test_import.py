from decimal import Decimal
from pathlib import Path
import tempfile

from django.test import SimpleTestCase

from routing.management.commands.load_fuel_prices import parse_fuel_csv
from routing.services.us_places import normalize_city_key


SAMPLE_CSV = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
105,TA SAGINAW,"I-75, EXIT 144-B",Bridgeport   ,MI,260,3.429
105,TA SAGINAW,"I-75, EXIT 144-B",Bridgeport   ,MI,260,3.269
999,CANADIAN STOP,HWY 401,Toronto,ON,100,4.100
200,PILOT #1,"I-10",Austin,TX,500,2.899
201,BAD PRICE,"I-10",Austin,TX,500,-1.00
"""


class CsvImportTests(SimpleTestCase):
    def test_parse_filters_non_us_and_keeps_lowest_opis_price(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_file = Path(tmpdir) / "prices.csv"
            csv_file.write_text(SAMPLE_CSV, encoding="utf-8")

            records, skipped = parse_fuel_csv(csv_file)

        self.assertEqual(skipped, 2)
        self.assertEqual(len(records), 2)

        by_id = {r["opis_id"]: r for r in records}
        self.assertEqual(by_id[105]["city"], "Bridgeport")
        self.assertEqual(by_id[105]["retail_price"], Decimal("3.2690"))
        self.assertEqual(by_id[200]["state"], "TX")

    def test_normalize_city_key_handles_spacing_hyphens_and_prefixes(self):
        self.assertEqual(normalize_city_key("Winston Salem"), normalize_city_key("Winston-Salem"))
        self.assertEqual(normalize_city_key("De Forest"), normalize_city_key("Deforest"))
        self.assertEqual(normalize_city_key("St. Louis"), normalize_city_key("Saint Louis"))
        self.assertEqual(normalize_city_key("Mt. Jackson"), normalize_city_key("Mount Jackson"))
