"""
Weather service using Open-Meteo API.
Fetches forecast data for checkpoint coordinates and ETAs with retry logic.
"""

import time
import requests
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import TypedDict, List, Optional
from django.core.cache import cache
import hashlib
import logging

logger = logging.getLogger(__name__)


class WeatherData(TypedDict):
    wind_mph: float
    rain_in_per_hr: float
    snow_in_per_hr: float
    temperature_f: float
    forecast_time: str  # ISO 8601


class CheckpointWeather(TypedDict):
    checkpoint_index: int
    lat: float
    lon: float
    eta: str
    weather: WeatherData


class WeatherError(Exception):
    """Raised when weather fetching fails."""
    pass


class WeatherServiceUnavailable(Exception):
    """Raised when weather service is temporarily unavailable."""
    pass


class ForecastDataUnavailable(Exception):
    """Raised when forecast data is not available for the requested time."""
    pass


class WeatherService:
    """
    Weather service using Open-Meteo API.
    Fetches hourly forecasts and matches to checkpoint ETAs.
    """
    
    BASE_URL = "https://api.open-meteo.com/v1/forecast"
    CACHE_TIMEOUT = 1800  # 30 minutes
    REQUEST_TIMEOUT = 15  # seconds
    MAX_RETRIES = 2
    RETRY_DELAY = 1.0  # seconds
    MAX_FORECAST_HOURS = 168  # Open-Meteo provides up to 7 days (168 hours)
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "SpotterTruckRouting/1.0",
            "Accept": "application/json",
        })
    
    def _get_cache_key(self, lat: float, lon: float, date_str: str) -> str:
        """Generate cache key for weather data."""
        key_data = f"{lat:.4f},{lon:.4f},{date_str}"
        hash_value = hashlib.md5(key_data.encode()).hexdigest()
        return f"weather:{hash_value}"
    
    def _make_request(self, params: dict) -> dict:
        """Make a request with retry logic."""
        last_exception = None
        
        for attempt in range(self.MAX_RETRIES + 1):
            try:
                response = self.session.get(
                    self.BASE_URL,
                    params=params,
                    timeout=self.REQUEST_TIMEOUT,
                )
                
                # Handle rate limiting and server errors
                if response.status_code == 429:
                    logger.warning(f"Open-Meteo rate limited, attempt {attempt + 1}")
                    if attempt < self.MAX_RETRIES:
                        time.sleep(self.RETRY_DELAY * (attempt + 1))
                        continue
                    raise WeatherServiceUnavailable(
                        "Weather service rate limited. Please try again later."
                    )
                
                if response.status_code >= 500:
                    logger.warning(f"Open-Meteo server error {response.status_code}, attempt {attempt + 1}")
                    if attempt < self.MAX_RETRIES:
                        time.sleep(self.RETRY_DELAY * (attempt + 1))
                        continue
                    raise WeatherServiceUnavailable(
                        "Weather service temporarily unavailable. Please try again later."
                    )
                
                response.raise_for_status()
                return response.json()
                
            except requests.exceptions.Timeout as e:
                last_exception = e
                logger.warning(f"Open-Meteo timeout, attempt {attempt + 1}")
                if attempt < self.MAX_RETRIES:
                    time.sleep(self.RETRY_DELAY)
                    continue
                    
            except requests.exceptions.ConnectionError as e:
                last_exception = e
                logger.warning(f"Open-Meteo connection error, attempt {attempt + 1}")
                if attempt < self.MAX_RETRIES:
                    time.sleep(self.RETRY_DELAY)
                    continue
        
        raise WeatherServiceUnavailable(
            f"Weather service unavailable after {self.MAX_RETRIES + 1} attempts: {str(last_exception)}"
        )
    
    def _fetch_forecast(
        self,
        lat: float,
        lon: float,
        start_date: str,
        end_date: str,
    ) -> dict:
        """
        Fetch hourly forecast from Open-Meteo.
        
        Args:
            lat: Latitude
            lon: Longitude
            start_date: Start date (YYYY-MM-DD)
            end_date: End date (YYYY-MM-DD)
            
        Returns:
            API response dict with hourly data
        """
        cache_key = self._get_cache_key(lat, lon, f"{start_date}_{end_date}")
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        
        params = {
            "latitude": lat,
            "longitude": lon,
            "hourly": [
                "temperature_2m",
                "wind_speed_10m", 
                "precipitation",
                "rain",
                "snowfall",
            ],
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "auto",
            "start_date": start_date,
            "end_date": end_date,
        }
        
        data = self._make_request(params)
        
        if "hourly" not in data:
            raise WeatherError("Invalid weather response: missing hourly data")
        
        cache.set(cache_key, data, self.CACHE_TIMEOUT)
        return data
    
    BATCH_SIZE = 50  # locations per Open-Meteo request
    BATCH_WORKERS = 6  # parallel requests

    def fetch_forecast_batch(
        self,
        points: List[tuple],
        start_date: str,
        end_date: str,
    ) -> dict:
        """
        Fetch hourly forecasts (UTC) for many locations using few requests.

        Open-Meteo accepts comma-separated coordinates and returns one result
        per location, so N cells cost ceil(N / BATCH_SIZE) requests instead
        of N. Chunks run in parallel; results are cached per location.

        Args:
            points: list of (lat, lon) tuples
            start_date / end_date: YYYY-MM-DD

        Returns:
            dict mapping (lat, lon) -> Open-Meteo response with "hourly".
            Locations whose chunk failed are omitted.
        """
        tag = f"utc2_{start_date}_{end_date}"

        # Round to 0.01 deg (~1 km, finer than the forecast grid) so nearby
        # points share one request and one cache entry.
        def snap(point: tuple) -> tuple:
            return (round(point[0], 2), round(point[1], 2))

        snapped_data: dict = {}
        missing: List[tuple] = []
        for key in dict.fromkeys(snap(p) for p in points):
            cached = cache.get(self._get_cache_key(key[0], key[1], tag))
            if cached is not None:
                snapped_data[key] = cached
            else:
                missing.append(key)

        def result_for(points_in: List[tuple]) -> dict:
            return {p: snapped_data[snap(p)] for p in points_in if snap(p) in snapped_data}

        if not missing:
            return result_for(points)

        results = snapped_data  # filled in below, mapped back to input points at the end

        chunks = [
            missing[i:i + self.BATCH_SIZE]
            for i in range(0, len(missing), self.BATCH_SIZE)
        ]

        def fetch_chunk(chunk: List[tuple]) -> List[tuple]:
            params = {
                "latitude": ",".join(str(lat) for lat, _ in chunk),
                "longitude": ",".join(str(lon) for _, lon in chunk),
                "hourly": ["temperature_2m", "wind_speed_10m", "rain", "snowfall"],
                "temperature_unit": "fahrenheit",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "UTC",
                "start_date": start_date,
                "end_date": end_date,
            }
            data = self._make_request(params)
            # One location returns a dict, several return a list
            items = data if isinstance(data, list) else [data]
            if len(items) != len(chunk):
                raise WeatherError("Open-Meteo batch response size mismatch")
            return list(zip(chunk, items))

        with ThreadPoolExecutor(max_workers=self.BATCH_WORKERS) as executor:
            futures = [executor.submit(fetch_chunk, chunk) for chunk in chunks]
            for future in futures:
                try:
                    for point, item in future.result():
                        if "hourly" not in item:
                            continue
                        results[point] = item
                        cache.set(
                            self._get_cache_key(point[0], point[1], tag),
                            item,
                            self.CACHE_TIMEOUT,
                        )
                except (WeatherError, WeatherServiceUnavailable) as e:
                    logger.warning(f"Weather batch failed: {e}")

        return result_for(points)

    def _find_closest_forecast(
        self,
        hourly_data: dict,
        target_time: datetime,
        warn_if_beyond_forecast: bool = True,
    ) -> tuple[WeatherData, bool]:
        """
        Find the forecast slot closest to the target time.
        
        Args:
            hourly_data: Open-Meteo hourly response
            target_time: Target datetime to match
            warn_if_beyond_forecast: Whether to flag if ETA exceeds forecast range
            
        Returns:
            Tuple of (WeatherData, is_beyond_forecast)
        """
        times = hourly_data.get("time", [])
        temps = hourly_data.get("temperature_2m", [])
        winds = hourly_data.get("wind_speed_10m", [])
        precip = hourly_data.get("precipitation", [])
        rain = hourly_data.get("rain", [])
        snow = hourly_data.get("snowfall", [])
        
        is_beyond_forecast = False
        
        if not times:
            # Return default if no data
            return ({
                "wind_mph": 0.0,
                "rain_in_per_hr": 0.0,
                "snow_in_per_hr": 0.0,
                "temperature_f": 70.0,
                "forecast_time": target_time.isoformat(),
            }, True)
        
        # Find closest time
        best_idx = 0
        min_diff = float("inf")
        
        for i, time_str in enumerate(times):
            try:
                forecast_time = datetime.fromisoformat(time_str)
                diff = abs((forecast_time - target_time).total_seconds())
                if diff < min_diff:
                    min_diff = diff
                    best_idx = i
            except (ValueError, TypeError):
                continue
        
        # Check if we're significantly beyond available forecast data
        # (more than 2 hours beyond the last forecast point)
        if times and warn_if_beyond_forecast:
            try:
                last_forecast_time = datetime.fromisoformat(times[-1])
                if target_time > last_forecast_time + timedelta(hours=2):
                    is_beyond_forecast = True
                    logger.warning(
                        f"Checkpoint ETA {target_time} exceeds forecast range (last: {last_forecast_time})"
                    )
            except (ValueError, TypeError):
                pass
        
        # Extract values with safe defaults
        def safe_get(lst: list, idx: int, default: float = 0.0) -> float:
            try:
                val = lst[idx]
                return float(val) if val is not None else default
            except (IndexError, TypeError, ValueError):
                return default
        
        return ({
            "wind_mph": round(safe_get(winds, best_idx, 0.0), 1),
            "rain_in_per_hr": round(safe_get(rain, best_idx, 0.0), 2),
            "snow_in_per_hr": round(safe_get(snow, best_idx, 0.0), 2),
            "temperature_f": round(safe_get(temps, best_idx, 70.0), 1),
            "forecast_time": times[best_idx] if best_idx < len(times) else target_time.isoformat(),
        }, is_beyond_forecast)
    
    def get_weather_for_checkpoints(
        self,
        checkpoints: List[dict],
    ) -> tuple[List[CheckpointWeather], List[str]]:
        """
        Fetch weather data for a list of checkpoints.

        All checkpoints are fetched with batched requests (see
        fetch_forecast_batch), and each checkpoint's ETA is matched to an hourly
        slot by direct index.

        Args:
            checkpoints: List of checkpoint dicts with lat, lon, eta, index

        Returns:
            Tuple of (List[CheckpointWeather], List[warnings])
        """
        if not checkpoints:
            return [], []

        warnings: List[str] = []

        def parse_eta(eta_str: str) -> datetime:
            try:
                eta = datetime.fromisoformat(str(eta_str).replace("Z", "+00:00"))
            except (ValueError, TypeError):
                eta = datetime.now(dt_timezone.utc)
            if eta.tzinfo is None:
                eta = eta.replace(tzinfo=dt_timezone.utc)
            return eta.astimezone(dt_timezone.utc)

        etas = [parse_eta(c["eta"]) for c in checkpoints]

        # One date range covering every checkpoint (hourly data is in UTC)
        first_midnight = min(etas).replace(hour=0, minute=0, second=0, microsecond=0)
        start_date = first_midnight.strftime("%Y-%m-%d")
        end_date = (max(etas) + timedelta(days=1)).strftime("%Y-%m-%d")

        forecasts = self.fetch_forecast_batch(
            [(c["lat"], c["lon"]) for c in checkpoints], start_date, end_date
        )

        def default_weather(eta: datetime) -> WeatherData:
            return {
                "wind_mph": 0.0,
                "rain_in_per_hr": 0.0,
                "snow_in_per_hr": 0.0,
                "temperature_f": 70.0,
                "forecast_time": eta.isoformat(),
            }

        def safe_get(lst: list, idx: int, default: float) -> float:
            try:
                val = lst[idx]
                return float(val) if val is not None else default
            except (IndexError, TypeError, ValueError):
                return default

        results: List[CheckpointWeather] = []
        beyond_forecast = False
        missing_weather = False

        for checkpoint, eta in zip(checkpoints, etas):
            forecast = forecasts.get((checkpoint["lat"], checkpoint["lon"]))
            hourly = (forecast or {}).get("hourly", {})
            times = hourly.get("time", [])

            if not times:
                missing_weather = True
                weather = default_weather(eta)
            else:
                idx = int(round((eta - first_midnight).total_seconds() / 3600))
                if idx > len(times) - 1 + 2:
                    beyond_forecast = True
                idx = min(max(idx, 0), len(times) - 1)
                weather = {
                    "wind_mph": round(safe_get(hourly.get("wind_speed_10m", []), idx, 0.0), 1),
                    "rain_in_per_hr": round(safe_get(hourly.get("rain", []), idx, 0.0), 2),
                    "snow_in_per_hr": round(safe_get(hourly.get("snowfall", []), idx, 0.0), 2),
                    "temperature_f": round(safe_get(hourly.get("temperature_2m", []), idx, 70.0), 1),
                    "forecast_time": times[idx],
                }

            results.append({
                "checkpoint_index": checkpoint["index"],
                "lat": checkpoint["lat"],
                "lon": checkpoint["lon"],
                "eta": checkpoint["eta"],
                "weather": weather,
            })

        if beyond_forecast:
            warnings.append(
                "Some checkpoint ETAs exceed available forecast data. "
                "Weather estimates for late checkpoints are based on the latest available forecast."
            )
        if missing_weather:
            warnings.append(
                "Weather data was unavailable for some checkpoints; default (calm) conditions were used."
            )

        return results, warnings

    def get_weather_batch(
        self,
        locations: List[tuple[float, float]],
        target_time: datetime,
    ) -> List[WeatherData]:
        """
        Fetch weather for multiple locations at a single time.
        Useful for comparing weather across routes.
        
        Args:
            locations: List of (lat, lon) tuples
            target_time: Target forecast time
            
        Returns:
            List of WeatherData dicts
        """
        results: List[WeatherData] = []
        start_date = target_time.strftime("%Y-%m-%d")
        end_date = (target_time + timedelta(days=1)).strftime("%Y-%m-%d")
        
        for lat, lon in locations:
            try:
                forecast_data = self._fetch_forecast(lat, lon, start_date, end_date)
                hourly = forecast_data.get("hourly", {})
                weather, _ = self._find_closest_forecast(hourly, target_time, warn_if_beyond_forecast=False)
            except (WeatherError, WeatherServiceUnavailable):
                weather = {
                    "wind_mph": 0.0,
                    "rain_in_per_hr": 0.0,
                    "snow_in_per_hr": 0.0,
                    "temperature_f": 70.0,
                    "forecast_time": target_time.isoformat(),
                }
            results.append(weather)
        
        return results


