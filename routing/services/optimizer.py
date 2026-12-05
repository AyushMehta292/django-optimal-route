from dataclasses import dataclass

from .spatial import RouteStation, get_station_index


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
    corridor_miles_used: float = 15.0


def _prune_collocated_stations(stations: list[RouteStation], bucket_miles: float = 2.0) -> list[RouteStation]:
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
    min_stop_spacing_miles: float = 100.0,
    corridor_miles_used: float = 15.0,
) -> FuelPlan:
    """
    Compute minimum-cost fuel stops along a 1D route using greedy lookahead.

    Every mile of the trip (total_distance_miles / mpg gallons) is accounted for:
    - For routes within a single tank (<= max_range_miles), refuel once at the cheapest
      station along the route.
    - For multi-tank routes:
        * Start at the cheapest station near the origin (first 50 miles).
        * At each stop i, look ahead within max_range_miles for a cheaper station j.
          If found, buy just enough fuel to reach j.
        * Otherwise, fill the tank (or just enough to finish) and advance to the cheapest
          reachable station in the second half of the tank's range so we avoid micro-stops.
    """
    if total_distance_miles <= 0:
        return FuelPlan(
            stops=[],
            total_gallons=0.0,
            total_cost_usd=0.0,
            average_price_per_gallon=0.0,
            corridor_miles_used=corridor_miles_used,
        )

    candidates = _prune_collocated_stations(
        [s for s in stations if 0.0 <= s.mile_marker <= total_distance_miles]
    )
    if not candidates:
        raise UnreachableRouteError("No fuel stations found along this route.")

    # Single-tank trip: pick the cheapest station along the corridor.
    if total_distance_miles <= max_range_miles:
        best = min(candidates, key=lambda s: (s.retail_price, s.distance_from_route_miles))
        gallons = round(total_distance_miles / mpg, 3)
        cost = round(gallons * best.retail_price, 2)
        return FuelPlan(
            stops=[FuelStop(station=best, gallons_to_fill=gallons, cost_usd=cost)],
            total_gallons=gallons,
            total_cost_usd=cost,
            average_price_per_gallon=round(best.retail_price, 4),
            corridor_miles_used=corridor_miles_used,
        )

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
    # Negative initial fuel_miles accounts for the short leg from mile 0 to the opening stop.
    fuel_miles = -candidates[curr_idx].mile_marker
    n = len(candidates)

    while True:
        curr = candidates[curr_idx]
        remaining_to_dest = total_distance_miles - curr.mile_marker

        effective_tank_miles = max_range_miles if fuel_miles >= 0 else max_range_miles + fuel_miles
        if effective_tank_miles <= 0:
            raise UnreachableRouteError(
                "Starting station is too far from route origin to refuel within tank capacity."
            )

        cheaper_idx = None
        preferred_ahead_idx = None
        fallback_ahead_idx = None
        min_advance = min(min_stop_spacing_miles, effective_tank_miles * 0.5)

        for j in range(curr_idx + 1, n):
            dist = candidates[j].mile_marker - curr.mile_marker
            if dist > effective_tank_miles:
                break

            price_j = candidates[j].retail_price
            if cheaper_idx is None and price_j < curr.retail_price:
                # Avoid hopping a few miles for a 1-cent dip unless it is a meaningful savings.
                if dist >= min_advance or (curr.retail_price - price_j) >= 0.05:
                    cheaper_idx = j
                    break

            if dist >= effective_tank_miles * 0.5:
                if (
                    preferred_ahead_idx is None
                    or price_j < candidates[preferred_ahead_idx].retail_price
                ):
                    preferred_ahead_idx = j

            if (
                fallback_ahead_idx is None
                or price_j < candidates[fallback_ahead_idx].retail_price
            ):
                fallback_ahead_idx = j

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

        next_idx = preferred_ahead_idx if preferred_ahead_idx is not None else fallback_ahead_idx
        if next_idx is None:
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

        dist_to_next = candidates[next_idx].mile_marker - curr.mile_marker
        fuel_miles -= dist_to_next
        curr_idx = next_idx

    total_gallons = round(sum(s.gallons_to_fill for s in stops), 3)
    total_cost = round(sum(s.cost_usd for s in stops), 2)
    avg_price = round(total_cost / total_gallons, 4) if total_gallons > 0 else 0.0

    return FuelPlan(
        stops=stops,
        total_gallons=total_gallons,
        total_cost_usd=total_cost,
        average_price_per_gallon=avg_price,
        corridor_miles_used=corridor_miles_used,
    )


def plan_fuel_for_route(
    coordinates: list[tuple[float, float]],
    total_distance_miles: float,
    max_range_miles: float = 500.0,
    mpg: float = 10.0,
    base_corridor_miles: float = 15.0,
) -> FuelPlan:
    """Find optimal fuel stops along a route, widening the corridor on sparse stretches if needed."""
    station_index = get_station_index()
    corridor_steps = [base_corridor_miles]
    for wider in (25.0, 40.0):
        if wider > base_corridor_miles:
            corridor_steps.append(wider)

    last_error: Exception | None = None
    for corridor in corridor_steps:
        candidates = station_index.find_along_route(
            coordinates=coordinates,
            total_distance_miles=total_distance_miles,
            corridor_miles=corridor,
        )
        try:
            return optimize_fuel_stops(
                stations=candidates,
                total_distance_miles=total_distance_miles,
                max_range_miles=max_range_miles,
                mpg=mpg,
                corridor_miles_used=corridor,
            )
        except UnreachableRouteError as exc:
            last_error = exc

    raise last_error or UnreachableRouteError("Unable to plan fuel stops for this route.")
