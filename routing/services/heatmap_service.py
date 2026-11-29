"""
Builds the weather heatmap: a grid of cells covering the trip corridor,
with risk for each hour 0–48.

Based on the reference implementation approach:
- Grid of square cells within ~30 miles of any route
- Each cell has weather/risk arrays for all 49 hours
- Frontend draws rectangles and recolors them as slider moves
"""

import math
import logging
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, TypedDict, Tuple, Set, Dict

from .weather_service import get_weather_service, WeatherServiceUnavailable, WeatherError
from .risk_engine import get_risk_engine

logger = logging.getLogger(__name__)

HEATMAP_HOURS = 48  # 0-48 inclusive = 49 values
CORRIDOR_RADIUS_MILES = 30
ANCHOR_SPACING_MILES = 10
MAX_CELLS = 300
CELL_SIZES_DEG = (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1.0)
MILES_PER_DEGREE_LAT = 69.0


@dataclass
class GeoPoint:
    lat: float
    lon: float


class HeatCell(TypedDict):
    lat: float
    lng: float
    risk_level: List[int]  # 49 values, one per hour
    wind_mph: List[float]
    rain_in_hr: List[float]
    snow_in_hr: List[float]


class HeatmapData(TypedDict):
    start_time: str
    hours: int
    cell_size_deg: float
    cells: List[HeatCell]


@dataclass
class CorridorGrid:
    cell_size_deg: float
    cells: List[GeoPoint]


def distance_miles(p1: GeoPoint, p2: GeoPoint) -> float:
    """Calculate distance between two points using Haversine formula."""
    R = 3958.8  # Earth radius in miles
    lat1, lon1 = math.radians(p1.lat), math.radians(p1.lon)
    lat2, lon2 = math.radians(p2.lat), math.radians(p2.lon)
    
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    
    a = math.sin(dlat/2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(a))
    
    return R * c


def point_at_fraction(coords: List[List[float]], fraction: float) -> GeoPoint:
    """Get point at a fraction (0-1) along a polyline."""
    if not coords or len(coords) < 2:
        return GeoPoint(coords[0][1], coords[0][0]) if coords else GeoPoint(0, 0)
    
    if fraction <= 0:
        return GeoPoint(coords[0][1], coords[0][0])
    if fraction >= 1:
        return GeoPoint(coords[-1][1], coords[-1][0])
    
    # Calculate total length
    total_length = 0
    segments = []
    for i in range(len(coords) - 1):
        p1 = GeoPoint(coords[i][1], coords[i][0])
        p2 = GeoPoint(coords[i+1][1], coords[i+1][0])
        seg_len = distance_miles(p1, p2)
        segments.append((p1, p2, seg_len))
        total_length += seg_len
    
    target_dist = fraction * total_length
    cumulative = 0
    
    for p1, p2, seg_len in segments:
        if cumulative + seg_len >= target_dist:
            # Interpolate within this segment
            seg_fraction = (target_dist - cumulative) / seg_len if seg_len > 0 else 0
            return GeoPoint(
                p1.lat + (p2.lat - p1.lat) * seg_fraction,
                p1.lon + (p2.lon - p1.lon) * seg_fraction
            )
        cumulative += seg_len
    
    return GeoPoint(coords[-1][1], coords[-1][0])


def sample_points_along(coords: List[List[float]], count: int) -> List[GeoPoint]:
    """
    Evenly spaced points (count + 1, including both ends) along a polyline.

    Measures the polyline once and binary-searches each target distance,
    instead of re-measuring the whole line for every point.
    """
    if not coords:
        return []
    if len(coords) < 2:
        return [GeoPoint(coords[0][1], coords[0][0])] * (count + 1)

    cumulative = [0.0]
    for i in range(len(coords) - 1):
        cumulative.append(cumulative[-1] + distance_miles(
            GeoPoint(coords[i][1], coords[i][0]),
            GeoPoint(coords[i + 1][1], coords[i + 1][0]),
        ))
    total = cumulative[-1]

    points: List[GeoPoint] = []
    for i in range(count + 1):
        target = total * i / count
        seg = min(max(bisect_right(cumulative, target) - 1, 0), len(coords) - 2)
        seg_len = cumulative[seg + 1] - cumulative[seg]
        frac = (target - cumulative[seg]) / seg_len if seg_len > 0 else 0.0
        frac = min(max(frac, 0.0), 1.0)
        points.append(GeoPoint(
            coords[seg][1] + (coords[seg + 1][1] - coords[seg][1]) * frac,
            coords[seg][0] + (coords[seg + 1][0] - coords[seg][0]) * frac,
        ))
    return points


