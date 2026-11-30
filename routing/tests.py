"""
Unit tests for routing services.
Tests risk engine thresholds, load rules, scoring, and recommendation logic.
"""

from django.test import TestCase
from datetime import datetime, timedelta
from django.utils import timezone

from .services.risk_engine import (
    RiskEngine,
    RiskLevel,
    assess_checkpoint,
    assess_route_checkpoints,
)
from .services.route_scorer import RouteScorer, score_route
from .services.recommender import RouteRecommender, rank_routes


class RiskEngineWindThresholdTests(TestCase):
    """Test wind speed threshold classifications."""
    
    def setUp(self):
        self.engine = RiskEngine()
    
    def test_wind_low_boundary(self):
        """Wind < 25 mph should be Low risk."""
        result = self.engine.classify_wind(0)
        self.assertEqual(result.risk_level, RiskLevel.LOW)
        
        result = self.engine.classify_wind(24.9)
        self.assertEqual(result.risk_level, RiskLevel.LOW)
    
    def test_wind_moderate_boundaries(self):
        """Wind 25-34 mph should be Moderate risk."""
        result = self.engine.classify_wind(25)
        self.assertEqual(result.risk_level, RiskLevel.MODERATE)
        
        result = self.engine.classify_wind(34)
        self.assertEqual(result.risk_level, RiskLevel.MODERATE)
        
        result = self.engine.classify_wind(34.9)
        self.assertEqual(result.risk_level, RiskLevel.MODERATE)
    
    def test_wind_high_boundaries(self):
        """Wind 35-44 mph should be High risk."""
        result = self.engine.classify_wind(35)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
        
        result = self.engine.classify_wind(44)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
        
        result = self.engine.classify_wind(44.9)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
    
    def test_wind_severe_boundaries(self):
        """Wind 45-54 mph should be Severe risk."""
        result = self.engine.classify_wind(45)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        
        result = self.engine.classify_wind(54)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        
        result = self.engine.classify_wind(54.9)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
    
    def test_wind_no_travel_boundary(self):
        """Wind >= 55 mph should be No Travel."""
        result = self.engine.classify_wind(55)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
        
        result = self.engine.classify_wind(100)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)


class RiskEngineRainThresholdTests(TestCase):
    """Test rain intensity threshold classifications."""
    
    def setUp(self):
        self.engine = RiskEngine()
    
    def test_rain_low_boundary(self):
        """Rain < 0.10 in/hr should be Low risk."""
        result = self.engine.classify_rain(0)
        self.assertEqual(result.risk_level, RiskLevel.LOW)
        
        result = self.engine.classify_rain(0.09)
        self.assertEqual(result.risk_level, RiskLevel.LOW)
    
    def test_rain_moderate_boundaries(self):
        """Rain 0.10-0.25 in/hr should be Moderate risk."""
        result = self.engine.classify_rain(0.10)
        self.assertEqual(result.risk_level, RiskLevel.MODERATE)
        
        result = self.engine.classify_rain(0.24)
        self.assertEqual(result.risk_level, RiskLevel.MODERATE)
    
    def test_rain_high_boundaries(self):
        """Rain 0.25-0.50 in/hr should be High risk."""
        result = self.engine.classify_rain(0.25)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
        
        result = self.engine.classify_rain(0.49)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
    
    def test_rain_severe_boundaries(self):
        """Rain 0.50-1.00 in/hr should be Severe risk."""
        result = self.engine.classify_rain(0.50)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        
        result = self.engine.classify_rain(1.00)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
    
    def test_rain_no_travel_boundary(self):
        """Rain > 1.00 in/hr should be No Travel."""
        result = self.engine.classify_rain(1.01)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
        
        result = self.engine.classify_rain(2.0)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)


