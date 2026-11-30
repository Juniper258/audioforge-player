import re

from fastapi import FastAPI, Request
from fastapi.responses import Response


app = FastAPI(title="AudioForge Player", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def protect_local_requests(request: Request, call_next):
    hosts = request.headers.getlist("host")
    origins = request.headers.getlist("origin")
    if len(hosts) != 1:
        return Response(status_code=403)
    host = hosts[0].lower()
    if not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", host):
        return Response(status_code=403)
    if origins and origins != [f"http://{host}"]:
        return Response(status_code=403)
    if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
        return Response(status_code=403)
    return await call_next(request)


remote_app = FastAPI(title="AudioForge remote", docs_url=None, redoc_url=None, openapi_url=None)
