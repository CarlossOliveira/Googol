"""Stats controller: ``WS /ws/stats`` pushes the system statistics to the browser each time they change.

Layer 3 (controller).
"""

import asyncio
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket

from web.components.stats_hub import StatsHub

#: WebSocket close codes: policy violation (a foreign page opened the socket) and "try again later" (too many clients).
POLICY_VIOLATION = 1008
TRY_AGAIN_LATER = 1013


def same_origin(websocket: WebSocket) -> bool:
    """Tell whether the page that opened the socket was served by this server.

    A browser always sends ``Origin``; a different host there means another site is using the visitor's browser to
    read the statistics. A client with no ``Origin`` (not a browser) is allowed: the statistics are public.
    """
    origin = websocket.headers.get("origin")
    if origin is None:
        return True
    return urlsplit(origin).netloc == websocket.headers.get("host")


def stats_router(hub: StatsHub) -> APIRouter:
    """Build the router of the statistics WebSocket.

    Args:
        hub (StatsHub): Where the messages come from.
    """
    router = APIRouter()

    @router.websocket("/ws/stats")
    async def stats(websocket: WebSocket) -> None:
        """Send the current statistics, then one message per change, until the browser leaves."""
        if not same_origin(websocket):
            await websocket.close(code=POLICY_VIOLATION)
            return
        subscriber = hub.subscribe(asyncio.get_running_loop())
        if subscriber is None:
            await websocket.close(code=TRY_AGAIN_LATER)
            return
        await websocket.accept()
        message = asyncio.ensure_future(subscriber.queue.get())
        leaving = asyncio.ensure_future(websocket.receive())
        try:
            while True:
                done, _ = await asyncio.wait({message, leaving}, return_when=asyncio.FIRST_COMPLETED)
                if leaving in done:
                    if leaving.result()["type"] == "websocket.disconnect":
                        break
                    leaving = asyncio.ensure_future(websocket.receive())  # the browser sent something: ignore it
                if message in done:
                    await websocket.send_json(message.result())
                    message = asyncio.ensure_future(subscriber.queue.get())
        finally:
            message.cancel()
            leaving.cancel()
            hub.unsubscribe(subscriber)

    return router
