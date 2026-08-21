from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any


class FilteredSNP(BaseModel):
    rs_id: str
    chromosome: str = ""
    position: Optional[int] = None
    genotype_dosage: int = Field(..., ge=0, le=2)


class UserProfile(BaseModel):
    age: int = Field(default=30, ge=1, le=120)
    sex: str = "unknown"
    ancestry: str = "south_asian"
    bmi: Optional[float] = None
    smoking: bool = False
    alcohol: bool = False
    exercise_days_per_week: int = Field(default=3, ge=0, le=7)
    diet_type: str = "balanced"
    family_history: List[str] = []
    existing_conditions: List[str] = []


class AnalysisRequest(BaseModel):
    filtered_snps: List[FilteredSNP]
    user_profile: UserProfile
    edge_stats: Optional[dict] = None


class AnalysisResponse(BaseModel):
    report_id: str
    prs_results: Dict[str, Any]
    fused_results: Dict[str, Any]
    shap_charts: Dict[str, str]
    explanations: Dict[str, Any]
    pdf_base64: Optional[str] = None
    processing_time_sec: float
    timestamp: str
