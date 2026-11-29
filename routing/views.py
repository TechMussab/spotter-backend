"""
API views for routing endpoints.
Handles edge cases and returns structured error responses.
"""

import logging
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status
from django.utils import timezone
from datetime import datetime

from .serializers import RoutePreviewRequestSerializer
from .services.geocoding import geocode, GeocodingError, GeocodingServiceUnavailable
from .services.routing_engine import get_routes, RoutingError, RoutingServiceUnavailable
from .services.checkpoints import sample_checkpoints
from .services.weather_service import get_weather_service, get_corridor_forecast_matrix, WeatherError, WeatherServiceUnavailable
from .services.risk_engine import assess_route_checkpoints, compute_corridor_forecast_risks
from .services.route_scorer import score_route
from .services.recommender import rank_routes

logger = logging.getLogger(__name__)


def create_error_response(
    message: str,
    status_code: int,
    error_type: str = "error",
    details: dict = None,
) -> Response:
    """Create a structured error response."""
    response_data = {
        "error": message,
        "error_type": error_type,
    }
    if details:
        response_data["details"] = details
    return Response(response_data, status=status_code)


@api_view(['GET'])
def health_check(request):
    """
    Health check endpoint to verify the API is running.
    """
    return Response({'status': 'ok'})


@api_view(['POST'])
def route_preview(request):
    """
    Generate route preview with weather data.
    
    Accepts origin, destination, departure time, and returns 3 route options
    with sampled checkpoints and weather forecasts.
    """
    # Validate request
    serializer = RoutePreviewRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return create_error_response(
            message="Validation failed",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_type="validation_error",
            details=serializer.errors,
        )
    
    validated_data = serializer.validated_data
    origin_query = validated_data["origin"]
    destination_query = validated_data["destination"]
    departure_datetime = validated_data["departure_datetime"]
    load_weight_lbs = validated_data["load_weight_lbs"]
    sample_interval_miles = validated_data["sample_interval_miles"]
    
    # Geocode origin
    try:
        origin_result = geocode(origin_query)
    except GeocodingServiceUnavailable as e:
        return create_error_response(
            message=str(e),
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_type="service_unavailable",
        )
    except GeocodingError as e:
        return create_error_response(
            message=f"Could not find origin location: {str(e)}",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_type="geocoding_error",
        )
    
    # Geocode destination
    try:
        destination_result = geocode(destination_query)
    except GeocodingServiceUnavailable as e:
        return create_error_response(
            message=str(e),
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_type="service_unavailable",
        )
    except GeocodingError as e:
        return create_error_response(
            message=f"Could not find destination location: {str(e)}",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_type="geocoding_error",
        )
    
    # Generate routes
    try:
        routes = get_routes(
            origin_lat=origin_result["lat"],
            origin_lon=origin_result["lon"],
            dest_lat=destination_result["lat"],
            dest_lon=destination_result["lon"],
            num_routes=3,
        )
    except RoutingServiceUnavailable as e:
        return create_error_response(
            message=str(e),
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_type="service_unavailable",
        )
    except RoutingError as e:
        return create_error_response(
            message=f"Could not generate routes: {str(e)}",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            error_type="routing_error",
        )
    
    # Make departure_datetime timezone-aware if it isn't
    if departure_datetime.tzinfo is None:
        departure_datetime = timezone.make_aware(departure_datetime)
    
    # Sample checkpoints and fetch weather for each route
    weather_warnings = []
    for route in routes:
        checkpoints = sample_checkpoints(
            route=route,
            interval_miles=sample_interval_miles,
            departure_datetime=departure_datetime,
        )
        
        # Fetch weather for checkpoints
        try:
            weather_service = get_weather_service()
            weather_data, warnings = weather_service.get_weather_for_checkpoints(checkpoints)
            weather_warnings.extend(warnings)
            
            # Merge weather into checkpoints
            weather_by_index = {w["checkpoint_index"]: w["weather"] for w in weather_data}
            for checkpoint in checkpoints:
                checkpoint["weather"] = weather_by_index.get(checkpoint["index"])
        except (WeatherError, WeatherServiceUnavailable) as e:
            logger.warning(f"Weather fetch failed: {e}")
            # If weather fails, still return checkpoints without weather
            for checkpoint in checkpoints:
                checkpoint["weather"] = None
            weather_warnings.append(
                "Weather data temporarily unavailable. Risk assessment may be incomplete."
            )
        
        route["checkpoints"] = checkpoints
    
    # Build response
    response_data = {
        "origin": {
            "query": origin_query,
            "lat": origin_result["lat"],
            "lon": origin_result["lon"],
            "display_name": origin_result["display_name"],
        },
        "destination": {
            "query": destination_query,
            "lat": destination_result["lat"],
            "lon": destination_result["lon"],
            "display_name": destination_result["display_name"],
        },
        "departure_datetime": departure_datetime.isoformat(),
        "load_weight_lbs": load_weight_lbs,
        "sample_interval_miles": sample_interval_miles,
        "routes": routes,
        "warnings": list(set(weather_warnings)),  # Deduplicate warnings
        "generated_at": timezone.now().isoformat(),
    }
    
    return Response(response_data, status=status.HTTP_200_OK)