# Module-level singleton
_weather_service = None


def get_weather_service() -> WeatherService:
    """Get or create the weather service singleton."""
    global _weather_service
    if _weather_service is None:
        _weather_service = WeatherService()
    return _weather_service


def get_weather_for_checkpoints(checkpoints: List[dict]) -> List[CheckpointWeather]:
    """
    Convenience function to get weather for checkpoints.
    
    Args:
        checkpoints: List of checkpoint dicts
        
    Returns:
        List of CheckpointWeather dicts (warnings are logged but not returned)
    """
    results, warnings = get_weather_service().get_weather_for_checkpoints(checkpoints)
    for warning in warnings:
        logger.warning(warning)
    return results


class CorridorHourForecast(TypedDict):
    """Weather data for a single point at a single hour offset."""
    lat: float
    lon: float
    mile_marker: float
    hour_offset: int
    forecast_time: str
    wind_mph: float
    rain_in_per_hr: float
    snow_in_per_hr: float
    temperature_f: float
    risk_level: str  # Will be computed by risk engine
    risk_level_numeric: int


class CorridorForecastMatrix(TypedDict):
    """48-hour forecast matrix for the entire corridor."""
    departure_time: str
    num_points: int
    num_hours: int
    points: List[CorridorHourForecast]  # Flattened: num_points * num_hours entries


