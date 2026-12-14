"""Serve the original TaxLens workspace in-process, without opening a PC port."""
from __future__ import annotations

import os
import re
import secrets
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
os.environ.setdefault("TAXLENS_OCR_CACHE", str(Path.home() / ".cache" / "taxlens" / "ocr"))
os.environ.update(TAXLENS_PAPER_MODEL="yolo26n", TAXLENS_VIDEO_FIELDS="yolo26n",
                  TAXLENS_OCR_THREADS="2", YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false",
                  OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")

from desk.server import (Application, Invalid, MAX, PRACTICE, dispatch, packed,
                         render, web_link)

_LOCK = threading.RLock()
_ACTIVE: dict[str, Application] = {}
# The fragment is sent over the Streamlit session and never included in an HTTP URL.
_KEY = re.compile(r"[a-zA-Z0-9_-]{32}")
_PHOTO = re.compile(r"photo/([0-9a-f]{24})/([0-9a-f]{24})")
_UPLOAD = re.compile(r"upload/[0-9a-f]{24}/(?:[01]|begin|watch|snap|clip|clip-begin|clip-watch)")
_DIRECT = re.compile(r"direct/[\w-]{24}/(?:[01]|region[01]|begin|watch|snap|locate)", re.ASCII)
_COMMANDS = {"init", "add", "rows", "edit", "internet", "disconnect", "export-checked", "quit"}
_COMMON = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
           "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"}
_PAGE = {**_COMMON, "X-Frame-Options": "SAMEORIGIN",
         "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; "
         "style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; "
         "media-src blob:; base-uri 'none'; frame-ancestors 'self'; form-action 'none'; "
         "frame-src " + web_link.ORIGIN}


def new_desk():
    desk = Application(cloud=True)
    key = secrets.token_urlsafe(24)
    with _LOCK:
        _ACTIVE[key] = desk
    return key


def valid(key):
    with _LOCK:
        return key in _ACTIVE and not _ACTIVE[key].shutdown.is_set()


def release(key):
    with _LOCK:
        desk = _ACTIVE.pop(key, None)
    if desk:
        desk.shutdown.set()
        desk.close()
        desk.reader = desk.locator = desk.live_model = desk.live_tracker = None


def error(status, message="요청을 확인하세요."):
    return Response(packed({"error": message}), status_code=status,
                    media_type="application/json", headers=_COMMON)


def _serve(key, action, data):
    with _LOCK:
        desk = _ACTIVE.get(key)
    if not desk or desk.shutdown.is_set():
        return error(410, "작업이 종료됐어요. 페이지를 새로고침해 주세요.")
    try:
        if data is None:
            match = _PHOTO.fullmatch(action)
            if not match:
                return error(404)
            return Response(desk.db.preview(*match.groups()), media_type="image/jpeg", headers=_COMMON)
        value, mime = dispatch(desk, action, data)
        body = value if isinstance(value, bytes) else packed(value)
        return Response(body, media_type=mime, headers=_COMMON)
    except Invalid as exc:
        return error(400, str(exc))
    except (TypeError, KeyError, ValueError):
        return error(400)
    except Exception as exc:
        # Avoid logging inputs, database contents, session keys and OCR output.
        print("TaxLens request failed:", action.partition("/")[0], type(exc).__name__, flush=True)
        return error(500, "처리하지 못했어요. 잠시 후 다시 시도하세요.")
    finally:
        if desk.shutdown.is_set():
            release(key)


async def ready(request):
    return Response(b"TaxLens Desk", media_type="text/plain", headers=_COMMON)


async def bridge(request):
    action = request.path_params["action"]
    if request.method == "GET":
        if not action:
            return Response(render("computer"), media_type="text/html", headers=_PAGE)
        if action == "practice.mp4" and PRACTICE.is_file():
            return Response(PRACTICE.read_bytes(), media_type="video/mp4", headers=_COMMON)

    # Community Cloud filters custom headers, and replaces 4xx responses.
    # Put the per-tab capability in a fixed-size body prefix and keep application
    # errors in JSON. GET can only serve the empty shell and synthetic sample.
    if request.method != "POST":
        return error(404)
    h = request.headers
    if h.get("sec-fetch-site", "same-origin") != "same-origin":
        return error(403)
    if h.get("origin"):
        try:
            origin = urlsplit(h["origin"])
        except ValueError:
            return error(403)
        if origin.scheme not in ("http", "https") or not origin.netloc or (
                origin.netloc != h.get("host") and not (
                    origin.scheme == "https" and origin.netloc.endswith(".streamlit.app"))):
            return error(403)
    photo = _PHOTO.fullmatch(action)
    if _UPLOAD.fullmatch(action):
        limit = MAX + 50
    elif _DIRECT.fullmatch(action):
        limit = MAX
    elif photo or action in _COMMANDS:
        limit = 4096
    else:
        return error(404)
    overhead = 4 + 32 + 1  # TL1/ + key + newline
    limit += overhead
    size = h.get("content-length", "")
    if size and (not size.isdecimal() or len(size) > 9 or not 1 <= int(size) <= limit):
        return error(413, "파일 크기를 확인하세요. 사진은 한 장에 16MB까지 보낼 수 있어요.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            return error(413)
        data.extend(chunk)
    if len(data) < overhead or (size and len(data) != int(size)):
        return error(400)
    if not data.startswith(b"TL1/") or data[overhead - 1] != 10:
        return error(403)
    key = data[4:overhead-1].decode("ascii", "replace")
    if not _KEY.fullmatch(key):
        return error(403)
    if photo and len(data) != overhead:
        return error(400)
    payload = None if photo else bytes(data[overhead:])
    reply = await run_in_threadpool(_serve, key, action, payload)
    if reply.status_code >= 400:
        import json
        info = json.loads(reply.body)
        info["_desk_status"] = reply.status_code
        return Response(packed(info), media_type="application/json", headers=_COMMON)
    return reply


@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        with _LOCK:
            keys = list(_ACTIVE)
        for key in keys:
            release(key)