def build_corridor_grid(routes: List[dict]) -> CorridorGrid:
    """
    Build a grid of cells covering the corridor around all routes.
    Short trips get small cells (more detail); long trips get bigger cells.
    """
    # Sample anchor points along all routes
    anchors: List[GeoPoint] = []
    
    for route in routes:
        coords = route.get("geometry", {}).get("coordinates", [])
        if not coords:
            continue
            
        # Calculate total route length
        total_miles = route.get("distance_miles", 0) or 100
        
        # Sample every ANCHOR_SPACING_MILES
        num_anchors = max(2, int(total_miles / ANCHOR_SPACING_MILES))
        anchors.extend(sample_points_along(coords, num_anchors))
    
    if not anchors:
        return CorridorGrid(0.2, [])
    
    # Find the smallest cell size that keeps us under MAX_CELLS
    for size in CELL_SIZES_DEG:
        cells = cells_near(anchors, size)
        if len(cells) <= MAX_CELLS:
            return CorridorGrid(size, cells)
    
    # If still too many, subsample
    cells = cells_near(anchors, CELL_SIZES_DEG[-1])
    step = math.ceil(len(cells) / MAX_CELLS)
    return CorridorGrid(CELL_SIZES_DEG[-1], cells[::step])


def cells_near(anchors: List[GeoPoint], size: float) -> List[GeoPoint]:
    """Find all grid cells within CORRIDOR_RADIUS_MILES of any anchor."""
    reach_miles = CORRIDOR_RADIUS_MILES + size * MILES_PER_DEGREE_LAT / 2
    reach_lat = reach_miles / MILES_PER_DEGREE_LAT
    found: Set[Tuple[int, int]] = set()
    
    for anchor in anchors:
        reach_lng = reach_lat / max(math.cos(math.radians(anchor.lat)), 0.2)
        
        for row in range(
            math.floor((anchor.lat - reach_lat) / size),
            math.floor((anchor.lat + reach_lat) / size) + 1
        ):
            for col in range(
                math.floor((anchor.lon - reach_lng) / size),
                math.floor((anchor.lon + reach_lng) / size) + 1
            ):
                if (row, col) not in found:
                    center = cell_center(row, col, size)
                    if distance_miles(center, anchor) <= reach_miles:
                        found.add((row, col))
    
    # Fill gaps between routes
    found = fill_enclosed_gaps(found)
    
    return [cell_center(row, col, size) for row, col in sorted(found)]


def fill_enclosed_gaps(found: Set[Tuple[int, int]]) -> Set[Tuple[int, int]]:
    """
    Adds empty cells that have corridor cells on all four sides,
    so the land between two routes that split apart is covered.
    """
    row_spans: Dict[int, Tuple[int, int]] = {}
    col_spans: Dict[int, Tuple[int, int]] = {}
    
    for row, col in found:
        first, last = row_spans.get(row, (col, col))
        row_spans[row] = (min(first, col), max(last, col))
        first, last = col_spans.get(col, (row, row))
        col_spans[col] = (min(first, row), max(last, row))
    
    filled = set(found)
    for row, (first_col, last_col) in row_spans.items():
        for col in range(first_col, last_col + 1):
            first_row, last_row = col_spans.get(col, (row + 1, row - 1))
            if first_row <= row <= last_row:
                filled.add((row, col))
    
    return filled


def cell_center(row: int, col: int, size: float) -> GeoPoint:
    """Get the center point of a grid cell."""
    return GeoPoint(
        round((row + 0.5) * size, 4),
        round((col + 0.5) * size, 4)
    )