class RiskEngineSnowThresholdTests(TestCase):
    """Test snowfall intensity threshold classifications."""
    
    def setUp(self):
        self.engine = RiskEngine()
    
    def test_snow_low_boundary(self):
        """Snow < 0.5 in/hr should be Low risk."""
        result = self.engine.classify_snow(0)
        self.assertEqual(result.risk_level, RiskLevel.LOW)
        
        result = self.engine.classify_snow(0.49)
        self.assertEqual(result.risk_level, RiskLevel.LOW)
    
    def test_snow_moderate_boundaries(self):
        """Snow 0.5-1.0 in/hr should be Moderate risk."""
        result = self.engine.classify_snow(0.5)
        self.assertEqual(result.risk_level, RiskLevel.MODERATE)
        
        result = self.engine.classify_snow(0.99)
        self.assertEqual(result.risk_level, RiskLevel.MODERATE)
    
    def test_snow_high_boundaries(self):
        """Snow 1.0-2.0 in/hr should be High risk."""
        result = self.engine.classify_snow(1.0)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
        
        result = self.engine.classify_snow(1.99)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
    
    def test_snow_severe_boundaries(self):
        """Snow 2.0-3.0 in/hr should be Severe risk."""
        result = self.engine.classify_snow(2.0)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        
        result = self.engine.classify_snow(3.0)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
    
    def test_snow_no_travel_boundary(self):
        """Snow > 3.0 in/hr should be No Travel."""
        result = self.engine.classify_snow(3.01)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
        
        result = self.engine.classify_snow(5.0)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)


class RiskEngineLoadRuleTests(TestCase):
    """Test load weight rule applications."""
    
    def setUp(self):
        self.engine = RiskEngine()
    
    def test_load_rule_wind_55_any_load(self):
        """Wind >= 55 mph should be No Travel for any load."""
        # Light load
        risk, applied, reason = self.engine.apply_load_rules(55, 10000, RiskLevel.HIGH)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)
        self.assertTrue(applied)
        self.assertIn("55", reason)
        
        # Heavy load
        risk, applied, reason = self.engine.apply_load_rules(60, 80000, RiskLevel.SEVERE)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)
        self.assertTrue(applied)
    
    def test_load_rule_wind_45_54_heavy_load(self):
        """Wind 45-54 mph with load > 30000 lbs should be No Travel."""
        # Load at boundary
        risk, applied, reason = self.engine.apply_load_rules(50, 30001, RiskLevel.SEVERE)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)
        self.assertTrue(applied)
        self.assertIn("30,000", reason)
        
        # Load below boundary should not trigger
        risk, applied, reason = self.engine.apply_load_rules(50, 30000, RiskLevel.SEVERE)
        self.assertEqual(risk, RiskLevel.SEVERE)
        self.assertFalse(applied)
        
        # Wind at lower boundary
        risk, applied, reason = self.engine.apply_load_rules(45, 35000, RiskLevel.HIGH)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)
        self.assertTrue(applied)
        
        # Wind at upper boundary
        risk, applied, reason = self.engine.apply_load_rules(54, 40000, RiskLevel.SEVERE)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)
        self.assertTrue(applied)
    
    def test_load_rule_wind_35_44_very_heavy_load(self):
        """Wind 35-44 mph with load > 40000 lbs should escalate to Severe."""
        # Load above boundary with lower risk
        risk, applied, reason = self.engine.apply_load_rules(40, 40001, RiskLevel.MODERATE)
        self.assertEqual(risk, RiskLevel.SEVERE)
        self.assertTrue(applied)
        self.assertIn("40,000", reason)
        
        # Load at boundary should not trigger
        risk, applied, reason = self.engine.apply_load_rules(40, 40000, RiskLevel.MODERATE)
        self.assertEqual(risk, RiskLevel.MODERATE)
        self.assertFalse(applied)
        
        # Already Severe should not change
        risk, applied, reason = self.engine.apply_load_rules(40, 50000, RiskLevel.SEVERE)
        self.assertEqual(risk, RiskLevel.SEVERE)
        self.assertFalse(applied)
        
        # Wind boundaries
        risk, applied, reason = self.engine.apply_load_rules(35, 45000, RiskLevel.HIGH)
        self.assertEqual(risk, RiskLevel.SEVERE)
        self.assertTrue(applied)
        
        risk, applied, reason = self.engine.apply_load_rules(44, 45000, RiskLevel.HIGH)
        self.assertEqual(risk, RiskLevel.SEVERE)
        self.assertTrue(applied)
    
    def test_load_rules_have_no_gaps_for_fractional_wind(self):
        """
        Weather APIs return fractional wind speeds. The band 44 < wind < 45
        must still follow the 35-44 rule, and 54 < wind < 55 the 45-54 rule.
        """
        engine = self.engine

        # 44.5 mph is High on its own; a 50,000 lb load makes it Severe
        base = engine.classify_wind(44.5).risk_level
        self.assertEqual(base, RiskLevel.HIGH)
        risk, applied, _ = engine.apply_load_rules(44.5, 50000, base)
        self.assertEqual(risk, RiskLevel.SEVERE)
        self.assertTrue(applied)

        # 54.5 mph is Severe on its own; a 35,000 lb load makes it No Travel
        base = engine.classify_wind(54.5).risk_level
        self.assertEqual(base, RiskLevel.SEVERE)
        risk, applied, _ = engine.apply_load_rules(54.5, 35000, base)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)
        self.assertTrue(applied)

        # Loads at or below the limits are unaffected in the same bands
        self.assertFalse(engine.apply_load_rules(44.5, 40000, RiskLevel.HIGH)[1])
        self.assertFalse(engine.apply_load_rules(54.5, 30000, RiskLevel.SEVERE)[1])

    def test_no_load_rule_applied_safe_conditions(self):
        """Safe conditions should not trigger load rules."""
        risk, applied, reason = self.engine.apply_load_rules(20, 80000, RiskLevel.LOW)
        self.assertEqual(risk, RiskLevel.LOW)
        self.assertFalse(applied)
        self.assertIsNone(reason)


