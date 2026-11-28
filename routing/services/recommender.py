"""
Route recommendation engine.
Ranks routes by safety and efficiency criteria.
"""

from typing import TypedDict, List, Optional, Tuple
from dataclasses import dataclass

from .route_scorer import RouteScoreResult


class RouteRanking(TypedDict):
    """Ranking result for a single route."""
    route_id: str
    rank: int
    is_recommended: bool
    recommendation_score: float  # Lower is better
    recommendation_reason: str
    warnings: List[str]


class RecommendationResult(TypedDict):
    """Complete recommendation result."""
    recommended_route_id: str
    recommendation_summary: str
    route_rankings: List[RouteRanking]
    has_safe_route: bool  # True if at least one route has no No Travel segments


@dataclass
class RankingCriteria:
    """Criteria values for ranking comparison."""
    no_travel_miles: float
    severe_miles: float
    high_miles: float
    average_risk_score: float
    duration_hours: float
    
    def to_tuple(self) -> Tuple[float, float, float, float, float]:
        """Convert to tuple for comparison (lower is better for all)."""
        return (
            self.no_travel_miles,
            self.severe_miles,
            self.high_miles,
            self.average_risk_score,
            self.duration_hours,
        )


class RouteRecommender:
    """
    Route recommendation engine.
    
    Ranking priority (in order):
    1. Fewest no_travel_miles (but surface warnings)
    2. Fewest severe_miles
    3. Fewest high_miles
    4. Lowest average_risk_score
    5. Shortest duration_hours
    """
    
    def _extract_criteria(
        self,
        route: dict,
        score: RouteScoreResult,
    ) -> RankingCriteria:
        """Extract ranking criteria from route and score."""
        mileage = score.get("mileage_by_risk", {})
        return RankingCriteria(
            no_travel_miles=mileage.get("no_travel_miles", 0),
            severe_miles=mileage.get("severe_miles", 0),
            high_miles=mileage.get("high_miles", 0),
            average_risk_score=score.get("average_risk_score", 1.0),
            duration_hours=route.get("duration_hours", 0),
        )
    
    def _calculate_recommendation_score(
        self,
        criteria: RankingCriteria,
    ) -> float:
        """
        Calculate a composite recommendation score.
        
        Lower score is better. Weights emphasize safety over speed.
        """
        # Weights: no_travel is heavily penalized, then severe, etc.
        score = (
            criteria.no_travel_miles * 1000 +  # Massive penalty for No Travel
            criteria.severe_miles * 100 +       # Heavy penalty for Severe
            criteria.high_miles * 10 +          # Moderate penalty for High
            criteria.average_risk_score * 5 +   # Light weight for avg risk
            criteria.duration_hours * 1         # Minimal weight for duration
        )
        return round(score, 2)
    
    def _generate_recommendation_reason(
        self,
        route: dict,
        score: RouteScoreResult,
        all_routes: List[dict],
        all_scores: List[RouteScoreResult],
    ) -> str:
        """
        Generate human-readable reason why this route is recommended.
        """
        mileage = score.get("mileage_by_risk", {})
        route_label = route.get("label", "This route")
        
        reasons = []
        
        # Check if this route has the fewest hazardous miles
        has_no_travel = mileage.get("no_travel_miles", 0) > 0
        has_severe = mileage.get("severe_miles", 0) > 0
        
        # Compare with other routes
        other_no_travel = [
            s.get("mileage_by_risk", {}).get("no_travel_miles", 0)
            for s in all_scores if s["route_id"] != score["route_id"]
        ]
        other_severe = [
            s.get("mileage_by_risk", {}).get("severe_miles", 0)
            for s in all_scores if s["route_id"] != score["route_id"]
        ]
        
        # Safety reasons
        if not has_no_travel:
            if any(nt > 0 for nt in other_no_travel):
                reasons.append("avoids all No Travel conditions")
            else:
                reasons.append("clear of No Travel conditions")
        
        if not has_severe:
            if any(s > 0 for s in other_severe):
                reasons.append("avoids Severe weather segments")
        elif has_severe:
            severe_miles = mileage.get("severe_miles", 0)
            if other_severe and severe_miles < min(other_severe):
                reasons.append(f"has least Severe exposure ({severe_miles:.1f} mi)")
        
        # Risk score comparison
        avg_risk = score.get("average_risk_score", 1.0)
        other_risks = [
            s.get("average_risk_score", 1.0)
            for s in all_scores if s["route_id"] != score["route_id"]
        ]
        if other_risks and avg_risk < min(other_risks):
            reasons.append(f"lowest average risk ({avg_risk:.1f}/5)")
        
        # Duration comparison
        duration = route.get("duration_hours", 0)
        other_durations = [
            r.get("duration_hours", 0)
            for r in all_routes if r.get("id") != route.get("id")
        ]
        if other_durations and duration <= min(other_durations):
            reasons.append(f"fastest at {duration:.1f} hours")
        
        # Build final reason
        if reasons:
            return f"{route_label} is recommended: {', '.join(reasons)}."
        else:
            return f"{route_label} is recommended as the best available option."
    
    def _generate_warnings(
        self,
        route: dict,
        score: RouteScoreResult,
    ) -> List[str]:
        """Generate warning messages for a route."""
        warnings = []
        mileage = score.get("mileage_by_risk", {})
        
        if mileage.get("no_travel_miles", 0) > 0:
            warnings.append(
                f"⚠️ ROUTE CONTAINS {mileage['no_travel_miles']:.1f} MILES OF NO TRAVEL CONDITIONS - "
                f"Consider delaying departure or alternative transportation"
            )
        
        if mileage.get("severe_miles", 0) > 0:
            warnings.append(
                f"⚠️ Route has {mileage['severe_miles']:.1f} miles of Severe conditions - "
                f"Exercise extreme caution"
            )
        
        if score.get("no_travel_segments", 0) > 0:
            warnings.append(
                f"Route has {score['no_travel_segments']} checkpoint(s) with No Travel advisory"
            )
        
        return warnings
    
    def rank_routes(
        self,
        routes: List[dict],
        scores: List[RouteScoreResult],
    ) -> RecommendationResult:
        """
        Rank routes and determine recommendation.
        
        Args:
            routes: List of route dicts with id, label, duration_hours
            scores: List of RouteScoreResult for each route
            
        Returns:
            RecommendationResult with rankings and recommendation
        """
        if not routes or not scores:
            return {
                "recommended_route_id": "",
                "recommendation_summary": "No routes available for recommendation",
                "route_rankings": [],
                "has_safe_route": False,
            }
        
        # Build score lookup
        score_by_id = {s["route_id"]: s for s in scores}
        
        # Calculate criteria for each route
        route_criteria = []
        for route in routes:
            route_id = route.get("id", "")
            score = score_by_id.get(route_id)
            if score:
                criteria = self._extract_criteria(route, score)
                route_criteria.append((route, score, criteria))
        
        # Sort by criteria tuple (lexicographic comparison)
        # Lower values are better for all criteria
        route_criteria.sort(key=lambda x: x[2].to_tuple())
        
        # Generate rankings
        rankings: List[RouteRanking] = []
        for rank, (route, score, criteria) in enumerate(route_criteria, 1):
            route_id = route.get("id", "")
            is_recommended = (rank == 1)
            
            # Generate reason only for recommended route
            if is_recommended:
                reason = self._generate_recommendation_reason(
                    route, score, routes, scores
                )
            else:
                # Brief reason for non-recommended routes
                mileage = score.get("mileage_by_risk", {})
                if mileage.get("no_travel_miles", 0) > 0:
                    reason = f"Has {mileage['no_travel_miles']:.1f} miles of No Travel conditions"
                elif mileage.get("severe_miles", 0) > 0:
                    reason = f"Has {mileage['severe_miles']:.1f} miles of Severe conditions"
                elif criteria.duration_hours > route_criteria[0][2].duration_hours:
                    extra_time = criteria.duration_hours - route_criteria[0][2].duration_hours
                    reason = f"Takes {extra_time:.1f} hours longer than recommended route"
                else:
                    reason = "Higher overall risk compared to recommended route"
            
            warnings = self._generate_warnings(route, score)
            
            rankings.append({
                "route_id": route_id,
                "rank": rank,
                "is_recommended": is_recommended,
                "recommendation_score": self._calculate_recommendation_score(criteria),
                "recommendation_reason": reason,
                "warnings": warnings,
            })
        
        # Get recommended route info
        recommended = route_criteria[0] if route_criteria else None
        recommended_id = recommended[0].get("id", "") if recommended else ""
        
        # Check if any route is safe (no No Travel)
        has_safe = any(
            s.get("mileage_by_risk", {}).get("no_travel_miles", 0) == 0
            for s in scores
        )
        
        # Build summary
        if recommended:
            route_name = recommended[0].get("label", "Selected route")
            score = recommended[1]
            mileage = score.get("mileage_by_risk", {})
            
            if mileage.get("no_travel_miles", 0) > 0:
                summary = (
                    f"⚠️ All routes contain hazardous conditions. {route_name} is the least risky option "
                    f"but has {mileage['no_travel_miles']:.1f} miles of No Travel conditions. "
                    f"Consider delaying your departure."
                )
            elif mileage.get("severe_miles", 0) > 0:
                summary = (
                    f"{route_name} recommended with caution: {mileage['severe_miles']:.1f} miles of "
                    f"Severe conditions expected. Total distance: {mileage['total_miles']:.1f} miles, "
                    f"Duration: {recommended[0].get('duration_hours', 0):.1f} hours."
                )
            else:
                summary = (
                    f"{route_name} recommended: Favorable conditions expected. "
                    f"Total distance: {mileage['total_miles']:.1f} miles, "
                    f"Duration: {recommended[0].get('duration_hours', 0):.1f} hours, "
                    f"Average risk: {score.get('average_risk_score', 1):.1f}/5."
                )
        else:
            summary = "Unable to generate recommendation - no valid routes found."
        
        return {
            "recommended_route_id": recommended_id,
            "recommendation_summary": summary,
            "route_rankings": rankings,
            "has_safe_route": has_safe,
        }


# Module-level singleton
_recommender = None


def get_recommender() -> RouteRecommender:
    """Get or create the recommender singleton."""
    global _recommender
    if _recommender is None:
        _recommender = RouteRecommender()
    return _recommender


def rank_routes(
    routes: List[dict],
    scores: List[RouteScoreResult],
) -> RecommendationResult:
    """Convenience function to rank routes."""
    return get_recommender().rank_routes(routes, scores)
