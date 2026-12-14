"""Check the Streamlit adapter with the original page and synthetic receipts only."""
import asyncio
import io
import json
import zipfile
from xml.etree import ElementTree

from starlette.requests import Request

from streamlit_desk import bridge, new_desk, release, valid
from desk.server import PRACTICE, render


async def call(key, action="", data=None, *, origin="https://taxlens-test.streamlit.app", status=200):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode() if data is not None else b""
    post = data is not None or action.startswith("photo/")
    if post:
        raw = b"TL1/" + key.encode() + b"\n" + raw
    scope = dict(type="http", method="POST" if post else "GET",
                 server=("127.0.0.1", 8501), client=("192.0.2.1", 50101),
                 path_params=dict(action=action),
                 headers=[(b"host", b"taxlens-test.streamlit.app"), (b"origin", origin.encode()),
                          (b"content-type", b"application/octet-stream"), (b"content-length", str(len(raw)).encode())])

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    reply = await bridge(Request(scope, receive))
    code = reply.status_code
    if code == 200 and reply.media_type == "application/json":
        code = json.loads(reply.body).get("_desk_status", code)
    assert code == status, (action.split("/")[0], code)
    return reply


async def check():
    key, other = new_desk(), new_desk()
    try:
        site = await call(key)
        assert site.body == render("computer")
        assert site.headers["X-Frame-Options"] == "SAMEORIGIN"
        assert "frame-ancestors 'self'" in site.headers["Content-Security-Policy"]
        await call("A"*32, "init", {}, status=410)
        await call("!"*32, "init", {}, status=403)
        await call(key, "init", {}, origin="https://example.invalid", status=403)
        info = json.loads((await call(key, "init", {})).body)
        assert info["cloud"] and not info["adapters"] and info["demo"] and info["practice"] and not info["examples"]
        await call(key, "connect", {}, status=404)
        assert info["detector"] == "yolo26n"
        assert (await call(key, "practice.mp4")).body == PRACTICE.read_bytes()
        w = info["works"][0]["id"]
        work = {"work": w}
        for i in (1, 2):
            image = (PRACTICE.parent / f"practice_{i}.jpg").read_bytes()
            await call(key, f"upload/{w}/0", image)
        rows = json.loads((await call(key, "rows", work)).body)["rows"]
        assert len(rows) == 2 and all(r["status"] == "review" for r in rows)
        row = rows[0]
        assert row["values"] == {"business":"0000011114", "supply":"10000", "vat":"1000"}
        photo = await call(key, f"photo/{w}/{row['id']}")
        assert photo.body.startswith(b"\xff\xd8") and photo.headers["X-Frame-Options"] == "DENY"
        await call(other, f"photo/{w}/{row['id']}", status=400)
        other_work = json.loads((await call(other, "init", {})).body)["works"][0]["id"]
        assert not json.loads((await call(other, "rows", {"work": other_work})).body)["rows"]
        await call(key, "edit", dict(work, id=row["id"], op="check", confirm=True,
                                     version=row["version"], values=row["values"]))
        output = await call(key, "export-checked", work)
        with zipfile.ZipFile(io.BytesIO(output.body)) as file:
            assert file.testzip() is None
            sheet = ElementTree.fromstring(file.read("xl/worksheets/sheet1.xml"))
            assert len(sheet.findall(".//{*}row")) == 2
            assert "0000011114" in "".join(sheet.itertext())
        await call(key, "edit", dict(work, id=row["id"], op="done", version=row["version"]+1))
        assert json.loads((await call(key, "rows", work)).body)["rows"][0]["status"] == "done"
        await call(key, "quit", {})
        assert not valid(key) and valid(other)
        print("OK: original HTML, isolated sessions, practice video, two OCR scans, one XLSX row, quit")
    finally:
        release(key)
        release(other)


if __name__ == "__main__":
    asyncio.run(check())
