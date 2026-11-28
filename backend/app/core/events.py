"""In-process WebSocket hub: per-course broadcast of real-time events.

Fine for the modular monolith (single backend process). Scaling out would need Postgres
LISTEN/NOTIFY or Redis pub/sub behind the same `broadcast()` interface.
"""

import asyncio
import logging
from dataclasses import dataclass, field

from fastapi import WebSocket

log = logging.getLogger(__name__)


@dataclass(eq=False)
class Client:
    ws: WebSocket
    user_id: int
    staff: bool


@dataclass
class Hub:
    courses: dict[int, set[Client]] = field(default_factory=dict)

    def add(self, course_id: int, client: Client) -> None:
        self.courses.setdefault(course_id, set()).add(client)

    def remove(self, course_id: int, client: Client) -> None:
        self.courses.get(course_id, set()).discard(client)

    def online(self, course_id: int) -> int:
        return len(self.courses.get(course_id, ()))

    async def broadcast(
        self,
        course_id: int,
        event: str,
        data: dict | None = None,
        *,
        staff_only: bool = False,
        user_id: int | None = None,
    ) -> None:
        message = {"event": event, "data": data or {}}
        targets = [
            c
            for c in self.courses.get(course_id, set())
            if (not staff_only or c.staff) and (user_id is None or c.user_id == user_id)
        ]
        results = await asyncio.gather(*(c.ws.send_json(message) for c in targets), return_exceptions=True)
        for client, result in zip(targets, results, strict=True):
            if isinstance(result, Exception):
                self.remove(course_id, client)


hub = Hub()
