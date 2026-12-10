from functools import lru_cache

from apps.admin.adapter.outbound.core_metrics import CoreMetrics
from apps.admin.app.admin_service import AdminService


@lru_cache(maxsize=1)
def get_admin_service() -> AdminService:
    return AdminService(CoreMetrics())
