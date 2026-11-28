"""
Geocoding service using Nominatim OpenStreetMap API.
Provides forward geocoding with caching, timeouts, and retry logic.
"""

import time
import requests
from django.core.cache import cache
from typing import TypedDict
import hashlib
import logging

logger = logging.getLogger(__name__)


class GeocodingResult(TypedDict):
    lat: float
    lon: float
    display_name: str


class GeocodingError(Exception):
    """Raised when geocoding fails to find a location."""
    pass


class GeocodingServiceUnavailable(Exception):
    """Raised when geocoding service is temporarily unavailable."""
    pass


class GeocodingService:
    """
    Geocoding service using Nominatim (OpenStreetMap).
    Implements caching, timeouts, and retry logic to respect usage policies.
    """
    
    BASE_URL = "https://nominatim.openstreetmap.org/search"
    USER_AGENT = "SpotterTruckRouting/1.0 (weather-aware-routing-app)"
    CACHE_TIMEOUT = 86400  # 24 hours in seconds
    REQUEST_TIMEOUT = 10  # seconds
    MAX_RETRIES = 2
    RETRY_DELAY = 1.0  # seconds
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.USER_AGENT,
            "Accept": "application/json",
        })
    
    def _get_cache_key(self, query: str) -> str:
        """Generate a cache key for the geocoding query."""
        normalized = query.strip().lower()
        hash_value = hashlib.md5(normalized.encode()).hexdigest()
        return f"geocode:{hash_value}"
    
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
                
                # Handle rate limiting (429) and server errors (5xx)
                if response.status_code == 429:
                    logger.warning(f"Nominatim rate limited, attempt {attempt + 1}")
                    if attempt < self.MAX_RETRIES:
                        time.sleep(self.RETRY_DELAY * (attempt + 1))
                        continue
                    raise GeocodingServiceUnavailable(
                        "Geocoding service rate limited. Please try again later."
                    )
                
                if response.status_code >= 500:
                    logger.warning(f"Nominatim server error {response.status_code}, attempt {attempt + 1}")
                    if attempt < self.MAX_RETRIES:
                        time.sleep(self.RETRY_DELAY * (attempt + 1))
                        continue
                    raise GeocodingServiceUnavailable(
                        "Geocoding service temporarily unavailable. Please try again later."
                    )
                
                response.raise_for_status()
                return response.json()
                
            except requests.exceptions.Timeout as e:
                last_exception = e
                logger.warning(f"Nominatim timeout, attempt {attempt + 1}")
                if attempt < self.MAX_RETRIES:
                    time.sleep(self.RETRY_DELAY)
                    continue
                    
            except requests.exceptions.ConnectionError as e:
                last_exception = e
                logger.warning(f"Nominatim connection error, attempt {attempt + 1}")
                if attempt < self.MAX_RETRIES:
                    time.sleep(self.RETRY_DELAY)
                    continue
        
        # All retries exhausted
        raise GeocodingServiceUnavailable(
            f"Geocoding service unavailable after {self.MAX_RETRIES + 1} attempts: {str(last_exception)}"
        )
    
    def geocode(self, query: str) -> GeocodingResult:
        """
        Geocode an address or place name to coordinates.
        
        Args:
            query: Address or place name to geocode (e.g., "Denver, CO" or "123 Main St, Chicago, IL")
            
        Returns:
            GeocodingResult with lat, lon, and display_name
            
        Raises:
            GeocodingError: If location cannot be found
            GeocodingServiceUnavailable: If service is temporarily unavailable
        """
        if not query or not query.strip():
            raise GeocodingError("Empty query provided")
        
        query = query.strip()
        cache_key = self._get_cache_key(query)
        
        # Check cache first
        cached_result = cache.get(cache_key)
        if cached_result is not None:
            return cached_result
        
        # Query Nominatim API
        params = {
            "q": query,
            "format": "json",
            "limit": 1,
            "countrycodes": "us",  # Focus on US for truck routing
        }
        
        data = self._make_request(params)
        
        if not data:
            raise GeocodingError(f"Location not found: {query}")
        
        result = data[0]
        geocoding_result: GeocodingResult = {
            "lat": float(result["lat"]),
            "lon": float(result["lon"]),
            "display_name": result["display_name"],
        }
        
        # Cache the result
        cache.set(cache_key, geocoding_result, self.CACHE_TIMEOUT)
        
        return geocoding_result


# Module-level singleton for convenience
_geocoding_service = None


def get_geocoding_service() -> GeocodingService:
    """Get or create the geocoding service singleton."""
    global _geocoding_service
    if _geocoding_service is None:
        _geocoding_service = GeocodingService()
    return _geocoding_service


def geocode(query: str) -> GeocodingResult:
    """
    Convenience function to geocode an address.
    
    Args:
        query: Address or place name
        
    Returns:
        GeocodingResult with lat, lon, display_name
    """
    return get_geocoding_service().geocode(query)
