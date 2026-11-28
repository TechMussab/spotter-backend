"""
Routing engine service using OSRM (Open Source Routing Machine).
Provides multi-route generation with fallback strategies, timeouts, and retry logic.
"""

import time
import requests
import uuid
import math
import logging
from typing import TypedDict, List, Optional
from dataclasses import dataclass

logger = logging.getLogger(__name__)


class RouteStep(TypedDict):
    instruction: str
    road_name: str
    distance_miles: float
    duration_minutes: float


class RouteGeometry(TypedDict):
    type: str  # "LineString"
    coordinates: List[List[float]]  # [[lon, lat], ...]


class RouteOption(TypedDict):
    id: str
    label: str
    distance_miles: float
    duration_hours: float
    geometry: RouteGeometry
    steps: List[RouteStep]


class RoutingError(Exception):
    """Raised when routing fails."""
    pass


class RoutingServiceUnavailable(Exception):
    """Raised when routing service is temporarily unavailable."""
    pass


@dataclass
class Coordinate:
    lat: float
    lon: float
    
    def to_osrm_string(self) -> str:
        """Format as lon,lat for OSRM."""
        return f"{self.lon},{self.lat}"


class RoutingEngine:
    """
    Routing engine using OSRM public API.
    Generates multiple route alternatives with fallback strategies.
    """
    
    BASE_URL = "https://router.project-osrm.org/route/v1/driving"
    ROUTE_LABELS = [
        "Primary Highway",
        "Northern Alternate", 
        "Southern Alternate",
        "Scenic Corridor",
        "Secondary Route",
    ]
    REQUEST_TIMEOUT = 30  # seconds
    MAX_RETRIES = 2
    RETRY_DELAY = 1.0  # seconds
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "SpotterTruckRouting/1.0",
            "Accept": "application/json",
        })
    
    def _make_request(self, url: str, params: dict) -> dict:
        """Make a request with retry logic."""
        last_exception = None
        
        for attempt in range(self.MAX_RETRIES + 1):
            try:
                response = self.session.get(
                    url,
                    params=params,
                    timeout=self.REQUEST_TIMEOUT,
                )
                
                # Handle rate limiting and server errors
                if response.status_code == 429:
                    logger.warning(f"OSRM rate limited, attempt {attempt + 1}")
                    if attempt < self.MAX_RETRIES:
                        time.sleep(self.RETRY_DELAY * (attempt + 1))
                        continue
                    raise RoutingServiceUnavailable(
                        "Routing service rate limited. Please try again later."
                    )
                
                if response.status_code >= 500:
                    logger.warning(f"OSRM server error {response.status_code}, attempt {attempt + 1}")
                    if attempt < self.MAX_RETRIES:
                        time.sleep(self.RETRY_DELAY * (attempt + 1))
                        continue
                    raise RoutingServiceUnavailable(
                        "Routing service temporarily unavailable. Please try again later."
                    )
                
                response.raise_for_status()
                return response.json()
                
            except requests.exceptions.Timeout as e:
                last_exception = e
                logger.warning(f"OSRM timeout, attempt {attempt + 1}")
                if attempt < self.MAX_RETRIES:
                    time.sleep(self.RETRY_DELAY)
                    continue
                    
            except requests.exceptions.ConnectionError as e:
                last_exception = e
                logger.warning(f"OSRM connection error, attempt {attempt + 1}")
                if attempt < self.MAX_RETRIES:
                    time.sleep(self.RETRY_DELAY)
                    continue
        
        raise RoutingServiceUnavailable(
            f"Routing service unavailable after {self.MAX_RETRIES + 1} attempts: {str(last_exception)}"
        )
    
    def _fetch_osrm_route(
        self,
        coordinates: List[Coordinate],
        alternatives: bool = True,
    ) -> dict:
        """
        Fetch route(s) from OSRM API.
        
        Args:
            coordinates: List of coordinates (at least 2: origin and destination)
            alternatives: Whether to request alternative routes
            
        Returns:
            OSRM API response as dict
        """
        coords_string = ";".join(c.to_osrm_string() for c in coordinates)
        url = f"{self.BASE_URL}/{coords_string}"
        
        params = {
            "overview": "full",
            "geometries": "geojson",
            "steps": "true",
            "alternatives": "true" if alternatives else "false",
        }
        
        data = self._make_request(url, params)
        
        if data.get("code") != "Ok":
            message = data.get("message", "Unknown routing error")
            raise RoutingError(f"OSRM error: {message}")
        
        return data
    
    def _parse_route(self, osrm_route: dict, label: str) -> RouteOption:
        """Parse an OSRM route into our RouteOption format."""
        # Convert meters to miles, seconds to hours
        distance_miles = osrm_route["distance"] / 1609.344
        duration_hours = osrm_route["duration"] / 3600
        
        # Apply truck speed factor (trucks are slower than cars)
        # OSRM uses car speeds, so we adjust for typical truck speeds
        truck_speed_factor = 1.15  # Trucks take ~15% longer
        duration_hours *= truck_speed_factor
        
        # Parse steps
        steps: List[RouteStep] = []
        for leg in osrm_route.get("legs", []):
            for step in leg.get("steps", []):
                # Get road name from intersections or maneuver
                road_name = step.get("name", "") or step.get("ref", "") or "Unnamed road"
                
                # Build instruction from maneuver
                maneuver = step.get("maneuver", {})
                maneuver_type = maneuver.get("type", "continue")
                modifier = maneuver.get("modifier", "")
                
                if maneuver_type == "depart":
                    instruction = f"Depart on {road_name}"
                elif maneuver_type == "arrive":
                    instruction = "Arrive at destination"
                elif maneuver_type == "turn":
                    instruction = f"Turn {modifier} onto {road_name}"
                elif maneuver_type == "merge":
                    instruction = f"Merge onto {road_name}"
                elif maneuver_type == "fork":
                    instruction = f"Take the {modifier} fork onto {road_name}"
                elif maneuver_type == "off ramp":
                    instruction = f"Take exit onto {road_name}"
                elif maneuver_type == "on ramp":
                    instruction = f"Take ramp onto {road_name}"
                else:
                    instruction = f"Continue on {road_name}"
                
                steps.append({
                    "instruction": instruction,
                    "road_name": road_name,
                    "distance_miles": step.get("distance", 0) / 1609.344,
                    "duration_minutes": (step.get("duration", 0) / 60) * truck_speed_factor,
                })
        
        return {
            "id": str(uuid.uuid4()),
            "label": label,
            "distance_miles": round(distance_miles, 2),
            "duration_hours": round(duration_hours, 2),
            "geometry": osrm_route["geometry"],
            "steps": steps,
        }
    
    def _generate_waypoint_offset(
        self,
        origin: Coordinate,
        destination: Coordinate,
        offset_direction: str,  # "north" or "south"
        offset_factor: float = 0.15,
    ) -> Coordinate:
        """
        Generate an intermediate waypoint offset from the direct path.
        Used to force alternative routes when OSRM doesn't provide enough.
        """
        # Calculate midpoint
        mid_lat = (origin.lat + destination.lat) / 2
        mid_lon = (origin.lon + destination.lon) / 2
        
        # Calculate perpendicular offset
        # The offset is perpendicular to the origin-destination line
        delta_lat = destination.lat - origin.lat
        delta_lon = destination.lon - origin.lon
        
        # Calculate distance for scaling
        distance = math.sqrt(delta_lat ** 2 + delta_lon ** 2)
        
        # Perpendicular vector (rotated 90 degrees)
        if offset_direction == "north":
            perp_lat = -delta_lon / distance * offset_factor
            perp_lon = delta_lat / distance * offset_factor
        else:  # south
            perp_lat = delta_lon / distance * offset_factor
            perp_lon = -delta_lat / distance * offset_factor
        
        # Scale based on overall distance
        scale = distance * 0.5  # Offset proportional to route length
        
        return Coordinate(
            lat=mid_lat + perp_lat * scale,
            lon=mid_lon + perp_lon * scale,
        )
    
    def get_routes(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        num_routes: int = 3,
    ) -> List[RouteOption]:
        """
        Get multiple route options between origin and destination.
        
        Uses OSRM alternatives and falls back to waypoint perturbation
        if fewer than requested routes are returned.
        
        Args:
            origin_lat: Origin latitude
            origin_lon: Origin longitude
            dest_lat: Destination latitude
            dest_lon: Destination longitude
            num_routes: Target number of routes (default 3)
            
        Returns:
            List of RouteOption dicts
        """
        origin = Coordinate(lat=origin_lat, lon=origin_lon)
        destination = Coordinate(lat=dest_lat, lon=dest_lon)
        
        routes: List[RouteOption] = []
        used_labels = set()
        
        # First, try to get alternatives from OSRM directly
        try:
            osrm_data = self._fetch_osrm_route([origin, destination], alternatives=True)
            osrm_routes = osrm_data.get("routes", [])
            
            for i, osrm_route in enumerate(osrm_routes[:num_routes]):
                label = self.ROUTE_LABELS[i] if i < len(self.ROUTE_LABELS) else f"Route {i + 1}"
                used_labels.add(label)
                routes.append(self._parse_route(osrm_route, label))
        except (RoutingError, RoutingServiceUnavailable) as e:
            # If main request fails, try waypoint routes
            logger.warning(f"Primary OSRM request failed: {e}")
        
        # If we don't have enough routes, use waypoint perturbation
        if len(routes) < num_routes:
            # Try northern waypoint
            if len(routes) < num_routes and "Northern Alternate" not in used_labels:
                try:
                    north_waypoint = self._generate_waypoint_offset(
                        origin, destination, "north", 0.12
                    )
                    osrm_data = self._fetch_osrm_route(
                        [origin, north_waypoint, destination],
                        alternatives=False,
                    )
                    if osrm_data.get("routes"):
                        route = self._parse_route(
                            osrm_data["routes"][0],
                            "Northern Alternate"
                        )
                        # Only add if significantly different from existing routes
                        if self._is_distinct_route(route, routes):
                            routes.append(route)
                            used_labels.add("Northern Alternate")
                except (RoutingError, RoutingServiceUnavailable) as e:
                    logger.warning(f"Northern waypoint route failed: {e}")
            
            # Try southern waypoint
            if len(routes) < num_routes and "Southern Alternate" not in used_labels:
                try:
                    south_waypoint = self._generate_waypoint_offset(
                        origin, destination, "south", 0.12
                    )
                    osrm_data = self._fetch_osrm_route(
                        [origin, south_waypoint, destination],
                        alternatives=False,
                    )
                    if osrm_data.get("routes"):
                        route = self._parse_route(
                            osrm_data["routes"][0],
                            "Southern Alternate"
                        )
                        if self._is_distinct_route(route, routes):
                            routes.append(route)
                            used_labels.add("Southern Alternate")
                except (RoutingError, RoutingServiceUnavailable) as e:
                    logger.warning(f"Southern waypoint route failed: {e}")
        
        # Additional fallback: different offset factors
        offset_configs = [
            ("north", 0.20, "Scenic Corridor"),
            ("south", 0.20, "Secondary Route"),
        ]
        
        for direction, factor, label in offset_configs:
            if len(routes) >= num_routes:
                break
            if label in used_labels:
                continue
                
            try:
                waypoint = self._generate_waypoint_offset(
                    origin, destination, direction, factor
                )
                osrm_data = self._fetch_osrm_route(
                    [origin, waypoint, destination],
                    alternatives=False,
                )
                if osrm_data.get("routes"):
                    route = self._parse_route(osrm_data["routes"][0], label)
                    if self._is_distinct_route(route, routes):
                        routes.append(route)
                        used_labels.add(label)
            except (RoutingError, RoutingServiceUnavailable) as e:
                logger.warning(f"Fallback waypoint route failed: {e}")
        
        if not routes:
            raise RoutingError("Failed to generate any routes between the locations")
        
        # Sort by duration (fastest first)
        routes.sort(key=lambda r: r["duration_hours"])
        
        # Re-label after sorting
        for i, route in enumerate(routes):
            if i == 0:
                route["label"] = "Primary Highway"
            elif i < len(self.ROUTE_LABELS):
                # Keep existing label if it's not "Primary Highway"
                if route["label"] == "Primary Highway":
                    route["label"] = self.ROUTE_LABELS[i]
        
        return routes[:num_routes]
    
    def _is_distinct_route(
        self,
        new_route: RouteOption,
        existing_routes: List[RouteOption],
        distance_threshold: float = 0.05,  # 5% difference
    ) -> bool:
        """
        Check if a route is sufficiently different from existing routes.
        Uses distance as a simple heuristic.
        """
        for existing in existing_routes:
            distance_diff = abs(
                new_route["distance_miles"] - existing["distance_miles"]
            ) / max(existing["distance_miles"], 1)
            
            if distance_diff < distance_threshold:
                return False
        
        return True


# Module-level singleton
_routing_engine = None


def get_routing_engine() -> RoutingEngine:
    """Get or create the routing engine singleton."""
    global _routing_engine
    if _routing_engine is None:
        _routing_engine = RoutingEngine()
    return _routing_engine


def get_routes(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    num_routes: int = 3,
) -> List[RouteOption]:
    """
    Convenience function to get routes.
    
    Args:
        origin_lat, origin_lon: Origin coordinates
        dest_lat, dest_lon: Destination coordinates
        num_routes: Target number of routes
        
    Returns:
        List of RouteOption dicts
    """
    return get_routing_engine().get_routes(
        origin_lat, origin_lon, dest_lat, dest_lon, num_routes
    )
