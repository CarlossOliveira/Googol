"""Pages controller: serves the static HTML pages (the views). They get their data from the JSON API.

Layer 3 (controller).
"""

from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

#: Each page's route and its file in the static folder.
PAGES = {"/": "index.html", "/search": "search.html", "/inlinks": "inlinks.html", "/stats": "stats.html"}


def serve(path: Path) -> Callable[[], FileResponse]:
    """Return the function that answers with one HTML file."""

    def page() -> FileResponse:
        """Answer with the page."""
        return FileResponse(path, media_type="text/html; charset=utf-8")

    return page


def pages_router(static: Path) -> APIRouter:
    """Build the router that serves every page of PAGES from the static folder."""
    router = APIRouter()
    for route, name in PAGES.items():
        router.add_api_route(route, serve(static / name), methods=["GET", "HEAD"], include_in_schema=False)
    return router