class RiskEngineCheckpointAssessmentTests(TestCase):
    """Test checkpoint risk assessment combining all factors."""
    
    def setUp(self):
        self.engine = RiskEngine()
    
    def test_highest_risk_wins(self):
        """Base risk should be the highest of wind, rain, snow."""
        # High wind, low rain/snow
        result = self.engine.assess_checkpoint(
            0,
            {"wind_mph": 50, "rain_in_per_hr": 0.05, "snow_in_per_hr": 0},
            20000
        )
        self.assertEqual(result["base_risk_level"], "Severe")
        self.assertIn("wind", result["hazards"])
        
        # High rain, low wind/snow
        result = self.engine.assess_checkpoint(
            0,
            {"wind_mph": 10, "rain_in_per_hr": 0.6, "snow_in_per_hr": 0},
            20000
        )
        self.assertEqual(result["base_risk_level"], "Severe")
        self.assertIn("rain", result["hazards"])
        
        # High snow, low wind/rain
        result = self.engine.assess_checkpoint(
            0,
            {"wind_mph": 10, "rain_in_per_hr": 0, "snow_in_per_hr": 2.5},
            20000
        )
        self.assertEqual(result["base_risk_level"], "Severe")
        self.assertIn("snow", result["hazards"])
    
    def test_multiple_hazards_same_level(self):
        """Multiple hazards at same level should all be listed."""
        result = self.engine.assess_checkpoint(
            0,
            {"wind_mph": 50, "rain_in_per_hr": 0.6, "snow_in_per_hr": 0},
            20000
        )
        self.assertEqual(result["base_risk_level"], "Severe")
        self.assertIn("wind", result["hazards"])
        self.assertIn("rain", result["hazards"])
    
    def test_load_rule_escalation_in_checkpoint(self):
        """Load rules should escalate risk and be recorded."""
        result = self.engine.assess_checkpoint(
            0,
            {"wind_mph": 50, "rain_in_per_hr": 0, "snow_in_per_hr": 0},
            35000  # Heavy load with 45-54 mph wind
        )
        self.assertEqual(result["risk_level"], "No Travel")
        self.assertEqual(result["base_risk_level"], "Severe")
        self.assertTrue(result["load_rule_applied"])
    
    def test_safe_conditions(self):
        """Safe conditions should return low risk with no hazards."""
        result = self.engine.assess_checkpoint(
            0,
            {"wind_mph": 10, "rain_in_per_hr": 0.01, "snow_in_per_hr": 0},
            20000
        )
        self.assertEqual(result["risk_level"], "Low")
        self.assertEqual(len(result["hazards"]), 0)
        self.assertFalse(result["load_rule_applied"])


