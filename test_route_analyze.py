"""
Test script for route analysis endpoint.
Run with: python test_route_analyze.py
"""

import requests
import json
from datetime import datetime, timedelta

BASE_URL = "http://localhost:8000"

def test_route_analyze():
    """Test the route analyze endpoint."""
    
    # Calculate a departure time tomorrow at 8am
    tomorrow = datetime.now() + timedelta(days=1)
    departure = tomorrow.replace(hour=8, minute=0, second=0, microsecond=0)
    
    payload = {
        "origin": "Denver, CO",
        "destination": "Kansas City, MO",
        "departure_datetime": departure.isoformat(),
        "load_weight_lbs": 45000,  # Heavy load to test load rules
        "sample_interval_miles": 50,
    }
    
    print("=" * 70)
    print("Testing Route Analysis Endpoint")
    print("=" * 70)
    print(f"\nRequest URL: POST {BASE_URL}/api/routes/analyze/")
    print(f"Payload: {json.dumps(payload, indent=2)}")
    print("\nSending request...")
    
    try:
        response = requests.post(
            f"{BASE_URL}/api/routes/analyze/",
            json=payload,
            timeout=120,
        )
        
        print(f"\nStatus Code: {response.status_code}")
        
        if response.status_code == 200:
            data = response.json()
            print("\n✓ Success!")
            print(f"\n{'='*70}")
            print("TRIP SUMMARY")
            print("="*70)
            print(f"Origin: {data['origin']['display_name']}")
            print(f"Destination: {data['destination']['display_name']}")
            print(f"Departure: {data['departure_datetime']}")
            print(f"Load Weight: {data['load_weight_lbs']:,} lbs")
            print(f"\nHas Safe Route: {'Yes' if data['has_safe_route'] else 'No - All routes have hazards'}")
            
            print(f"\n{'='*70}")
            print("RECOMMENDATION")
            print("="*70)
            print(f"\n{data['recommendation_summary']}")
            
            print(f"\n{'='*70}")
            print("ROUTE ANALYSIS")
            print("="*70)
            
            for route in data['routes']:
                ranking = route.get('ranking', {})
                score = route.get('score', {})
                mileage = score.get('mileage_by_risk', {})
                
                rec_badge = "✓ RECOMMENDED" if ranking.get('is_recommended') else ""
                
                print(f"\n{'─'*70}")
                print(f"Route {ranking.get('rank', '?')}: {route['label']} {rec_badge}")
                print(f"{'─'*70}")
                print(f"  Distance: {route['distance_miles']:.1f} miles")
                print(f"  Duration: {route['duration_hours']:.1f} hours")
                print(f"  Average Risk Score: {score.get('average_risk_score', 0):.2f}/5")
                print(f"  Max Risk Level: {score.get('max_risk_level', 'Unknown')}")
                
                print(f"\n  Mileage by Risk Tier:")
                print(f"    Low:       {mileage.get('low_miles', 0):>7.1f} mi")
                print(f"    Moderate:  {mileage.get('moderate_miles', 0):>7.1f} mi")
                print(f"    High:      {mileage.get('high_miles', 0):>7.1f} mi")
                print(f"    Severe:    {mileage.get('severe_miles', 0):>7.1f} mi")
                print(f"    No Travel: {mileage.get('no_travel_miles', 0):>7.1f} mi")
                print(f"    {'─'*25}")
                print(f"    Total:     {mileage.get('total_miles', 0):>7.1f} mi")
                
                print(f"\n  Risk Summary: {score.get('risk_summary', 'N/A')}")
                print(f"  Recommendation Reason: {ranking.get('recommendation_reason', 'N/A')}")
                
                # Show warnings if any
                warnings = ranking.get('warnings', [])
                if warnings:
                    print(f"\n  ⚠️  WARNINGS:")
                    for warning in warnings:
                        print(f"      {warning}")
                
                # Show sample checkpoints with risk
                checkpoints = route.get('checkpoints', [])
                if checkpoints:
                    print(f"\n  Checkpoint Samples (showing 3 of {len(checkpoints)}):")
                    sample_indices = [0, len(checkpoints)//2, -1]
                    for idx in sample_indices:
                        cp = checkpoints[idx]
                        risk = cp.get('risk', {})
                        weather = cp.get('weather', {})
                        
                        risk_label = risk.get('risk_level', 'Unknown')
                        load_flag = " [LOAD RULE]" if risk.get('load_rule_applied') else ""
                        
                        print(f"    Mile {cp['cumulative_miles']:>5.0f}: {risk_label}{load_flag}")
                        if weather:
                            print(f"              Wind: {weather.get('wind_mph', 0):.0f} mph, "
                                  f"Rain: {weather.get('rain_in_per_hr', 0):.2f} in/hr, "
                                  f"Snow: {weather.get('snow_in_per_hr', 0):.1f} in/hr")
                
                # Heatmap points summary
                heatmap = score.get('heatmap_points', [])
                print(f"\n  Heatmap Points: {len(heatmap)} points for visualization")
            
            # Save full response to file
            with open("route_analyze_response.json", "w") as f:
                json.dump(data, f, indent=2)
            print(f"\n{'='*70}")
            print("Full response saved to route_analyze_response.json")
            
        else:
            print(f"\n✗ Error Response:")
            print(json.dumps(response.json(), indent=2))
            
    except requests.exceptions.Timeout:
        print("\n✗ Request timed out (>120 seconds)")
    except requests.exceptions.ConnectionError:
        print("\n✗ Could not connect to server. Is Django running?")
    except Exception as e:
        print(f"\n✗ Error: {str(e)}")
        import traceback
        traceback.print_exc()


def test_load_rule_scenarios():
    """Test various load weight scenarios."""
    
    tomorrow = datetime.now() + timedelta(days=1)
    departure = tomorrow.replace(hour=8, minute=0, second=0, microsecond=0)
    
    scenarios = [
        ("Light load (10,000 lbs)", 10000),
        ("Medium load (30,000 lbs)", 30000),
        ("Heavy load (45,000 lbs)", 45000),
        ("Max load (80,000 lbs)", 80000),
    ]
    
    print(f"\n{'='*70}")
    print("LOAD WEIGHT RULE SCENARIOS")
    print("="*70)
    
    for name, weight in scenarios:
        payload = {
            "origin": "Denver, CO",
            "destination": "Kansas City, MO",
            "departure_datetime": departure.isoformat(),
            "load_weight_lbs": weight,
            "sample_interval_miles": 50,
        }
        
        try:
            response = requests.post(
                f"{BASE_URL}/api/routes/analyze/",
                json=payload,
                timeout=120,
            )
            
            if response.status_code == 200:
                data = response.json()
                recommended = next(
                    (r for r in data['routes'] if r.get('ranking', {}).get('is_recommended')),
                    data['routes'][0]
                )
                score = recommended.get('score', {})
                mileage = score.get('mileage_by_risk', {})
                
                print(f"\n{name}:")
                print(f"  Recommended: {recommended['label']}")
                print(f"  Avg Risk: {score.get('average_risk_score', 0):.2f}")
                print(f"  No Travel Miles: {mileage.get('no_travel_miles', 0):.1f}")
                print(f"  Severe Miles: {mileage.get('severe_miles', 0):.1f}")
                
                # Check for load rule applications
                load_rule_count = sum(
                    1 for cp in recommended.get('checkpoints', [])
                    if cp.get('risk', {}).get('load_rule_applied')
                )
                if load_rule_count > 0:
                    print(f"  ⚠️  Load rules applied at {load_rule_count} checkpoint(s)")
            else:
                print(f"\n{name}: Error - {response.status_code}")
                
        except Exception as e:
            print(f"\n{name}: Error - {str(e)}")


if __name__ == "__main__":
    test_route_analyze()
    # Uncomment to test load scenarios (makes multiple API calls)
    # test_load_rule_scenarios()
