"""
Weather service using Open-Meteo API.
Fetches forecast data for checkpoint coordinates and ETAs with retry logic.
"""

import time
import requests
from datetime import datetime, timedelta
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
        
        Args:
            checkpoints: List of checkpoint dicts with lat, lon, eta, index
            
        Returns:
            Tuple of (List[CheckpointWeather], List[warnings])
        """
        if not checkpoints:
            return [], []
        
        results: List[CheckpointWeather] = []
        warnings: List[str] = []
        beyond_forecast_warned = False
        
        for checkpoint in checkpoints:
            lat = checkpoint["lat"]
            lon = checkpoint["lon"]
            eta_str = checkpoint["eta"]
            index = checkpoint["index"]
            
            try:
                eta = datetime.fromisoformat(eta_str.replace("Z", "+00:00"))
            except (ValueError, TypeError):
                eta = datetime.now()
            
            # Determine date range for forecast
            start_date = eta.strftime("%Y-%m-%d")
            # Request a few extra days to ensure coverage
            end_date = (eta + timedelta(days=2)).strftime("%Y-%m-%d")
            
            try:
                forecast_data = self._fetch_forecast(lat, lon, start_date, end_date)
                hourly = forecast_data.get("hourly", {})
                weather, is_beyond = self._find_closest_forecast(hourly, eta)
                
                if is_beyond and not beyond_forecast_warned:
                    warnings.append(
                        f"Some checkpoint ETAs exceed available forecast data. "
                        f"Weather estimates for late checkpoints are based on the latest available forecast."
                    )
                    beyond_forecast_warned = True
                    
            except (WeatherError, WeatherServiceUnavailable) as e:
                logger.warning(f"Weather fetch failed for checkpoint {index}: {e}")
                # Use default weather on error
                weather = {
                    "wind_mph": 0.0,
                    "rain_in_per_hr": 0.0,
                    "snow_in_per_hr": 0.0,
                    "temperature_f": 70.0,
                    "forecast_time": eta.isoformat(),
                }
            
            results.append({
                "checkpoint_index": index,
                "lat": lat,
                "lon": lon,
                "eta": eta_str,
                "weather": weather,
            })
        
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
