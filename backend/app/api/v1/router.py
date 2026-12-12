"""Register the module routers for API v1."""

from fastapi import APIRouter

from app.module_Approval.router import router as approval_router
from app.module_Gap_Check.router import router as gap_check_router
from app.module_Reading.router import router as reading_router
from app.module_planning.router import router as planning_router
from app.module_report.router import router as report_router
from app.module_runs.router import router as runs_router
from app.module_screening.router import router as screening_router
from app.module_search.router import router as search_router
from app.module_synthesis.router import router as synthesis_router

router = APIRouter(prefix="/api/v1", tags=["v1"])
router.include_router(runs_router)
router.include_router(planning_router)
router.include_router(approval_router)
router.include_router(search_router)
router.include_router(screening_router)
router.include_router(reading_router)
router.include_router(gap_check_router)
router.include_router(synthesis_router)
router.include_router(report_router)
