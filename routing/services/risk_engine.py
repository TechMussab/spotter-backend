"""
Risk scoring engine for weather hazard classification.
Implements threshold-based risk classification with load weight rules.
"""

from enum import IntEnum
from typing import TypedDict, List, Optional, Tuple
from dataclasses import dataclass


class RiskLevel(IntEnum):
    """Risk levels with numeric values for aggregation."""
    LOW = 1
    MODERATE = 2
    HIGH = 3
    SEVERE = 4
    NO_TRAVEL = 5
    
    @classmethod
    def from_string(cls, value: str) -> "RiskLevel":
        """Convert string to RiskLevel."""
        mapping = {
            "low": cls.LOW,
            "moderate": cls.MODERATE,
            "high": cls.HIGH,
            "severe": cls.SEVERE,
            "no_travel": cls.NO_TRAVEL,
        }
        return mapping.get(value.lower(), cls.LOW)
    
    def to_string(self) -> str:
        """Convert RiskLevel to display string."""
        return self.name.replace("_", " ").title()


class HazardType:
    """Hazard type constants."""
    WIND = "wind"
    RAIN = "rain"
    SNOW = "snow"


@dataclass
class HazardClassification:
    """Classification result for a single hazard type."""
    hazard_type: str
    value: float
    risk_level: RiskLevel
    threshold_description: str


class CheckpointRiskResult(TypedDict):
    """Risk assessment result for a single checkpoint."""
    checkpoint_index: int
    risk_level: str  # Display string
    risk_level_numeric: int
    base_risk_level: str
    base_risk_level_numeric: int
    load_rule_applied: bool
    reason: str
    hazards: List[str]  # Which hazards triggered the risk
    wind_risk: str
    rain_risk: str
    snow_risk: str
    weather_values: dict  # Original weather values