class RouteScorerTests(TestCase):
    """Test route scoring and mileage aggregation."""
    
    def setUp(self):
        self.scorer = RouteScorer()
    
    def test_mileage_breakdown_simple(self):
        """Test basic mileage calculation by risk tier."""
        checkpoints = [
            {"index": 0, "cumulative_miles": 0},
            {"index": 1, "cumulative_miles": 25},
            {"index": 2, "cumulative_miles": 50},
            {"index": 3, "cumulative_miles": 75},
            {"index": 4, "cumulative_miles": 100},
        ]
        risk_assessments = [
            {"checkpoint_index": 0, "risk_level": "Low", "risk_level_numeric": 1},
            {"checkpoint_index": 1, "risk_level": "Low", "risk_level_numeric": 1},
            {"checkpoint_index": 2, "risk_level": "Moderate", "risk_level_numeric": 2},
            {"checkpoint_index": 3, "risk_level": "High", "risk_level_numeric": 3},
            {"checkpoint_index": 4, "risk_level": "Severe", "risk_level_numeric": 4},
        ]
        
        breakdown = self.scorer.calculate_mileage_breakdown(checkpoints, risk_assessments)
        
        self.assertEqual(breakdown["low_miles"], 25)  # 0-25 miles
        self.assertEqual(breakdown["moderate_miles"], 25)  # 25-50 miles
        self.assertEqual(breakdown["high_miles"], 25)  # 50-75 miles
        self.assertEqual(breakdown["severe_miles"], 25)  # 75-100 miles
        self.assertEqual(breakdown["no_travel_miles"], 0)
        self.assertEqual(breakdown["total_miles"], 100)
    
    def test_mileage_breakdown_with_no_travel(self):
        """Test mileage calculation includes No Travel segments."""
        checkpoints = [
            {"index": 0, "cumulative_miles": 0},
            {"index": 1, "cumulative_miles": 50},
            {"index": 2, "cumulative_miles": 100},
        ]
        risk_assessments = [
            {"checkpoint_index": 0, "risk_level": "Low", "risk_level_numeric": 1},
            {"checkpoint_index": 1, "risk_level": "No Travel", "risk_level_numeric": 5},
            {"checkpoint_index": 2, "risk_level": "Low", "risk_level_numeric": 1},
        ]
        
        breakdown = self.scorer.calculate_mileage_breakdown(checkpoints, risk_assessments)
        
        self.assertEqual(breakdown["no_travel_miles"], 50)
        self.assertEqual(breakdown["low_miles"], 50)
        self.assertEqual(breakdown["total_miles"], 100)
    
    def test_average_risk_score_calculation(self):
        """Test weighted average risk score calculation."""
        checkpoints = [
            {"index": 0, "cumulative_miles": 0},
            {"index": 1, "cumulative_miles": 50},  # 50 miles of Low
            {"index": 2, "cumulative_miles": 100},  # 50 miles of Severe
        ]
        risk_assessments = [
            {"checkpoint_index": 0, "risk_level": "Low", "risk_level_numeric": 1},
            {"checkpoint_index": 1, "risk_level": "Low", "risk_level_numeric": 1},
            {"checkpoint_index": 2, "risk_level": "Severe", "risk_level_numeric": 4},
        ]
        
        avg_score = self.scorer.calculate_average_risk_score(checkpoints, risk_assessments)
        
        # Should be weighted average: (50*1 + 50*4) / 100 = 2.5
        self.assertAlmostEqual(avg_score, 2.5, places=1)
    
    def test_heatmap_points_generation(self):
        """Test heatmap point generation."""
        checkpoints = [
            {"index": 0, "lat": 39.0, "lon": -104.0, "cumulative_miles": 0, "eta": "2024-01-01T08:00:00"},
            {"index": 1, "lat": 39.5, "lon": -103.0, "cumulative_miles": 50, "eta": "2024-01-01T09:00:00"},
        ]
        risk_assessments = [
            {
                "checkpoint_index": 0,
                "risk_level": "Low",
                "risk_level_numeric": 1,
                "hazards": [],
                "weather_values": {"wind_mph": 10, "rain_in_per_hr": 0, "snow_in_per_hr": 0},
            },
            {
                "checkpoint_index": 1,
                "risk_level": "High",
                "risk_level_numeric": 3,
                "hazards": ["wind"],
                "weather_values": {"wind_mph": 40, "rain_in_per_hr": 0, "snow_in_per_hr": 0},
            },
        ]
        
        points = self.scorer.generate_heatmap_points(checkpoints, risk_assessments)
        
        self.assertEqual(len(points), 2)
        self.assertEqual(points[0]["risk_level"], "Low")
        self.assertEqual(points[0]["intensity"], 0.0)  # (1-1)/4 = 0
        self.assertEqual(points[1]["risk_level"], "High")
        self.assertEqual(points[1]["intensity"], 0.5)  # (3-1)/4 = 0.5


