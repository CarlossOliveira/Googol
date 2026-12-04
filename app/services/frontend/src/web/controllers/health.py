"""Health controller: tells that the Web server is up, without asking any Gateway.

Layer 3 (controller).
"""

from fastapi import APIRouter


def health_router() -> APIRouter:
    """Build the router of ``GET /healthz``."""
    router = APIRouter()

    @router.api_route("/healthz", methods=["GET", "HEAD"])
    def healthz() -> dict[str, str]:
        """Answer that the process is alive (a check for deployments and for the demo; HEAD works too)."""
        return {"status": "ok"}

    return router