class RiskEngine:
    """
    Risk scoring engine implementing threshold-based classification.
    Handles wind, rain, snow hazards and load weight rules.
    """
    
    # Wind thresholds (mph)
    WIND_THRESHOLDS = [
        (55, RiskLevel.NO_TRAVEL, ">= 55 mph"),
        (45, RiskLevel.SEVERE, "45-54 mph"),
        (35, RiskLevel.HIGH, "35-44 mph"),
        (25, RiskLevel.MODERATE, "25-34 mph"),
        (0, RiskLevel.LOW, "< 25 mph"),
    ]
    
    # Rain thresholds (inches per hour)
    RAIN_THRESHOLDS = [
        (1.00, RiskLevel.NO_TRAVEL, "> 1.00 in/hr"),
        (0.50, RiskLevel.SEVERE, "0.50-1.00 in/hr"),
        (0.25, RiskLevel.HIGH, "0.25-0.50 in/hr"),
        (0.10, RiskLevel.MODERATE, "0.10-0.25 in/hr"),
        (0, RiskLevel.LOW, "< 0.10 in/hr"),
    ]
    
    # Snow thresholds (inches per hour)
    SNOW_THRESHOLDS = [
        (3.0, RiskLevel.NO_TRAVEL, "> 3.0 in/hr"),
        (2.0, RiskLevel.SEVERE, "2.0-3.0 in/hr"),
        (1.0, RiskLevel.HIGH, "1.0-2.0 in/hr"),
        (0.5, RiskLevel.MODERATE, "0.5-1.0 in/hr"),
        (0, RiskLevel.LOW, "< 0.5 in/hr"),
    ]
    
    def classify_wind(self, wind_mph: float) -> HazardClassification:
        """
        Classify wind speed risk.
        
        Args:
            wind_mph: Wind speed in miles per hour
            
        Returns:
            HazardClassification with risk level
        """
        for threshold, risk_level, description in self.WIND_THRESHOLDS:
            if wind_mph >= threshold:
                return HazardClassification(
                    hazard_type=HazardType.WIND,
                    value=wind_mph,
                    risk_level=risk_level,
                    threshold_description=description,
                )
        # Default to LOW (shouldn't reach here)
        return HazardClassification(
            hazard_type=HazardType.WIND,
            value=wind_mph,
            risk_level=RiskLevel.LOW,
            threshold_description="< 25 mph",
        )
    
    def classify_rain(self, rain_in_per_hr: float) -> HazardClassification:
        """
        Classify rain intensity risk.
        
        Args:
            rain_in_per_hr: Rain rate in inches per hour
            
        Returns:
            HazardClassification with risk level
        """
        for threshold, risk_level, description in self.RAIN_THRESHOLDS:
            if rain_in_per_hr > threshold if threshold == 1.00 else rain_in_per_hr >= threshold:
                return HazardClassification(
                    hazard_type=HazardType.RAIN,
                    value=rain_in_per_hr,
                    risk_level=risk_level,
                    threshold_description=description,
                )
        return HazardClassification(
            hazard_type=HazardType.RAIN,
            value=rain_in_per_hr,
            risk_level=RiskLevel.LOW,
            threshold_description="< 0.10 in/hr",
        )
    
    def classify_snow(self, snow_in_per_hr: float) -> HazardClassification:
        """
        Classify snowfall intensity risk.
        
        Args:
            snow_in_per_hr: Snowfall rate in inches per hour
            
        Returns:
            HazardClassification with risk level
        """
        for threshold, risk_level, description in self.SNOW_THRESHOLDS:
            if snow_in_per_hr > threshold if threshold == 3.0 else snow_in_per_hr >= threshold:
                return HazardClassification(
                    hazard_type=HazardType.SNOW,
                    value=snow_in_per_hr,
                    risk_level=risk_level,
                    threshold_description=description,
                )
        return HazardClassification(
            hazard_type=HazardType.SNOW,
            value=snow_in_per_hr,
            risk_level=RiskLevel.LOW,
            threshold_description="< 0.5 in/hr",
        )
    
    def apply_load_rules(
        self,
        wind_mph: float,
        load_weight_lbs: int,
        base_risk: RiskLevel,
    ) -> Tuple[RiskLevel, bool, Optional[str]]:
        """
        Apply load weight rules to potentially escalate risk.
        
        Rules:
        - wind >= 55 mph -> No Travel (any load)
        - 45 <= wind < 55 and load > 30000 -> No Travel
        - 35 <= wind < 45 and load > 40000 -> Severe (if lower)
        
        Args:
            wind_mph: Wind speed in mph
            load_weight_lbs: Load weight in pounds
            base_risk: Base risk level before load rules
            
        Returns:
            Tuple of (final_risk, load_rule_applied, reason)
        """
        # Rule 1: wind >= 55 mph -> No Travel (any load)
        # This is already captured in wind classification, but we ensure it
        if wind_mph >= 55:
            if base_risk < RiskLevel.NO_TRAVEL:
                return (
                    RiskLevel.NO_TRAVEL,
                    True,
                    f"Wind {wind_mph:.0f} mph >= 55 mph: No Travel for any load"
                )
            return (base_risk, False, None)
        
        # Rule 2: 45 <= wind < 55 and load > 30000 -> No Travel
        # (half-open bands: forecast winds are fractional, so "<= 54" would
        # leave 54.x mph uncovered)
        if 45 <= wind_mph < 55 and load_weight_lbs > 30000:
            if base_risk < RiskLevel.NO_TRAVEL:
                return (
                    RiskLevel.NO_TRAVEL,
                    True,
                    f"Wind {wind_mph:.0f} mph (45-54) with load {load_weight_lbs:,} lbs > 30,000 lbs: No Travel"
                )
            return (base_risk, False, None)
        
        # Rule 3: 35 <= wind < 45 and load > 40000 -> Severe
        if 35 <= wind_mph < 45 and load_weight_lbs > 40000:
            if base_risk < RiskLevel.SEVERE:
                return (
                    RiskLevel.SEVERE,
                    True,
                    f"Wind {wind_mph:.0f} mph (35-44) with load {load_weight_lbs:,} lbs > 40,000 lbs: Elevated to Severe"
                )
            return (base_risk, False, None)
        
        return (base_risk, False, None)
    
    def assess_checkpoint(
        self,
        checkpoint_index: int,
        weather: dict,
        load_weight_lbs: int,
    ) -> CheckpointRiskResult:
        """
        Assess risk for a single checkpoint.
        
        Args:
            checkpoint_index: Index of the checkpoint
            weather: Weather data dict with wind_mph, rain_in_per_hr, snow_in_per_hr
            load_weight_lbs: Load weight in pounds
            
        Returns:
            CheckpointRiskResult with full risk assessment
        """
        # Get weather values with defaults
        wind_mph = weather.get("wind_mph", 0) or 0
        rain_in_per_hr = weather.get("rain_in_per_hr", 0) or 0
        snow_in_per_hr = weather.get("snow_in_per_hr", 0) or 0
        
        # Classify each hazard
        wind_class = self.classify_wind(wind_mph)
        rain_class = self.classify_rain(rain_in_per_hr)
        snow_class = self.classify_snow(snow_in_per_hr)
        
        # Determine base risk (highest severity)
        classifications = [wind_class, rain_class, snow_class]
        base_risk = max(c.risk_level for c in classifications)
        
        # Identify triggering hazards
        hazards = [
            c.hazard_type for c in classifications 
            if c.risk_level == base_risk and c.risk_level > RiskLevel.LOW
        ]
        
        # Apply load weight rules
        final_risk, load_rule_applied, load_reason = self.apply_load_rules(
            wind_mph, load_weight_lbs, base_risk
        )
        
        # Build reason string
        if load_rule_applied and load_reason:
            reason = load_reason
        elif hazards:
            hazard_details = []
            for c in classifications:
                if c.risk_level == base_risk and c.risk_level > RiskLevel.LOW:
                    hazard_details.append(f"{c.hazard_type}: {c.value:.2f} ({c.threshold_description})")
            reason = f"{base_risk.to_string()} due to {', '.join(hazard_details)}"
        else:
            reason = "Low risk - all conditions within safe thresholds"
        
        return {
            "checkpoint_index": checkpoint_index,
            "risk_level": final_risk.to_string(),
            "risk_level_numeric": int(final_risk),
            "base_risk_level": base_risk.to_string(),
            "base_risk_level_numeric": int(base_risk),
            "load_rule_applied": load_rule_applied,
            "reason": reason,
            "hazards": hazards if hazards else [],
            "wind_risk": wind_class.risk_level.to_string(),
            "rain_risk": rain_class.risk_level.to_string(),
            "snow_risk": snow_class.risk_level.to_string(),
            "weather_values": {
                "wind_mph": wind_mph,
                "rain_in_per_hr": rain_in_per_hr,
                "snow_in_per_hr": snow_in_per_hr,
            },
        }
    
    def assess_route_checkpoints(
        self,
        checkpoints: List[dict],
        load_weight_lbs: int,
    ) -> List[CheckpointRiskResult]:
        """
        Assess risk for all checkpoints on a route.
        
        Args:
            checkpoints: List of checkpoint dicts with weather data
            load_weight_lbs: Load weight in pounds
            
        Returns:
            List of CheckpointRiskResult
        """
        results = []
        for checkpoint in checkpoints:
            weather = checkpoint.get("weather", {}) or {}
            result = self.assess_checkpoint(
                checkpoint_index=checkpoint["index"],
                weather=weather,
                load_weight_lbs=load_weight_lbs,
            )
            results.append(result)
        return results


