from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.accounts.adapter.inbound.api import router as accounts_router
from apps.admin.adapter.inbound.api import router as admin_router
from apps.analysis.adapter.inbound.api import router as analysis_router
from apps.interview.adapter.inbound.api import router as interview_router
from apps.projects.adapter.inbound.api import router as projects_router
from apps.rag.adapter.inbound.api import router as rag_router
from core.config import get_settings

settings = get_settings()
app = FastAPI(title=settings.app_name)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_base_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for router in (projects_router, accounts_router, analysis_router, interview_router, rag_router, admin_router):
    app.include_router(router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
