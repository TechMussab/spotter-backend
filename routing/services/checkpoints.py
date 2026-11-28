"""
Checkpoint sampling service.
Samples points along route polylines at regular intervals.
"""

import math
from datetime import datetime, timedelta
from typing import TypedDict, List, Optional
from .routing_engine import RouteOption


class Checkpoint(TypedDict):
    index: int
    lat: float
    lon: float
    cumulative_miles: float
    distance_along_route_miles: float
    elapsed_hours: float
    eta: str  # ISO 8601 format
    road_segment: Optional[str]


class CheckpointService:
    """
    Service for sampling checkpoints along route polylines.
    """
    
    # Average truck speed assumptions for different road types
    # We'll use the route's overall average speed for consistency
    
    @staticmethod
    def _haversine_distance(
        lat1: float, lon1: float,
        lat2: float, lon2: float,
    ) -> float:
        """
        Calculate the great-circle distance between two points in miles.
        
        Args:
            lat1, lon1: First point coordinates (degrees)
            lat2, lon2: Second point coordinates (degrees)
            
        Returns:
            Distance in miles
        """
        # Earth's radius in miles
        R = 3958.8
        
        # Convert to radians
        lat1_rad = math.radians(lat1)
        lat2_rad = math.radians(lat2)
        delta_lat = math.radians(lat2 - lat1)
        delta_lon = math.radians(lon2 - lon1)
        
        # Haversine formula
        a = (
            math.sin(delta_lat / 2) ** 2 +
            math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
        )
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        
        return R * c
    
    @staticmethod
    def _interpolate_point(
        lat1: float, lon1: float,
        lat2: float, lon2: float,
        fraction: float,
    ) -> tuple[float, float]:
        """
        Interpolate a point between two coordinates.
        
        Args:
            lat1, lon1: Start point
            lat2, lon2: End point
            fraction: Fraction along the segment (0 to 1)
            
        Returns:
            (lat, lon) tuple
        """
        lat = lat1 + (lat2 - lat1) * fraction
        lon = lon1 + (lon2 - lon1) * fraction
        return lat, lon
    
    def sample_checkpoints(
        self,
        route: RouteOption,
        interval_miles: int,
        departure_datetime: datetime,
    ) -> List[Checkpoint]:
        """
        Sample checkpoints along a route at regular intervals.
        
        Args:
            route: RouteOption containing geometry
            interval_miles: Distance between checkpoints (10, 25, or 50)
            departure_datetime: When the trip starts
            
        Returns:
            List of Checkpoint dicts
        """
        geometry = route["geometry"]
        coordinates = geometry["coordinates"]  # [[lon, lat], ...]
        
        if not coordinates:
            return []
        
        total_distance = route["distance_miles"]
        total_duration = route["duration_hours"]
        
        # Calculate average speed for this route
        avg_speed_mph = total_distance / total_duration if total_duration > 0 else 55
        
        checkpoints: List[Checkpoint] = []
        cumulative_distance = 0.0
        next_checkpoint_distance = 0.0  # Start with origin
        checkpoint_index = 0
        
        # Process each segment
        for i in range(len(coordinates)):
            current_lon, current_lat = coordinates[i]
            
            # Add checkpoint if we've reached the next interval
            while cumulative_distance >= next_checkpoint_distance:
                # Calculate elapsed time and ETA
                elapsed_hours = cumulative_distance / avg_speed_mph if avg_speed_mph > 0 else 0
                eta = departure_datetime + timedelta(hours=elapsed_hours)
                
                # Determine road segment (if available from steps)
                road_segment = self._find_road_segment(route, cumulative_distance)
                
                checkpoints.append({
                    "index": checkpoint_index,
                    "lat": round(current_lat, 6),
                    "lon": round(current_lon, 6),
                    "cumulative_miles": round(cumulative_distance, 2),
                    "distance_along_route_miles": round(cumulative_distance, 2),
                    "elapsed_hours": round(elapsed_hours, 2),
                    "eta": eta.isoformat(),
                    "road_segment": road_segment,
                })
                
                checkpoint_index += 1
                next_checkpoint_distance += interval_miles
                
                # Prevent infinite loop
                if next_checkpoint_distance > total_distance + interval_miles:
                    break
            
            # Calculate distance to next point
            if i < len(coordinates) - 1:
                next_lon, next_lat = coordinates[i + 1]
                segment_distance = self._haversine_distance(
                    current_lat, current_lon,
                    next_lat, next_lon
                )
                
                # Check if we need to interpolate checkpoints within this segment
                segment_start_distance = cumulative_distance
                segment_end_distance = cumulative_distance + segment_distance
                
                while next_checkpoint_distance < segment_end_distance:
                    if next_checkpoint_distance <= segment_start_distance:
                        next_checkpoint_distance += interval_miles
                        continue
                    
                    # Interpolate the checkpoint position
                    fraction = (
                        (next_checkpoint_distance - segment_start_distance) /
                        segment_distance
                    ) if segment_distance > 0 else 0
                    
                    interp_lat, interp_lon = self._interpolate_point(
                        current_lat, current_lon,
                        next_lat, next_lon,
                        fraction
                    )
                    
                    elapsed_hours = next_checkpoint_distance / avg_speed_mph if avg_speed_mph > 0 else 0
                    eta = departure_datetime + timedelta(hours=elapsed_hours)
                    road_segment = self._find_road_segment(route, next_checkpoint_distance)
                    
                    checkpoints.append({
                        "index": checkpoint_index,
                        "lat": round(interp_lat, 6),
                        "lon": round(interp_lon, 6),
                        "cumulative_miles": round(next_checkpoint_distance, 2),
                        "distance_along_route_miles": round(next_checkpoint_distance, 2),
                        "elapsed_hours": round(elapsed_hours, 2),
                        "eta": eta.isoformat(),
                        "road_segment": road_segment,
                    })
                    
                    checkpoint_index += 1
                    next_checkpoint_distance += interval_miles
                
                cumulative_distance += segment_distance
        
        # Always add the destination as the final checkpoint
        if coordinates:
            final_lon, final_lat = coordinates[-1]
            elapsed_hours = total_duration
            eta = departure_datetime + timedelta(hours=elapsed_hours)
            
            # Only add if not already at this position
            if not checkpoints or checkpoints[-1]["cumulative_miles"] < total_distance - 0.5:
                checkpoints.append({
                    "index": checkpoint_index,
                    "lat": round(final_lat, 6),
                    "lon": round(final_lon, 6),
                    "cumulative_miles": round(total_distance, 2),
                    "distance_along_route_miles": round(total_distance, 2),
                    "elapsed_hours": round(elapsed_hours, 2),
                    "eta": eta.isoformat(),
                    "road_segment": "Destination",
                })
        
        return checkpoints
    
    def _find_road_segment(
        self,
        route: RouteOption,
        distance_miles: float,
    ) -> Optional[str]:
        """
        Find the road name at a given distance along the route.
        """
        cumulative = 0.0
        for step in route.get("steps", []):
            cumulative += step["distance_miles"]
            if cumulative >= distance_miles:
                return step.get("road_name")
        
        # Return last road if past all steps
        if route.get("steps"):
            return route["steps"][-1].get("road_name")
        
        return None


# Module-level singleton
_checkpoint_service = None


def get_checkpoint_service() -> CheckpointService:
    """Get or create the checkpoint service singleton."""
    global _checkpoint_service
    if _checkpoint_service is None:
        _checkpoint_service = CheckpointService()
    return _checkpoint_service


def sample_checkpoints(
    route: RouteOption,
    interval_miles: int,
    departure_datetime: datetime,
) -> List[Checkpoint]:
    """
    Convenience function to sample checkpoints.
    
    Args:
        route: RouteOption with geometry
        interval_miles: Sampling interval (10, 25, or 50)
        departure_datetime: Trip start time
        
    Returns:
        List of Checkpoint dicts
    """
    return get_checkpoint_service().sample_checkpoints(
        route, interval_miles, departure_datetime
    )