def build_heatmap(
    routes: List[dict],
    departure_time: datetime,
    load_weight_lbs: int,
) -> HeatmapData:
    """
    Build the heatmap grid with weather/risk data for all 49 hours.
    
    Args:
        routes: List of route dicts with geometry
        departure_time: Trip departure time
        load_weight_lbs: Load weight for risk calculation
        
    Returns:
        HeatmapData with cells containing hourly risk/weather arrays
    """
    # Ensure timezone-aware
    if departure_time.tzinfo is None:
        departure_time = departure_time.replace(tzinfo=timezone.utc)
    
    # Build the corridor grid
    grid = build_corridor_grid(routes)
    
    if not grid.cells:
        return {
            "start_time": departure_time.isoformat(),
            "hours": HEATMAP_HOURS,
            "cell_size_deg": 0.2,
            "cells": [],
        }
    
    logger.info(f"Building heatmap with {len(grid.cells)} cells at {grid.cell_size_deg}° resolution")
    
    # Get weather service and risk engine
    weather_service = get_weather_service()
    risk_engine = get_risk_engine()

    # Hourly data is requested in UTC starting at midnight of the departure date,
    # so hour N of the response is start_midnight + N hours.
    departure_utc = departure_time.astimezone(timezone.utc)
    start_midnight = departure_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    start_date = start_midnight.strftime("%Y-%m-%d")
    end_date = (departure_utc + timedelta(hours=HEATMAP_HOURS + 24)).strftime("%Y-%m-%d")
    base_index = int(round((departure_utc - start_midnight).total_seconds() / 3600))

    # One batched, parallel fetch for every cell instead of one request per cell
    forecasts = weather_service.fetch_forecast_batch(
        [(c.lat, c.lon) for c in grid.cells], start_date, end_date
    )

    def value_at(series: list, index: int) -> float:
        """Series value at index, clamped to the available range; None -> 0."""
        if not series:
            return 0.0
        value = series[min(max(index, 0), len(series) - 1)]
        return float(value) if value is not None else 0.0

    cells: List[HeatCell] = []

    for center in grid.cells:
        forecast = forecasts.get((center.lat, center.lon))

        if forecast is None:
            logger.warning(f"No weather for cell ({center.lat}, {center.lon}); defaulting to Low")
            risk_levels = [1] * (HEATMAP_HOURS + 1)
            wind_values = [0.0] * (HEATMAP_HOURS + 1)
            rain_values = [0.0] * (HEATMAP_HOURS + 1)
            snow_values = [0.0] * (HEATMAP_HOURS + 1)
        else:
            hourly = forecast.get("hourly", {})
            winds = hourly.get("wind_speed_10m", [])
            rains = hourly.get("rain", [])
            snows = hourly.get("snowfall", [])

            risk_levels = []
            wind_values = []
            rain_values = []
            snow_values = []

            for hour_offset in range(HEATMAP_HOURS + 1):
                idx = base_index + hour_offset
                wind = value_at(winds, idx)
                rain_val = value_at(rains, idx)
                snow_val = value_at(snows, idx)

                wind_class = risk_engine.classify_wind(wind)
                rain_class = risk_engine.classify_rain(rain_val)
                snow_class = risk_engine.classify_snow(snow_val)

                base_risk = max(wind_class.risk_level, rain_class.risk_level, snow_class.risk_level)
                final_risk, _, _ = risk_engine.apply_load_rules(wind, load_weight_lbs, base_risk)

                risk_levels.append(int(final_risk))
                wind_values.append(round(wind))
                rain_values.append(round(rain_val, 2))
                snow_values.append(round(snow_val, 1))

        cells.append({
            "lat": center.lat,
            "lng": center.lon,
            "risk_level": risk_levels,
            "wind_mph": wind_values,
            "rain_in_hr": rain_values,
            "snow_in_hr": snow_values,
        })

    return {
        "start_time": departure_time.isoformat(),
        "hours": HEATMAP_HOURS,
        "cell_size_deg": grid.cell_size_deg,
        "cells": cells,
    }
