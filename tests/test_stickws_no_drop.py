"""ISS-153 / WS2: StickWS.req must never drop live sess.frame/sess.have frames during RPC waits."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))

from sticklink.methodc_peer import StickWS  # noqa: E402


class _FakeWS:
    def __init__(self, incoming: list[dict]):
        self._in: asyncio.Queue[str | None] = asyncio.Queue()
        for m in incoming:
            self._in.put_nowait(json.dumps(m))
        self.sent: list[dict] = []
        self.closed = False

    def push(self, m: dict) -> None:
        self._in.put_nowait(json.dumps(m))

    def finish(self) -> None:
        self._in.put_nowait(None)

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        item = await self._in.get()
        if item is None:
            self.closed = True
            raise StopAsyncIteration
        return item


def test_req_with_reader_preserves_interleaved_sess_frames():
    """Reproduces the exact rotate_resume_token_after_noise() race (ISS-153):
    phone sends r1/r2/r3 sess.frame messages while stick awaits sess.ok (id=14)."""

    async def _run():
        ws = _FakeWS([])
        sw = StickWS(ws)
        sw.reader_task = asyncio.create_task(sw.reader())

        async def _server():
            while not ws.sent:
                await asyncio.sleep(0.005)
            # Phone frames arrive BEFORE Worker replies with sess.ok.
            ws.push({"t": "sess.frame", "from": "c83", "body": "r1-chat-status"})
            ws.push({"t": "sess.frame", "from": "c83", "body": "r2-csrf"})
            ws.push({"t": "sess.have", "n": 0})
            ws.push({"t": "sess.ok", "id": 14})

        srv = asyncio.create_task(_server())
        reply = await sw.req({"t": "sess.open", "id": 14, "token": "tok"}, "sess.ok", timeout=2.0)
        await srv
        assert reply == {"t": "sess.ok", "id": 14}

        # All 3 interleaved transport messages must still be intact in order.
        got = [await sw.next(timeout=1.0) for _ in range(3)]
        assert got == [
            {"t": "sess.frame", "from": "c83", "body": "r1-chat-status"},
            {"t": "sess.frame", "from": "c83", "body": "r2-csrf"},
            {"t": "sess.have", "n": 0},
        ]
        ws.finish()
        await sw.reader_task

    asyncio.run(_run())


def test_req_without_reader_defers_interleaved_sess_frames():
    """Fallback path (no reader_task) also preserves non-matching frames and stashes joins."""

    async def _run():
        ws = _FakeWS([])
        sw = StickWS(ws)
        sw.q.put_nowait({"t": "sess.frame", "from": "c84", "body": "r1-chat-status"})
        sw.q.put_nowait({"t": "sess.peer", "state": "join", "conn": "c85"})
        sw.q.put_nowait({"t": "sess.ok", "id": 14})

        reply = await sw.req({"t": "sess.open", "id": 14}, "sess.ok", timeout=2.0)
        assert reply["t"] == "sess.ok"
        assert sw.take_join() == {"t": "sess.peer", "state": "join", "conn": "c85"}
        assert await sw.next(timeout=1.0) == {"t": "sess.frame", "from": "c84", "body": "r1-chat-status"}

    asyncio.run(_run())


def test_req_fails_fast_when_websocket_closes():
    """If the signalling socket closes mid-RPC, waiter fails immediately rather than hanging 60s."""

    async def _run():
        ws = _FakeWS([])
        sw = StickWS(ws)
        sw.reader_task = asyncio.create_task(sw.reader())

        async def _drop():
            while not ws.sent:
                await asyncio.sleep(0.005)
            ws.finish()

        dropper = asyncio.create_task(_drop())
        try:
            await sw.req({"t": "sess.open", "id": 14}, "sess.ok", timeout=5.0)
            raised = None
        except ConnectionError as e:
            raised = e
        await dropper
        await sw.reader_task
        assert isinstance(raised, ConnectionError)

    asyncio.run(_run())
