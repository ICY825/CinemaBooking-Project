"""Phát trạng thái ghế theo suất qua WebSocket (PRD F5.1, task 4.1).

Hub chạy trong tiến trình: service (chạy trong threadpool) gọi `publish` sau khi commit, hub
đẩy sự kiện sang event loop bằng `call_soon_threadsafe` rồi chia cho các kết nối đang theo
dõi suất đó. Chạy nhiều tiến trình API thì cần thay bằng Redis pub/sub (SPEC mục 6); DB vẫn là
nơi quyết định nên mất sự kiện chỉ làm sơ đồ chậm cập nhật, không gây bán trùng ghế.

Sự kiện: `{"type": "seats", "showtime_id", "status": "held|available|sold", "seat_ids": [...]}`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import defaultdict
from typing import Any


logger = logging.getLogger(__name__)

_QUEUE_SIZE = 100


class SeatEventHub:
    def __init__(self) -> None:
        self._subscribers: dict[int, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop | None) -> None:
        self._loop = loop

    def subscribe(self, showtime_id: int) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=_QUEUE_SIZE)
        self._subscribers[showtime_id].add(queue)
        return queue

    def unsubscribe(self, showtime_id: int, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subscribers = self._subscribers.get(showtime_id)
        if subscribers is not None:
            subscribers.discard(queue)
            if not subscribers:
                del self._subscribers[showtime_id]

    def publish(self, showtime_id: int, status: str, seat_ids: list[int]) -> None:
        """An toàn khi gọi từ thread khác; không làm gì khi chưa có event loop (script, seed)."""
        loop = self._loop
        if not seat_ids or loop is None or loop.is_closed():
            return
        event = {
            "type": "seats",
            "showtime_id": showtime_id,
            "status": status,
            "seat_ids": seat_ids,
        }
        with contextlib.suppress(RuntimeError):  # loop vừa đóng
            loop.call_soon_threadsafe(self._fan_out, showtime_id, event)

    def _fan_out(self, showtime_id: int, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(showtime_id, ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning(
                    "Bỏ sự kiện ghế cho một kết nối chậm", extra={"showtime": showtime_id}
                )


hub = SeatEventHub()
