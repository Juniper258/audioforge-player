import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

import disk_runtime
import remote_host
import remote_security
import visualizer
from applications import app, remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)
router = APIRouter(dependency_overrides_provider=app)


async def _disk_events(request: Request):
    if "text/event-stream" not in request.headers.get("accept", ""):
        return {"labels": disk_runtime._music_disks.labels}

    async def events():
        changed = asyncio.Event()
        listener = asyncio.get_running_loop(), changed
        disk_runtime._disk_listeners.add(listener)
        try:
            snapshot = None
            remote = request.app is remote_host.remote_app
            srv = remote_host._remote["srv"] if remote else None
            while not visualizer._vis["closing"] and (srv is None or not srv.should_exit):
                changed.clear()
                if snapshot != disk_runtime._music_disks.labels:
                    snapshot = disk_runtime._music_disks.labels
                    yield "data: " + json.dumps(snapshot) + "\n\n"
                try:
                    await asyncio.wait_for(changed.wait(), timeout=25)
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            disk_runtime._disk_listeners.discard(listener)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


router.get("/api/disks/events")(_disk_events)


@mobile_router.get("/api/l/disks/events")
async def l_disk_events(request: Request):
    remote_security._remote_ok(request)
    return await _disk_events(request)
