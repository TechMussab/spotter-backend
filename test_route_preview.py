"""
Test script for route preview endpoint.
Run with: python test_route_preview.py
"""

import requests
import json
from datetime import datetime, timedelta

BASE_URL = "http://localhost:8000"

def test_route_preview():
    """Test the route preview endpoint."""
    
    # Calculate a departure time tomorrow at 8am
    tomorrow = datetime.now() + timedelta(days=1)
    departure = tomorrow.replace(hour=8, minute=0, second=0, microsecond=0)
    
    payload = {
        "origin": "Denver, CO",
        "destination": "Kansas City, MO",
        "departure_datetime": departure.isoformat(),
        "load_weight_lbs": 40000,
        "sample_interval_miles": 50,
    }
    
    print("=" * 60)
    print("Testing Route Preview Endpoint")
    print("=" * 60)
    print(f"\nRequest URL: POST {BASE_URL}/api/routes/preview/")
    print(f"Payload: {json.dumps(payload, indent=2)}")
    print("\nSending request...")
    
    try:
        response = requests.post(
            f"{BASE_URL}/api/routes/preview/",
            json=payload,
            timeout=120,
        )
        
        print(f"\nStatus Code: {response.status_code}")
        
        if response.status_code == 200:
            data = response.json()
            print("\n✓ Success!")
            print(f"\nOrigin: {data['origin']['display_name']}")
            print(f"Destination: {data['destination']['display_name']}")
            print(f"Departure: {data['departure_datetime']}")
            print(f"\nRoutes Generated: {len(data['routes'])}")
            
            for i, route in enumerate(data['routes'], 1):
                print(f"\n--- Route {i}: {route['label']} ---")
                print(f"  Distance: {route['distance_miles']:.1f} miles")
                print(f"  Duration: {route['duration_hours']:.1f} hours")
                print(f"  Checkpoints: {len(route['checkpoints'])}")
                
                # Show first and last checkpoint with weather
                if route['checkpoints']:
                    first = route['checkpoints'][0]
                    last = route['checkpoints'][-1]
                    
                    print(f"\n  First checkpoint:")
                    print(f"    Location: ({first['lat']}, {first['lon']})")
                    print(f"    ETA: {first['eta']}")
                    if first.get('weather'):
                        w = first['weather']
                        print(f"    Weather: {w['temperature_f']}°F, Wind: {w['wind_mph']} mph")
                        print(f"             Rain: {w['rain_in_per_hr']} in/hr, Snow: {w['snow_in_per_hr']} in/hr")
                    
                    print(f"\n  Last checkpoint:")
                    print(f"    Location: ({last['lat']}, {last['lon']})")
                    print(f"    ETA: {last['eta']}")
                    if last.get('weather'):
                        w = last['weather']
                        print(f"    Weather: {w['temperature_f']}°F, Wind: {w['wind_mph']} mph")
                        print(f"             Rain: {w['rain_in_per_hr']} in/hr, Snow: {w['snow_in_per_hr']} in/hr")
            
            # Save full response to file for inspection
            with open("route_preview_response.json", "w") as f:
                json.dump(data, f, indent=2)
            print("\n\nFull response saved to route_preview_response.json")
            
        else:
            print(f"\n✗ Error Response:")
            print(json.dumps(response.json(), indent=2))
            
    except requests.exceptions.Timeout:
        print("\n✗ Request timed out (>120 seconds)")
    except requests.exceptions.ConnectionError:
        print("\n✗ Could not connect to server. Is Django running?")
    except Exception as e:
        print(f"\n✗ Error: {str(e)}")

if __name__ == "__main__":
    test_route_preview()
