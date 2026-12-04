"""Health controller: tells that the Web server is up, without asking any Gateway.

Layer 3 (controller).
"""

from fastapi import APIRouter


def health_router() -> APIRouter:
    """Build the router of ``GET /healthz``."""
    router = APIRouter()

    @router.get("/healthz")
    def healthz() -> dict[str, str]:
        """Answer that the process is alive (a check for deployments and for the demo)."""
        return {"status": "ok"}

    return router
