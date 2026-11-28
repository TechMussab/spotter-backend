"""
DRF Serializers for routing API endpoints.
"""

from rest_framework import serializers
from datetime import datetime


class RoutePreviewRequestSerializer(serializers.Serializer):
    """Serializer for route preview request validation."""
    
    origin = serializers.CharField(
        max_length=500,
        help_text="Origin address or place name (e.g., 'Denver, CO' or '123 Main St, Chicago, IL')",
    )
    destination = serializers.CharField(
        max_length=500,
        help_text="Destination address or place name",
    )
    departure_datetime = serializers.DateTimeField(
        help_text="Departure date and time in ISO 8601 format (e.g., '2024-01-15T08:00:00')",
    )
    load_weight_lbs = serializers.IntegerField(
        min_value=0,
        max_value=80000,
        default=40000,
        help_text="Load weight in pounds (0-80000)",
    )
    sample_interval_miles = serializers.ChoiceField(
        choices=[10, 25, 50],
        default=25,
        help_text="Checkpoint sampling interval in miles (10, 25, or 50)",
    )
    
    def validate_origin(self, value):
        """Validate origin is not empty."""
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Origin cannot be empty")
        return value
    
    def validate_destination(self, value):
        """Validate destination is not empty."""
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Destination cannot be empty")
        return value
    
    def validate_departure_datetime(self, value):
        """Validate departure time is not too far in the past."""
        from datetime import timedelta
        from django.utils import timezone
        
        # Allow up to 1 hour in the past for flexibility
        min_time = timezone.now() - timedelta(hours=1)
        if value < min_time:
            raise serializers.ValidationError(
                "Departure time cannot be more than 1 hour in the past"
            )
        
        # Don't allow more than 7 days in the future (weather forecast limit)
        max_time = timezone.now() + timedelta(days=7)
        if value > max_time:
            raise serializers.ValidationError(
                "Departure time cannot be more than 7 days in the future (weather forecast limit)"
            )
        
        return value


class WeatherDataSerializer(serializers.Serializer):
    """Serializer for weather data."""
    wind_mph = serializers.FloatField()
    rain_in_per_hr = serializers.FloatField()
    snow_in_per_hr = serializers.FloatField()
    temperature_f = serializers.FloatField()
    forecast_time = serializers.CharField()


class CheckpointSerializer(serializers.Serializer):
    """Serializer for route checkpoint."""
    index = serializers.IntegerField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    cumulative_miles = serializers.FloatField()
    distance_along_route_miles = serializers.FloatField()
    elapsed_hours = serializers.FloatField()
    eta = serializers.CharField()
    road_segment = serializers.CharField(allow_null=True)
    weather = WeatherDataSerializer(allow_null=True)


class RouteStepSerializer(serializers.Serializer):
    """Serializer for route step/instruction."""
    instruction = serializers.CharField()
    road_name = serializers.CharField()
    distance_miles = serializers.FloatField()
    duration_minutes = serializers.FloatField()


class GeometrySerializer(serializers.Serializer):
    """Serializer for GeoJSON geometry."""
    type = serializers.CharField()
    coordinates = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField())
    )


class RouteOptionSerializer(serializers.Serializer):
    """Serializer for a single route option."""
    id = serializers.CharField()
    label = serializers.CharField()
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()
    geometry = GeometrySerializer()
    steps = RouteStepSerializer(many=True)
    checkpoints = CheckpointSerializer(many=True)


class LocationSerializer(serializers.Serializer):
    """Serializer for resolved location."""
    query = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    display_name = serializers.CharField()


class RoutePreviewResponseSerializer(serializers.Serializer):
    """Serializer for route preview response."""
    origin = LocationSerializer()
    destination = LocationSerializer()
    departure_datetime = serializers.DateTimeField()
    load_weight_lbs = serializers.IntegerField()
    sample_interval_miles = serializers.IntegerField()
    routes = RouteOptionSerializer(many=True)
    generated_at = serializers.DateTimeField()