def get_corridor_forecast_matrix(
    corridor_points: List[dict],
    departure_time: datetime,
    num_hours: int = 49,  # 0-48 inclusive
) -> CorridorForecastMatrix:
    """
    Fetch 48-hour forecast matrix for corridor points.
    
    This provides weather data for every hour (0-48) at each sampled
    corridor point, enabling the frontend to scrub through time without
    additional API calls.
    
    Args:
        corridor_points: List of dicts with lat, lon, cumulative_miles
        departure_time: Trip departure time
        num_hours: Number of hours to forecast (default 49 for 0-48 inclusive)
        
    Returns:
        CorridorForecastMatrix with flattened point data
    """
    service = get_weather_service()
    
    # Limit corridor points to avoid excessive API calls
    # Sample every Nth point if too many
    max_points = 20  # Balance between detail and API load
    if len(corridor_points) > max_points:
        step = len(corridor_points) // max_points
        sampled_points = corridor_points[::step]
        # Always include last point
        if corridor_points[-1] not in sampled_points:
            sampled_points.append(corridor_points[-1])
    else:
        sampled_points = corridor_points
    
    # Calculate date range needed (departure to departure + 48 hours)
    start_date = departure_time.strftime("%Y-%m-%d")
    end_date = (departure_time + timedelta(hours=num_hours + 24)).strftime("%Y-%m-%d")
    
    all_points: List[CorridorHourForecast] = []
    
    for point in sampled_points:
        lat = point["lat"]
        lon = point["lon"]
        mile_marker = point.get("cumulative_miles", 0.0)
        
        try:
            # Fetch full forecast range for this location
            forecast_data = service._fetch_forecast(lat, lon, start_date, end_date)
            hourly = forecast_data.get("hourly", {})
            
            times = hourly.get("time", [])
            winds = hourly.get("wind_speed_10m", [])
            rain = hourly.get("rain", [])
            snow = hourly.get("snowfall", [])
            temps = hourly.get("temperature_2m", [])
            
            # Build lookup dict for quick time matching
            weather_by_hour: dict = {}
            for i, time_str in enumerate(times):
                try:
                    forecast_dt = datetime.fromisoformat(time_str)
                    # Make timezone-aware if not already (assume UTC for Open-Meteo)
                    if forecast_dt.tzinfo is None:
                        from datetime import timezone as tz
                        forecast_dt = forecast_dt.replace(tzinfo=tz.utc)
                    weather_by_hour[forecast_dt] = {
                        "wind_mph": float(winds[i]) if winds[i] is not None else 0.0,
                        "rain_in_per_hr": float(rain[i]) if rain[i] is not None else 0.0,
                        "snow_in_per_hr": float(snow[i]) if snow[i] is not None else 0.0,
                        "temperature_f": float(temps[i]) if temps[i] is not None else 70.0,
                        "forecast_time": time_str,
                    }
                except (ValueError, TypeError, IndexError):
                    continue
            
            # Generate data for each hour offset (0-48)
            for hour_offset in range(num_hours):
                target_time = departure_time + timedelta(hours=hour_offset)
                # Ensure target_time is timezone-aware
                if target_time.tzinfo is None:
                    from datetime import timezone as tz
                    target_time = target_time.replace(tzinfo=tz.utc)
                
                # Find closest available forecast hour
                closest_weather = None
                min_diff = float("inf")
                
                for forecast_dt, weather in weather_by_hour.items():
                    diff = abs((forecast_dt - target_time).total_seconds())
                    if diff < min_diff:
                        min_diff = diff
                        closest_weather = weather
                
                if closest_weather:
                    all_points.append({
                        "lat": lat,
                        "lon": lon,
                        "mile_marker": round(mile_marker, 1),
                        "hour_offset": hour_offset,
                        "forecast_time": target_time.isoformat(),
                        "wind_mph": round(closest_weather["wind_mph"], 1),
                        "rain_in_per_hr": round(closest_weather["rain_in_per_hr"], 2),
                        "snow_in_per_hr": round(closest_weather["snow_in_per_hr"], 2),
                        "temperature_f": round(closest_weather["temperature_f"], 1),
                        "risk_level": "Low",  # Will be computed later
                        "risk_level_numeric": 0,
                    })
                else:
                    # Default weather if no data
                    all_points.append({
                        "lat": lat,
                        "lon": lon,
                        "mile_marker": round(mile_marker, 1),
                        "hour_offset": hour_offset,
                        "forecast_time": target_time.isoformat(),
                        "wind_mph": 0.0,
                        "rain_in_per_hr": 0.0,
                        "snow_in_per_hr": 0.0,
                        "temperature_f": 70.0,
                        "risk_level": "Low",
                        "risk_level_numeric": 0,
                    })
                    
        except (WeatherError, WeatherServiceUnavailable) as e:
            logger.warning(f"Failed to fetch corridor forecast for ({lat}, {lon}): {e}")
            # Add default data for all hours at this point
            for hour_offset in range(num_hours):
                target_time = departure_time + timedelta(hours=hour_offset)
                all_points.append({
                    "lat": lat,
                    "lon": lon,
                    "mile_marker": round(mile_marker, 1),
                    "hour_offset": hour_offset,
                    "forecast_time": target_time.isoformat(),
                    "wind_mph": 0.0,
                    "rain_in_per_hr": 0.0,
                    "snow_in_per_hr": 0.0,
                    "temperature_f": 70.0,
                    "risk_level": "Low",
                    "risk_level_numeric": 0,
                })
    
    return {
        "departure_time": departure_time.isoformat(),
        "num_points": len(sampled_points),
        "num_hours": num_hours,
        "points": all_points,
    }