class RouteRecommenderTests(TestCase):
    """Test route recommendation and ranking logic."""
    
    def setUp(self):
        self.recommender = RouteRecommender()
    
    def _make_route(self, route_id, label, duration):
        """Helper to create a route dict."""
        return {"id": route_id, "label": label, "duration_hours": duration}
    
    def _make_score(self, route_id, no_travel=0, severe=0, high=0, moderate=0, low=100, avg_risk=1.0):
        """Helper to create a score dict."""
        total = no_travel + severe + high + moderate + low
        return {
            "route_id": route_id,
            "mileage_by_risk": {
                "no_travel_miles": no_travel,
                "severe_miles": severe,
                "high_miles": high,
                "moderate_miles": moderate,
                "low_miles": low,
                "total_miles": total,
            },
            "average_risk_score": avg_risk,
            "has_no_travel": no_travel > 0,
            "no_travel_segments": 1 if no_travel > 0 else 0,
        }
    
    def test_priority_1_fewest_no_travel_miles(self):
        """Route with fewest No Travel miles should rank first."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 10),
        ]
        scores = [
            self._make_score("A", no_travel=50, severe=0, avg_risk=1.0),
            self._make_score("B", no_travel=10, severe=100, avg_risk=4.0),  # More severe but less No Travel
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        self.assertEqual(result["recommended_route_id"], "B")
        self.assertEqual(result["route_rankings"][0]["route_id"], "B")
    
    def test_priority_2_fewest_severe_miles(self):
        """With equal No Travel, fewest Severe miles should rank first."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 10),
        ]
        scores = [
            self._make_score("A", no_travel=0, severe=50, high=0, avg_risk=2.0),
            self._make_score("B", no_travel=0, severe=10, high=100, avg_risk=3.0),  # More high but less severe
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        self.assertEqual(result["recommended_route_id"], "B")
    
    def test_priority_3_fewest_high_miles(self):
        """With equal No Travel and Severe, fewest High miles should rank first."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 10),
        ]
        scores = [
            self._make_score("A", severe=0, high=50, avg_risk=2.0),
            self._make_score("B", severe=0, high=10, avg_risk=3.0),
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        self.assertEqual(result["recommended_route_id"], "B")
    
    def test_priority_4_lowest_average_risk(self):
        """With equal hazard miles, lowest average risk should rank first."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 10),
        ]
        scores = [
            self._make_score("A", high=10, avg_risk=2.5),
            self._make_score("B", high=10, avg_risk=1.5),
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        self.assertEqual(result["recommended_route_id"], "B")
    
    def test_priority_5_shortest_duration(self):
        """With all else equal, shortest duration should rank first."""
        routes = [
            self._make_route("A", "Route A", 12),
            self._make_route("B", "Route B", 10),
        ]
        scores = [
            self._make_score("A", avg_risk=1.5),
            self._make_score("B", avg_risk=1.5),
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        self.assertEqual(result["recommended_route_id"], "B")
    
    def test_has_safe_route_flag(self):
        """has_safe_route should be True if any route has no No Travel segments."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 10),
        ]
        
        # Both have No Travel
        scores = [
            self._make_score("A", no_travel=50),
            self._make_score("B", no_travel=10),
        ]
        result = self.recommender.rank_routes(routes, scores)
        self.assertFalse(result["has_safe_route"])
        
        # One is safe
        scores = [
            self._make_score("A", no_travel=50),
            self._make_score("B", no_travel=0),
        ]
        result = self.recommender.rank_routes(routes, scores)
        self.assertTrue(result["has_safe_route"])
    
    def test_warnings_for_no_travel_route(self):
        """Routes with No Travel should have warnings."""
        routes = [self._make_route("A", "Route A", 10)]
        scores = [self._make_score("A", no_travel=50, severe=10)]
        
        result = self.recommender.rank_routes(routes, scores)
        
        warnings = result["route_rankings"][0]["warnings"]
        self.assertTrue(any("NO TRAVEL" in w for w in warnings))
    
    def test_recommendation_reason_generated(self):
        """Recommended route should have a reason."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 12),
        ]
        scores = [
            self._make_score("A", avg_risk=1.5),
            self._make_score("B", avg_risk=2.0),
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        recommended = result["route_rankings"][0]
        self.assertTrue(recommended["is_recommended"])
        self.assertTrue(len(recommended["recommendation_reason"]) > 0)


class IntegrationTests(TestCase):
    """Integration tests combining multiple services."""
    
    def test_full_checkpoint_to_score_pipeline(self):
        """Test full pipeline from checkpoints to route score."""
        # Create mock route
        route = {
            "id": "test-route",
            "label": "Test Route",
            "duration_hours": 5,
        }
        
        # Create checkpoints with weather
        checkpoints = [
            {
                "index": 0,
                "cumulative_miles": 0,
                "lat": 39.0,
                "lon": -104.0,
                "eta": "2024-01-01T08:00:00",
                "weather": {"wind_mph": 10, "rain_in_per_hr": 0, "snow_in_per_hr": 0},
            },
            {
                "index": 1,
                "cumulative_miles": 50,
                "lat": 39.5,
                "lon": -103.0,
                "eta": "2024-01-01T09:00:00",
                "weather": {"wind_mph": 50, "rain_in_per_hr": 0, "snow_in_per_hr": 0},
            },
            {
                "index": 2,
                "cumulative_miles": 100,
                "lat": 40.0,
                "lon": -102.0,
                "eta": "2024-01-01T10:00:00",
                "weather": {"wind_mph": 10, "rain_in_per_hr": 0, "snow_in_per_hr": 0},
            },
        ]
        
        # Assess risk
        risk_assessments = assess_route_checkpoints(checkpoints, 20000)
        
        # Score route
        score = score_route(route, checkpoints, risk_assessments)
        
        # Verify results
        self.assertEqual(score["route_id"], "test-route")
        self.assertGreater(score["mileage_by_risk"]["severe_miles"], 0)
        self.assertTrue(score["max_risk_level_numeric"] >= 4)  # At least Severe
        self.assertGreater(len(score["heatmap_points"]), 0)
    
    def test_full_recommendation_pipeline(self):
        """Test full pipeline from routes to recommendation."""
        routes = [
            {"id": "route-1", "label": "Safe Route", "duration_hours": 12},
            {"id": "route-2", "label": "Risky Route", "duration_hours": 10},
        ]
        
        # Create scores (Safe route is longer but safer)
        scores = [
            {
                "route_id": "route-1",
                "mileage_by_risk": {
                    "no_travel_miles": 0,
                    "severe_miles": 0,
                    "high_miles": 10,
                    "moderate_miles": 20,
                    "low_miles": 170,
                    "total_miles": 200,
                },
                "average_risk_score": 1.3,
                "has_no_travel": False,
                "no_travel_segments": 0,
            },
            {
                "route_id": "route-2",
                "mileage_by_risk": {
                    "no_travel_miles": 0,
                    "severe_miles": 50,
                    "high_miles": 30,
                    "moderate_miles": 20,
                    "low_miles": 80,
                    "total_miles": 180,
                },
                "average_risk_score": 2.5,
                "has_no_travel": False,
                "no_travel_segments": 0,
            },
        ]
        
        result = rank_routes(routes, scores)
        
        # Safe route should be recommended despite longer duration
        self.assertEqual(result["recommended_route_id"], "route-1")
        self.assertTrue(result["has_safe_route"])
        self.assertEqual(result["route_rankings"][0]["rank"], 1)
        self.assertTrue(result["route_rankings"][0]["is_recommended"])


class EdgeCaseTests(TestCase):
    """Edge case tests for boundary conditions and tie-breaking."""
    
    def setUp(self):
        self.recommender = RouteRecommender()
    
    def _make_route(self, route_id, label, duration):
        """Helper to create a route dict."""
        return {"id": route_id, "label": label, "duration_hours": duration}
    
    def _make_score(self, route_id, no_travel=0, severe=0, high=0, moderate=0, low=100, avg_risk=1.0):
        """Helper to create a score dict."""
        total = no_travel + severe + high + moderate + low
        return {
            "route_id": route_id,
            "mileage_by_risk": {
                "no_travel_miles": no_travel,
                "severe_miles": severe,
                "high_miles": high,
                "moderate_miles": moderate,
                "low_miles": low,
                "total_miles": total,
            },
            "average_risk_score": avg_risk,
            "has_no_travel": no_travel > 0,
            "no_travel_segments": 1 if no_travel > 0 else 0,
        }
    
    def test_tie_on_severe_high_avg_fallback_to_duration(self):
        """When severe, high, and avg risk all tie, should fall back to shortest duration."""
        routes = [
            self._make_route("A", "Route A", 12),  # Longer
            self._make_route("B", "Route B", 10),  # Shorter
            self._make_route("C", "Route C", 11),  # Middle
        ]
        # All routes have identical risk metrics
        scores = [
            self._make_score("A", no_travel=0, severe=10, high=20, avg_risk=2.0),
            self._make_score("B", no_travel=0, severe=10, high=20, avg_risk=2.0),
            self._make_score("C", no_travel=0, severe=10, high=20, avg_risk=2.0),
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        # Route B (shortest duration) should be recommended
        self.assertEqual(result["recommended_route_id"], "B")
        self.assertEqual(result["route_rankings"][0]["route_id"], "B")
        self.assertEqual(result["route_rankings"][1]["route_id"], "C")
        self.assertEqual(result["route_rankings"][2]["route_id"], "A")
    
    def test_all_routes_no_travel_still_returns_ranked(self):
        """When all 3 routes have No Travel, should still return all 3 ranked."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 11),
            self._make_route("C", "Route C", 12),
        ]
        # All routes have No Travel, but different amounts
        scores = [
            self._make_score("A", no_travel=50, severe=10, avg_risk=4.0),
            self._make_score("B", no_travel=30, severe=20, avg_risk=3.5),  # Fewest no_travel
            self._make_score("C", no_travel=70, severe=5, avg_risk=4.5),
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        # All routes should be returned
        self.assertEqual(len(result["route_rankings"]), 3)
        
        # Route B (fewest no_travel miles) should be recommended
        self.assertEqual(result["recommended_route_id"], "B")
        
        # has_safe_route should be False since all have No Travel
        self.assertFalse(result["has_safe_route"])
        
        # All routes should have warnings
        for ranking in result["route_rankings"]:
            self.assertTrue(any("NO TRAVEL" in w.upper() for w in ranking["warnings"]))
    
    def test_tie_breaks_at_each_level(self):
        """Test that tie-breaking works correctly at each priority level."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 10),
        ]
        
        # Test 1: Tie on no_travel (both 0), B has fewer severe
        scores = [
            self._make_score("A", no_travel=0, severe=20, high=10, avg_risk=2.0),
            self._make_score("B", no_travel=0, severe=10, high=10, avg_risk=2.0),
        ]
        result = self.recommender.rank_routes(routes, scores)
        self.assertEqual(result["recommended_route_id"], "B")
        
        # Test 2: Tie on no_travel and severe, B has fewer high
        scores = [
            self._make_score("A", no_travel=0, severe=10, high=20, avg_risk=2.0),
            self._make_score("B", no_travel=0, severe=10, high=10, avg_risk=2.0),
        ]
        result = self.recommender.rank_routes(routes, scores)
        self.assertEqual(result["recommended_route_id"], "B")
        
        # Test 3: Tie on no_travel, severe, high, B has lower avg risk
        scores = [
            self._make_score("A", no_travel=0, severe=10, high=10, avg_risk=2.5),
            self._make_score("B", no_travel=0, severe=10, high=10, avg_risk=2.0),
        ]
        result = self.recommender.rank_routes(routes, scores)
        self.assertEqual(result["recommended_route_id"], "B")
    
    def test_complete_tie_all_metrics(self):
        """When all metrics are identical, any route can be recommended."""
        routes = [
            self._make_route("A", "Route A", 10),
            self._make_route("B", "Route B", 10),
        ]
        # Completely identical scores
        scores = [
            self._make_score("A", no_travel=0, severe=10, high=10, avg_risk=2.0),
            self._make_score("B", no_travel=0, severe=10, high=10, avg_risk=2.0),
        ]
        
        result = self.recommender.rank_routes(routes, scores)
        
        # Either route is acceptable, just verify one is recommended
        self.assertIn(result["recommended_route_id"], ["A", "B"])
        self.assertEqual(len(result["route_rankings"]), 2)
    
    def test_empty_routes_returns_empty_recommendation(self):
        """Empty routes list should return empty recommendation."""
        result = self.recommender.rank_routes([], [])
        
        self.assertEqual(result["recommended_route_id"], "")
        self.assertEqual(len(result["route_rankings"]), 0)
        self.assertFalse(result["has_safe_route"])


class RiskEngineBoundaryTests(TestCase):
    """Test exact boundary values for risk thresholds."""
    
    def setUp(self):
        self.engine = RiskEngine()
    
    def test_wind_exact_boundaries(self):
        """Test exact boundary values for wind thresholds."""
        # Exactly at boundary: 24.99 -> Low, 25.0 -> Moderate
        self.assertEqual(self.engine.classify_wind(24.99).risk_level, RiskLevel.LOW)
        self.assertEqual(self.engine.classify_wind(25.0).risk_level, RiskLevel.MODERATE)
        
        # 34.99 -> Moderate, 35.0 -> High
        self.assertEqual(self.engine.classify_wind(34.99).risk_level, RiskLevel.MODERATE)
        self.assertEqual(self.engine.classify_wind(35.0).risk_level, RiskLevel.HIGH)
        
        # 44.99 -> High, 45.0 -> Severe
        self.assertEqual(self.engine.classify_wind(44.99).risk_level, RiskLevel.HIGH)
        self.assertEqual(self.engine.classify_wind(45.0).risk_level, RiskLevel.SEVERE)
        
        # 54.99 -> Severe, 55.0 -> No Travel
        self.assertEqual(self.engine.classify_wind(54.99).risk_level, RiskLevel.SEVERE)
        self.assertEqual(self.engine.classify_wind(55.0).risk_level, RiskLevel.NO_TRAVEL)
    
    def test_rain_exact_boundaries(self):
        """Test exact boundary values for rain thresholds."""
        # 0.099 -> Low, 0.10 -> Moderate
        self.assertEqual(self.engine.classify_rain(0.099).risk_level, RiskLevel.LOW)
        self.assertEqual(self.engine.classify_rain(0.10).risk_level, RiskLevel.MODERATE)
        
        # 0.249 -> Moderate, 0.25 -> High
        self.assertEqual(self.engine.classify_rain(0.249).risk_level, RiskLevel.MODERATE)
        self.assertEqual(self.engine.classify_rain(0.25).risk_level, RiskLevel.HIGH)
        
        # 0.499 -> High, 0.50 -> Severe
        self.assertEqual(self.engine.classify_rain(0.499).risk_level, RiskLevel.HIGH)
        self.assertEqual(self.engine.classify_rain(0.50).risk_level, RiskLevel.SEVERE)
        
        # 1.00 -> Severe (<=), 1.001 -> No Travel (>)
        self.assertEqual(self.engine.classify_rain(1.00).risk_level, RiskLevel.SEVERE)
        self.assertEqual(self.engine.classify_rain(1.001).risk_level, RiskLevel.NO_TRAVEL)
    
    def test_snow_exact_boundaries(self):
        """Test exact boundary values for snow thresholds."""
        # 0.49 -> Low, 0.50 -> Moderate
        self.assertEqual(self.engine.classify_snow(0.49).risk_level, RiskLevel.LOW)
        self.assertEqual(self.engine.classify_snow(0.50).risk_level, RiskLevel.MODERATE)
        
        # 0.99 -> Moderate, 1.0 -> High
        self.assertEqual(self.engine.classify_snow(0.99).risk_level, RiskLevel.MODERATE)
        self.assertEqual(self.engine.classify_snow(1.0).risk_level, RiskLevel.HIGH)
        
        # 1.99 -> High, 2.0 -> Severe
        self.assertEqual(self.engine.classify_snow(1.99).risk_level, RiskLevel.HIGH)
        self.assertEqual(self.engine.classify_snow(2.0).risk_level, RiskLevel.SEVERE)
        
        # 3.0 -> Severe (<=), 3.001 -> No Travel (>)
        self.assertEqual(self.engine.classify_snow(3.0).risk_level, RiskLevel.SEVERE)
        self.assertEqual(self.engine.classify_snow(3.001).risk_level, RiskLevel.NO_TRAVEL)
    
    def test_load_rule_exact_boundaries(self):
        """Test exact boundary values for load weight rules."""
        # Rule 2: wind 45-54 + load > 30000
        # At boundary: 30000 lbs should NOT trigger
        risk, applied, _ = self.engine.apply_load_rules(50, 30000, RiskLevel.SEVERE)
        self.assertFalse(applied)
        
        # Just over boundary: 30001 lbs SHOULD trigger
        risk, applied, _ = self.engine.apply_load_rules(50, 30001, RiskLevel.SEVERE)
        self.assertTrue(applied)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)
        
        # Rule 3: wind 35-44 + load > 40000
        # At boundary: 40000 lbs should NOT trigger
        risk, applied, _ = self.engine.apply_load_rules(40, 40000, RiskLevel.MODERATE)
        self.assertFalse(applied)
        
        # Just over boundary: 40001 lbs SHOULD trigger
        risk, applied, _ = self.engine.apply_load_rules(40, 40001, RiskLevel.MODERATE)
        self.assertTrue(applied)
        self.assertEqual(risk, RiskLevel.SEVERE)
        
        # Wind at boundary: 44 mph with heavy load should trigger
        risk, applied, _ = self.engine.apply_load_rules(44, 45000, RiskLevel.HIGH)
        self.assertTrue(applied)
        
        # Wind at boundary: 45 mph with same load triggers different rule
        risk, applied, _ = self.engine.apply_load_rules(45, 45000, RiskLevel.SEVERE)
        self.assertTrue(applied)
        self.assertEqual(risk, RiskLevel.NO_TRAVEL)  # Rule 2 kicks in
