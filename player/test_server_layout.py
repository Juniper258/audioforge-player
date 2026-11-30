from fastapi import APIRouter

import server


def test_entrypoint_serves_feature_routers():
    import library
    import playback
    import phone_stream

    for app, router, path in (
        (server.app, library.router, "/api/tracks"),
        (server.app, playback.router, "/api/play"),
        (server.remote_app, phone_stream.mobile_router, "/api/l/stream2"),
    ):
        assert isinstance(router, APIRouter)
        endpoint = next(route.endpoint for route in router.routes if route.path == path)
        assert any(route.path == path and route.endpoint is endpoint for route in app.routes)


def test_feature_route_uses_app_dependency_overrides(monkeypatch):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    import downloader_bridge

    def denied():
        raise HTTPException(418)

    monkeypatch.setitem(server.app.dependency_overrides, downloader_bridge._require_downloader, denied)
    client = TestClient(server.app, base_url="http://127.0.0.1:47661")
    assert client.get("/api/recs").status_code == 418
