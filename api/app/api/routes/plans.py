from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession
from app.api.errors import ApiError
from app.models import PlanCategory
from app.schemas import NeedRead, PlanRead, RecommendationRead
from app.services import billing
from app.services.recommend import Need, Recommendation, recommend

router = APIRouter(prefix="/plans", tags=["plans"])


def recommendation_read(rec: Recommendation, need: Need) -> RecommendationRead:
    return RecommendationRead(
        plan=PlanRead.model_validate(rec.plan),
        fits=rec.fits,
        reasons=rec.reasons,
        monthly_cost=rec.monthly_cost,
        alternatives=[PlanRead.model_validate(p) for p in rec.alternatives],
        need=NeedRead(
            data_gb_per_day=round(need.data_mb_per_day / 1024, 2),
            call_min_per_day=round(need.call_min_per_day, 1),
            sms_per_day=round(need.sms_per_day, 1),
        ),
    )


@router.get("", response_model=list[PlanRead])
def list_plans(db: DbSession, category: PlanCategory | None = None) -> list[PlanRead]:
    return [PlanRead.model_validate(p) for p in billing.list_plans(db, category)]


@router.get("/recommend", response_model=RecommendationRead)
def recommend_plan(
    db: DbSession,
    category: PlanCategory,
    data_gb_per_day: Annotated[float, Query(ge=0, le=100)] = 1.0,
    calls_min_per_day: Annotated[float, Query(ge=0, le=1440)] = 0,
    sms_per_day: Annotated[float, Query(ge=0, le=1000)] = 0,
) -> RecommendationRead:
    """The cheapest plan in a category that covers the given daily usage (+20% data)."""
    need = Need(data_gb_per_day * 1024, calls_min_per_day, sms_per_day)
    rec = recommend(billing.list_plans(db, category), need)
    if rec is None:
        raise ApiError(404, "No plans in this category.")
    return recommendation_read(rec, need)


@router.get("/{plan_id}", response_model=PlanRead)
def get_plan(plan_id: int, db: DbSession) -> PlanRead:
    plan = billing.get_plan(db, plan_id)
    if plan is None:
        raise ApiError(404, "Plan not found.")
    return PlanRead.model_validate(plan)
