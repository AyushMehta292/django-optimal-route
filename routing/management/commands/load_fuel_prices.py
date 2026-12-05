import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from routing.models import FuelStation
from routing.services.us_places import lookup_city_coords

US_STATES = frozenset({
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "DC",
})

DEFAULT_CSV_PATH = Path(settings.BASE_DIR) / "data" / "fuel-prices-for-be-assessment.csv"


def parse_fuel_csv(csv_path: Path) -> tuple[list[dict], int]:
    """Read and deduplicate US truck stops by OPIS ID, keeping the lowest retail price."""
    by_opis: dict[int, dict] = {}
    skipped = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            state = (row.get("State") or "").strip().upper()
            if state not in US_STATES:
                skipped += 1
                continue

            try:
                opis_id = int((row.get("OPIS Truckstop ID") or "").strip())
                price = Decimal((row.get("Retail Price") or "").strip()).quantize(Decimal("0.0001"))
            except (ValueError, InvalidOperation):
                skipped += 1
                continue

            if price <= 0:
                skipped += 1
                continue

            rack_raw = (row.get("Rack ID") or "").strip()
            rack_id = int(rack_raw) if rack_raw.isdigit() else None

            existing = by_opis.get(opis_id)
            if existing is None or price < existing["retail_price"]:
                by_opis[opis_id] = {
                    "opis_id": opis_id,
                    "name": (row.get("Truckstop Name") or "").strip(),
                    "address": (row.get("Address") or "").strip(),
                    "city": (row.get("City") or "").strip(),
                    "state": state,
                    "rack_id": rack_id,
                    "retail_price": price,
                }

    return list(by_opis.values()), skipped


class Command(BaseCommand):
    help = "Load US fuel station prices from the OPIS CSV into the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv",
            type=str,
            default=str(DEFAULT_CSV_PATH),
            help="Path to the fuel prices CSV file.",
        )

    def handle(self, *args, **options):
        csv_path = Path(options["csv"])
        if not csv_path.exists():
            raise CommandError(f"CSV file not found: {csv_path}")

        records, skipped = parse_fuel_csv(csv_path)
        geocoded = 0
        stations = []
        for rec in records:
            coords = lookup_city_coords(rec["city"], rec["state"])
            if coords is not None:
                rec["latitude"], rec["longitude"] = coords
                geocoded += 1
            stations.append(FuelStation(**rec))

        with transaction.atomic():
            FuelStation.objects.bulk_create(
                stations,
                batch_size=500,
                update_conflicts=True,
                unique_fields=["opis_id"],
                update_fields=[
                    "name", "address", "city", "state",
                    "rack_id", "retail_price", "latitude", "longitude",
                ],
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(stations)} US fuel stations "
                f"({geocoded} geocoded, {len(stations) - geocoded} unmatched, {skipped} skipped)."
            )
        )