@api_view(['POST'])
def route_analyze(request):
    """
    Analyze routes with full risk scoring, load rules, and recommendations.
    
    Returns all routes even if all have No Travel segments, with appropriate
    safety warnings. Handles edge cases like tie-breaking and forecast limits.
    """
    # Validate request
    serializer = RoutePreviewRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return create_error_response(
            message="Validation failed",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_type="validation_error",
            details=serializer.errors,
        )
    
    validated_data = serializer.validated_data
    origin_query = validated_data["origin"]
    destination_query = validated_data["destination"]
    departure_datetime = validated_data["departure_datetime"]
    load_weight_lbs = validated_data["load_weight_lbs"]
    sample_interval_miles = validated_data["sample_interval_miles"]
    
    # Geocode origin
    try:
        origin_result = geocode(origin_query)
    except GeocodingServiceUnavailable as e:
        return create_error_response(
            message=str(e),
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_type="service_unavailable",
        )
    except GeocodingError as e:
        return create_error_response(
            message=f"Could not find origin location: {str(e)}",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_type="geocoding_error",
        )
    
    # Geocode destination
    try:
        destination_result = geocode(destination_query)
    except GeocodingServiceUnavailable as e:
        return create_error_response(
            message=str(e),
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_type="service_unavailable",
        )
    except GeocodingError as e:
        return create_error_response(
            message=f"Could not find destination location: {str(e)}",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_type="geocoding_error",
        )
    
    # Generate routes
    try:
        routes = get_routes(
            origin_lat=origin_result["lat"],
            origin_lon=origin_result["lon"],
            dest_lat=destination_result["lat"],
            dest_lon=destination_result["lon"],
            num_routes=3,
        )
    except RoutingServiceUnavailable as e:
        return create_error_response(
            message=str(e),
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_type="service_unavailable",
        )
    except RoutingError as e:
        return create_error_response(
            message=f"Could not generate routes: {str(e)}",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            error_type="routing_error",
        )
    
    # Make departure_datetime timezone-aware if it isn't
    if departure_datetime.tzinfo is None:
        departure_datetime = timezone.make_aware(departure_datetime)
    
    # Collect warnings throughout processing
    global_warnings = []
    
    # Process each route: checkpoints, weather, risk assessment, scoring
    route_scores = []
    
    for route in routes:
        # Sample checkpoints
        checkpoints = sample_checkpoints(
            route=route,
            interval_miles=sample_interval_miles,
            departure_datetime=departure_datetime,
        )
        
        # Fetch weather for checkpoints
        try:
            weather_service = get_weather_service()
            weather_data, warnings = weather_service.get_weather_for_checkpoints(checkpoints)
            global_warnings.extend(warnings)
            weather_by_index = {w["checkpoint_index"]: w["weather"] for w in weather_data}
            for checkpoint in checkpoints:
                checkpoint["weather"] = weather_by_index.get(checkpoint["index"])
        except (WeatherError, WeatherServiceUnavailable) as e:
            logger.warning(f"Weather fetch failed for route {route['id']}: {e}")
            for checkpoint in checkpoints:
                checkpoint["weather"] = None
            global_warnings.append(
                "Weather data temporarily unavailable. Risk assessment based on default conditions."
            )
        
        # Assess risk for all checkpoints
        risk_assessments = assess_route_checkpoints(checkpoints, load_weight_lbs)
        
        # Score the route
        route_score = score_route(route, checkpoints, risk_assessments)
        route_scores.append(route_score)
        
        # Merge risk into checkpoints
        risk_by_index = {r["checkpoint_index"]: r for r in risk_assessments}
        analyzed_checkpoints = []
        for checkpoint in checkpoints:
            risk = risk_by_index.get(checkpoint["index"], {})
            analyzed_checkpoints.append({
                **checkpoint,
                "risk": risk,
            })
        
        route["checkpoints"] = analyzed_checkpoints
        route["score"] = route_score
    
    # Rank routes and get recommendation
    # This handles all edge cases including:
    # - All routes having No Travel (still returns ranked routes)
    # - Ties on severe/high miles (falls back through the hierarchy to duration)
    recommendation = rank_routes(routes, route_scores)
    
    # Merge rankings into routes
    ranking_by_id = {r["route_id"]: r for r in recommendation["route_rankings"]}
    for route in routes:
        route["ranking"] = ranking_by_id.get(route["id"], {})
    
    # Sort routes by rank
    routes.sort(key=lambda r: r.get("ranking", {}).get("rank", 999))
    
    # Check if ALL routes have No Travel segments - add prominent warning
    all_routes_no_travel = all(
        score.get("has_no_travel", False) for score in route_scores
    )
    if all_routes_no_travel:
        global_warnings.insert(0, 
            "⚠️ SAFETY WARNING: All available routes contain No Travel conditions. "
            "Consider delaying departure or using alternative transportation. "
            "Routes are still ranked to show the least hazardous option."
        )
    
    # Deduplicate warnings
    unique_warnings = list(dict.fromkeys(global_warnings))
    
    # Generate corridor forecast matrix (48-hour weather for the recommended route)
    # This enables the frontend's time slider to show weather changes without additional API calls
    corridor_forecast = None
    recommended_route = next(
        (r for r in routes if r["id"] == recommendation["recommended_route_id"]),
        routes[0] if routes else None
    )
    
    if recommended_route and recommended_route.get("checkpoints"):
        try:
            # Use the recommended route's checkpoints as corridor sample points
            corridor_points = [
                {
                    "lat": cp["lat"],
                    "lon": cp["lon"],
                    "cumulative_miles": cp.get("cumulative_miles", 0),
                }
                for cp in recommended_route["checkpoints"]
            ]
            
            corridor_forecast = get_corridor_forecast_matrix(
                corridor_points=corridor_points,
                departure_time=departure_datetime,
                num_hours=49,  # 0-48 inclusive
            )
            
            # Compute risk levels for all corridor forecast points
            corridor_forecast = compute_corridor_forecast_risks(
                corridor_forecast,
                load_weight_lbs,
            )
        except Exception as e:
            logger.warning(f"Failed to generate corridor forecast: {e}")
            # Corridor forecast is optional - continue without it
    
    # Build response
    response_data = {
        "origin": {
            "query": origin_query,
            "lat": origin_result["lat"],
            "lon": origin_result["lon"],
            "display_name": origin_result["display_name"],
        },
        "destination": {
            "query": destination_query,
            "lat": destination_result["lat"],
            "lon": destination_result["lon"],
            "display_name": destination_result["display_name"],
        },
        "departure_datetime": departure_datetime.isoformat(),
        "load_weight_lbs": load_weight_lbs,
        "sample_interval_miles": sample_interval_miles,
        "routes": routes,
        "recommended_route_id": recommendation["recommended_route_id"],
        "recommendation_summary": recommendation["recommendation_summary"],
        "has_safe_route": recommendation["has_safe_route"],
        "corridor_forecast": corridor_forecast,
        "warnings": unique_warnings,
        "generated_at": timezone.now().isoformat(),
    }
    
    return Response(response_data, status=status.HTTP_200_OK)