# Module-level singleton
_risk_engine = None


def get_risk_engine() -> RiskEngine:
    """Get or create the risk engine singleton."""
    global _risk_engine
    if _risk_engine is None:
        _risk_engine = RiskEngine()
    return _risk_engine


def assess_checkpoint(
    checkpoint_index: int,
    weather: dict,
    load_weight_lbs: int,
) -> CheckpointRiskResult:
    """Convenience function to assess a single checkpoint."""
    return get_risk_engine().assess_checkpoint(
        checkpoint_index, weather, load_weight_lbs
    )


def assess_route_checkpoints(
    checkpoints: List[dict],
    load_weight_lbs: int,
) -> List[CheckpointRiskResult]:
    """Convenience function to assess all checkpoints on a route."""
    return get_risk_engine().assess_route_checkpoints(checkpoints, load_weight_lbs)


def compute_corridor_forecast_risks(
    corridor_forecast: dict,
    load_weight_lbs: int,
) -> dict:
    """
    Compute risk levels for all points in a corridor forecast matrix.
    
    Modifies the forecast points in-place to add risk_level and risk_level_numeric.
    
    Args:
        corridor_forecast: CorridorForecastMatrix dict with 'points' list
        load_weight_lbs: Load weight for load rule calculations
        
    Returns:
        Modified corridor_forecast with risk levels computed
    """
    engine = get_risk_engine()
    
    for point in corridor_forecast.get("points", []):
        # Build weather dict for risk assessment
        weather = {
            "wind_mph": point.get("wind_mph", 0),
            "rain_in_per_hr": point.get("rain_in_per_hr", 0),
            "snow_in_per_hr": point.get("snow_in_per_hr", 0),
        }
        
        # Classify hazards
        wind_class = engine.classify_wind(weather["wind_mph"])
        rain_class = engine.classify_rain(weather["rain_in_per_hr"])
        snow_class = engine.classify_snow(weather["snow_in_per_hr"])
        
        # Get base risk
        base_risk = max(wind_class.risk_level, rain_class.risk_level, snow_class.risk_level)
        
        # Apply load rules
        final_risk, _, _ = engine.apply_load_rules(
            weather["wind_mph"], load_weight_lbs, base_risk
        )
        
        # Update point with risk info
        point["risk_level"] = final_risk.to_string()
        point["risk_level_numeric"] = int(final_risk)
    
    return corridor_forecast
