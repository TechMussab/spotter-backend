"""
Route scoring and aggregation service.
Calculates risk metrics and generates heatmap data for visualization.
"""

from typing import TypedDict, List, Optional
from dataclasses import dataclass
from datetime import datetime, timedelta

from .risk_engine import RiskLevel, CheckpointRiskResult


class RiskMileageBreakdown(TypedDict):
    """Mileage breakdown by risk tier."""
    low_miles: float
    moderate_miles: float
    high_miles: float
    severe_miles: float
    no_travel_miles: float
    total_miles: float


class HeatmapPoint(TypedDict):
    """Point data for heatmap visualization."""
    lat: float
    lon: float
    risk_level: str
    risk_level_numeric: int
    intensity: float  # 0.0 to 1.0
    mile_marker: float
    eta: str
    hazards: List[str]
    weather_summary: str


class RouteScoreResult(TypedDict):
    """Complete scoring result for a route."""
    route_id: str
    mileage_by_risk: RiskMileageBreakdown
    average_risk_score: float
    max_risk_level: str
    max_risk_level_numeric: int
    has_no_travel: bool
    no_travel_segments: int
    severe_segments: int
    high_segments: int
    total_checkpoints: int
    heatmap_points: List[HeatmapPoint]
    risk_summary: str


class RouteScorer:
    """
    Service for scoring routes based on checkpoint risk assessments.
    Aggregates mileage by risk tier and generates heatmap visualization data.
    """
    
    # Risk level to numeric for calculations
    RISK_NUMERIC = {
        "Low": 1,
        "Moderate": 2,
        "High": 3,
        "Severe": 4,
        "No Travel": 5,
    }
    
    def calculate_mileage_breakdown(
        self,
        checkpoints: List[dict],
        risk_assessments: List[CheckpointRiskResult],
    ) -> RiskMileageBreakdown:
        """
        Calculate mileage in each risk tier based on checkpoint distances.
        
        Each checkpoint represents a segment from the previous checkpoint
        (or from start for the first one).
        
        Args:
            checkpoints: List of checkpoints with cumulative_miles
            risk_assessments: Corresponding risk assessments
            
        Returns:
            RiskMileageBreakdown with miles in each tier
        """
        breakdown: RiskMileageBreakdown = {
            "low_miles": 0.0,
            "moderate_miles": 0.0,
            "high_miles": 0.0,
            "severe_miles": 0.0,
            "no_travel_miles": 0.0,
            "total_miles": 0.0,
        }
        
        if not checkpoints or not risk_assessments:
            return breakdown
        
        # Build lookup for risk by checkpoint index
        risk_by_index = {r["checkpoint_index"]: r for r in risk_assessments}
        
        prev_miles = 0.0
        for checkpoint in checkpoints:
            current_miles = checkpoint.get("cumulative_miles", 0)
            segment_miles = current_miles - prev_miles
            
            if segment_miles < 0:
                segment_miles = 0
            
            # Get risk for this checkpoint
            index = checkpoint.get("index", 0)
            risk = risk_by_index.get(index, {})
            risk_level = risk.get("risk_level", "Low")
            
            # Add to appropriate tier
            if risk_level == "No Travel":
                breakdown["no_travel_miles"] += segment_miles
            elif risk_level == "Severe":
                breakdown["severe_miles"] += segment_miles
            elif risk_level == "High":
                breakdown["high_miles"] += segment_miles
            elif risk_level == "Moderate":
                breakdown["moderate_miles"] += segment_miles
            else:
                breakdown["low_miles"] += segment_miles
            
            breakdown["total_miles"] += segment_miles
            prev_miles = current_miles
        
        # Round values
        for key in breakdown:
            breakdown[key] = round(breakdown[key], 2)
        
        return breakdown
    
    def calculate_average_risk_score(
        self,
        checkpoints: List[dict],
        risk_assessments: List[CheckpointRiskResult],
    ) -> float:
        """
        Calculate weighted average risk score.
        
        Weights by segment distance so longer segments have more influence.
        
        Args:
            checkpoints: List of checkpoints
            risk_assessments: Corresponding risk assessments
            
        Returns:
            Average risk score (1.0 to 5.0)
        """
        if not checkpoints or not risk_assessments:
            return 1.0
        
        risk_by_index = {r["checkpoint_index"]: r for r in risk_assessments}
        
        total_weighted_risk = 0.0
        total_miles = 0.0
        prev_miles = 0.0
        
        for checkpoint in checkpoints:
            current_miles = checkpoint.get("cumulative_miles", 0)
            segment_miles = max(0, current_miles - prev_miles)
            
            # Ensure at least some weight for each checkpoint
            weight = max(segment_miles, 0.1)
            
            index = checkpoint.get("index", 0)
            risk = risk_by_index.get(index, {})
            risk_numeric = risk.get("risk_level_numeric", 1)
            
            total_weighted_risk += risk_numeric * weight
            total_miles += weight
            prev_miles = current_miles
        
        if total_miles == 0:
            return 1.0
        
        return round(total_weighted_risk / total_miles, 2)
    
    def generate_heatmap_points(
        self,
        checkpoints: List[dict],
        risk_assessments: List[CheckpointRiskResult],
    ) -> List[HeatmapPoint]:
        """
        Generate heatmap visualization points for the route.
        
        Args:
            checkpoints: List of checkpoints with coordinates
            risk_assessments: Corresponding risk assessments
            
        Returns:
            List of HeatmapPoint for visualization
        """
        points: List[HeatmapPoint] = []
        risk_by_index = {r["checkpoint_index"]: r for r in risk_assessments}
        
        for checkpoint in checkpoints:
            index = checkpoint.get("index", 0)
            risk = risk_by_index.get(index, {})
            
            risk_level = risk.get("risk_level", "Low")
            risk_numeric = risk.get("risk_level_numeric", 1)
            
            # Calculate intensity (0.0 to 1.0) based on risk
            intensity = (risk_numeric - 1) / 4.0  # Maps 1-5 to 0.0-1.0
            
            # Build weather summary
            weather_values = risk.get("weather_values", {})
            weather_parts = []
            if weather_values.get("wind_mph", 0) > 0:
                weather_parts.append(f"Wind: {weather_values['wind_mph']:.0f} mph")
            if weather_values.get("rain_in_per_hr", 0) > 0:
                weather_parts.append(f"Rain: {weather_values['rain_in_per_hr']:.2f} in/hr")
            if weather_values.get("snow_in_per_hr", 0) > 0:
                weather_parts.append(f"Snow: {weather_values['snow_in_per_hr']:.1f} in/hr")
            
            weather_summary = ", ".join(weather_parts) if weather_parts else "Clear conditions"
            
            points.append({
                "lat": checkpoint.get("lat", 0),
                "lon": checkpoint.get("lon", 0),
                "risk_level": risk_level,
                "risk_level_numeric": risk_numeric,
                "intensity": round(intensity, 2),
                "mile_marker": checkpoint.get("cumulative_miles", 0),
                "eta": checkpoint.get("eta", ""),
                "hazards": risk.get("hazards", []),
                "weather_summary": weather_summary,
            })
        
        return points
    
    def score_route(
        self,
        route: dict,
        checkpoints: List[dict],
        risk_assessments: List[CheckpointRiskResult],
    ) -> RouteScoreResult:
        """
        Generate complete scoring result for a route.
        
        Args:
            route: Route dict with id, label, etc.
            checkpoints: List of checkpoints
            risk_assessments: Risk assessments for checkpoints
            
        Returns:
            RouteScoreResult with all metrics
        """
        # Calculate mileage breakdown
        mileage = self.calculate_mileage_breakdown(checkpoints, risk_assessments)
        
        # Calculate average risk
        avg_risk = self.calculate_average_risk_score(checkpoints, risk_assessments)
        
        # Find max risk level
        max_risk_numeric = 1
        for assessment in risk_assessments:
            risk_num = assessment.get("risk_level_numeric", 1)
            if risk_num > max_risk_numeric:
                max_risk_numeric = risk_num
        
        max_risk_names = {1: "Low", 2: "Moderate", 3: "High", 4: "Severe", 5: "No Travel"}
        max_risk_level = max_risk_names.get(max_risk_numeric, "Low")
        
        # Count segments by risk
        no_travel_count = sum(1 for a in risk_assessments if a.get("risk_level") == "No Travel")
        severe_count = sum(1 for a in risk_assessments if a.get("risk_level") == "Severe")
        high_count = sum(1 for a in risk_assessments if a.get("risk_level") == "High")
        
        # Generate heatmap points
        heatmap_points = self.generate_heatmap_points(checkpoints, risk_assessments)
        
        # Build risk summary
        summary_parts = []
        if mileage["no_travel_miles"] > 0:
            summary_parts.append(f"{mileage['no_travel_miles']:.1f} mi No Travel conditions")
        if mileage["severe_miles"] > 0:
            summary_parts.append(f"{mileage['severe_miles']:.1f} mi Severe")
        if mileage["high_miles"] > 0:
            summary_parts.append(f"{mileage['high_miles']:.1f} mi High risk")
        if mileage["moderate_miles"] > 0:
            summary_parts.append(f"{mileage['moderate_miles']:.1f} mi Moderate")
        
        if summary_parts:
            risk_summary = "Route contains: " + ", ".join(summary_parts)
        else:
            risk_summary = f"Route is primarily low risk ({mileage['low_miles']:.1f} mi)"
        
        return {
            "route_id": route.get("id", ""),
            "mileage_by_risk": mileage,
            "average_risk_score": avg_risk,
            "max_risk_level": max_risk_level,
            "max_risk_level_numeric": max_risk_numeric,
            "has_no_travel": mileage["no_travel_miles"] > 0,
            "no_travel_segments": no_travel_count,
            "severe_segments": severe_count,
            "high_segments": high_count,
            "total_checkpoints": len(checkpoints),
            "heatmap_points": heatmap_points,
            "risk_summary": risk_summary,
        }


# Module-level singleton
_route_scorer = None


def get_route_scorer() -> RouteScorer:
    """Get or create the route scorer singleton."""
    global _route_scorer
    if _route_scorer is None:
        _route_scorer = RouteScorer()
    return _route_scorer


def score_route(
    route: dict,
    checkpoints: List[dict],
    risk_assessments: List[CheckpointRiskResult],
) -> RouteScoreResult:
    """Convenience function to score a route."""
    return get_route_scorer().score_route(route, checkpoints, risk_assessments)
