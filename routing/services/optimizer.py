from dataclasses import dataclass

from .spatial import RouteStation


class UnreachableRouteError(Exception):
    pass


@dataclass(frozen=True)
class FuelStop:
    station: RouteStation
    gallons_to_fill: float
    cost_usd: float


@dataclass(frozen=True)
class FuelPlan:
    stops: list[FuelStop]
    total_gallons: float
    total_cost_usd: float
    average_price_per_gallon: float


def _prune_collocated_stations(stations: list[RouteStation], bucket_miles: float = 1.0) -> list[RouteStation]:
    """Keep the cheapest station within each narrow milepost bucket to avoid redundant lookahead checks."""
    if not stations:
        return []

    pruned: list[RouteStation] = []
    for st in sorted(stations, key=lambda s: (s.mile_marker, s.retail_price)):
        if pruned and (st.mile_marker - pruned[-1].mile_marker) < bucket_miles:
            if st.retail_price < pruned[-1].retail_price:
                pruned[-1] = st
        else:
            pruned.append(st)
    return pruned


def optimize_fuel_stops(
    stations: list[RouteStation],
    total_distance_miles: float,
    max_range_miles: float = 500.0,
    mpg: float = 10.0,
) -> FuelPlan:
    """
    Compute minimum-cost fuel stops along a 1D route using greedy lookahead.

    Every mile of the trip (total_distance_miles / mpg gallons) is accounted for:
    - Pick an initial fueling station near the start (cheapest within the opening window).
    - At each stop i:
        * Look ahead within max_range_miles for the first station j with price < price[i].
        * If found, buy just enough fuel to reach j.
        * Otherwise, fill up to tank capacity (or just enough to reach the destination)
          and advance to the cheapest reachable station ahead.
    """
    if total_distance_miles <= 0:
        return FuelPlan(stops=[], total_gallons=0.0, total_cost_usd=0.0, average_price_per_gallon=0.0)

    candidates = _prune_collocated_stations(
        [s for s in stations if 0.0 <= s.mile_marker <= total_distance_miles]
    )
    if not candidates:
        raise UnreachableRouteError("No fuel stations found along this route.")

    # Pick the cheapest station in the opening stretch so we start fueled without wasting range.
    opening_window = min(50.0, max_range_miles * 0.25, total_distance_miles)
    opening_candidates = [i for i, s in enumerate(candidates) if s.mile_marker <= opening_window]
    if opening_candidates:
        curr_idx = min(opening_candidates, key=lambda i: candidates[i].retail_price)
    else:
        if candidates[0].mile_marker > max_range_miles:
            raise UnreachableRouteError(
                f"First available station is {candidates[0].mile_marker:.1f} miles from start "
                f"(exceeds {max_range_miles:.0f}-mile range)."
            )
        curr_idx = 0

    stops: list[FuelStop] = []
    # Miles of fuel currently in tank when arriving at candidates[curr_idx].
    # At the opening stop, we also pay for the short leg from mile 0 to the first station.
    fuel_miles = -candidates[curr_idx].mile_marker
    n = len(candidates)

    while True:
        curr = candidates[curr_idx]
        remaining_to_dest = total_distance_miles - curr.mile_marker

        # Effective max onward range at the opening stop is reduced by mile 0 -> curr.mile_marker
        # so a single fill never exceeds tank capacity.
        effective_tank_miles = max_range_miles if fuel_miles >= 0 else max_range_miles + fuel_miles
        if effective_tank_miles <= 0:
            raise UnreachableRouteError("Starting station is too far from route origin to refuel within tank capacity.")

        # Scan all stations reachable from curr within effective_tank_miles.
        cheaper_idx = None
        cheapest_ahead_idx = None
        for j in range(curr_idx + 1, n):
            dist = candidates[j].mile_marker - curr.mile_marker
            if dist > effective_tank_miles:
                break
            if candidates[j].retail_price < curr.retail_price:
                cheaper_idx = j
                break
            if (
                cheapest_ahead_idx is None
                or candidates[j].retail_price < candidates[cheapest_ahead_idx].retail_price
            ):
                cheapest_ahead_idx = j

        if cheaper_idx is not None:
            needed_miles = candidates[cheaper_idx].mile_marker - curr.mile_marker
            buy_miles = max(0.0, needed_miles - fuel_miles)
            if buy_miles > 1e-6:
                gallons = buy_miles / mpg
                stops.append(
                    FuelStop(
                        station=curr,
                        gallons_to_fill=round(gallons, 3),
                        cost_usd=round(gallons * curr.retail_price, 2),
                    )
                )
                fuel_miles += buy_miles
            fuel_miles -= needed_miles
            curr_idx = cheaper_idx
            continue

        # No cheaper station in range: if destination is reachable, buy just enough to finish.
        if remaining_to_dest <= effective_tank_miles:
            buy_miles = max(0.0, remaining_to_dest - fuel_miles)
            if buy_miles > 1e-6:
                gallons = buy_miles / mpg
                stops.append(
                    FuelStop(
                        station=curr,
                        gallons_to_fill=round(gallons, 3),
                        cost_usd=round(gallons * curr.retail_price, 2),
                    )
                )
            break

        # Destination not yet reachable and curr is cheapest in range: fill full tank and head to cheapest ahead.
        if cheapest_ahead_idx is None:
            raise UnreachableRouteError(
                f"No reachable fuel stations within {max_range_miles:.0f} miles after mile {curr.mile_marker:.1f}."
            )

        buy_miles = max(0.0, effective_tank_miles - fuel_miles)
        if buy_miles > 1e-6:
            gallons = buy_miles / mpg
            stops.append(
                FuelStop(
                    station=curr,
                    gallons_to_fill=round(gallons, 3),
                    cost_usd=round(gallons * curr.retail_price, 2),
                )
            )
            fuel_miles += buy_miles

        dist_to_next = candidates[cheapest_ahead_idx].mile_marker - curr.mile_marker
        fuel_miles -= dist_to_next
        curr_idx = cheapest_ahead_idx

    total_gallons = round(sum(s.gallons_to_fill for s in stops), 3)
    total_cost = round(sum(s.cost_usd for s in stops), 2)
    avg_price = round(total_cost / total_gallons, 4) if total_gallons > 0 else 0.0

    return FuelPlan(
        stops=stops,
        total_gallons=total_gallons,
        total_cost_usd=total_cost,
        average_price_per_gallon=avg_price,
    )