# ==================== Route Analysis Serializers ====================

class RiskMileageBreakdownSerializer(serializers.Serializer):
    """Serializer for mileage breakdown by risk tier."""
    low_miles = serializers.FloatField()
    moderate_miles = serializers.FloatField()
    high_miles = serializers.FloatField()
    severe_miles = serializers.FloatField()
    no_travel_miles = serializers.FloatField()
    total_miles = serializers.FloatField()


class HeatmapPointSerializer(serializers.Serializer):
    """Serializer for heatmap visualization point."""
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    risk_level = serializers.CharField()
    risk_level_numeric = serializers.IntegerField()
    intensity = serializers.FloatField()
    mile_marker = serializers.FloatField()
    eta = serializers.CharField()
    hazards = serializers.ListField(child=serializers.CharField())
    weather_summary = serializers.CharField()


class CheckpointRiskSerializer(serializers.Serializer):
    """Serializer for checkpoint with risk assessment."""
    checkpoint_index = serializers.IntegerField()
    risk_level = serializers.CharField()
    risk_level_numeric = serializers.IntegerField()
    base_risk_level = serializers.CharField()
    base_risk_level_numeric = serializers.IntegerField()
    load_rule_applied = serializers.BooleanField()
    reason = serializers.CharField()
    hazards = serializers.ListField(child=serializers.CharField())
    wind_risk = serializers.CharField()
    rain_risk = serializers.CharField()
    snow_risk = serializers.CharField()
    weather_values = serializers.DictField()


class RouteScoreSerializer(serializers.Serializer):
    """Serializer for route scoring result."""
    route_id = serializers.CharField()
    mileage_by_risk = RiskMileageBreakdownSerializer()
    average_risk_score = serializers.FloatField()
    max_risk_level = serializers.CharField()
    max_risk_level_numeric = serializers.IntegerField()
    has_no_travel = serializers.BooleanField()
    no_travel_segments = serializers.IntegerField()
    severe_segments = serializers.IntegerField()
    high_segments = serializers.IntegerField()
    total_checkpoints = serializers.IntegerField()
    heatmap_points = HeatmapPointSerializer(many=True)
    risk_summary = serializers.CharField()


class RouteRankingSerializer(serializers.Serializer):
    """Serializer for route ranking."""
    route_id = serializers.CharField()
    rank = serializers.IntegerField()
    is_recommended = serializers.BooleanField()
    recommendation_score = serializers.FloatField()
    recommendation_reason = serializers.CharField()
    warnings = serializers.ListField(child=serializers.CharField())


class AnalyzedCheckpointSerializer(serializers.Serializer):
    """Serializer for checkpoint with weather and risk data."""
    index = serializers.IntegerField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    cumulative_miles = serializers.FloatField()
    distance_along_route_miles = serializers.FloatField()
    elapsed_hours = serializers.FloatField()
    eta = serializers.CharField()
    road_segment = serializers.CharField(allow_null=True)
    weather = WeatherDataSerializer(allow_null=True)
    risk = CheckpointRiskSerializer()


class AnalyzedRouteSerializer(serializers.Serializer):
    """Serializer for a fully analyzed route."""
    id = serializers.CharField()
    label = serializers.CharField()
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()
    geometry = GeometrySerializer()
    steps = RouteStepSerializer(many=True)
    checkpoints = AnalyzedCheckpointSerializer(many=True)
    score = RouteScoreSerializer()
    ranking = RouteRankingSerializer()


class RouteAnalyzeResponseSerializer(serializers.Serializer):
    """Serializer for route analysis response."""
    origin = LocationSerializer()
    destination = LocationSerializer()
    departure_datetime = serializers.DateTimeField()
    load_weight_lbs = serializers.IntegerField()
    sample_interval_miles = serializers.IntegerField()
    routes = AnalyzedRouteSerializer(many=True)
    recommended_route_id = serializers.CharField()
    recommendation_summary = serializers.CharField()
    has_safe_route = serializers.BooleanField()
    generated_at = serializers.DateTimeField()
