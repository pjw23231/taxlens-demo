"""Optional direct browser link. No network listener is bound by this mode."""
import secrets
import time
from .records import Invalid

ORIGIN = "https://taxlens-connect-pjw23231.streamlit.app"
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


class WebLink:
    def __init__(self, work):
        self.work = work
        self.until = time.monotonic() + 900
        self.closed = False
        self.live_work = self.live_tracker = None
        self.pin = "".join(secrets.choice(ALPHABET) for _ in range(20))
        self.token = secrets.token_urlsafe(18)
        self.url = ORIGIN + "/?embed=true#" + self.pin

    def close(self):
        self.closed = True
        self.live_tracker = None

    def valid(self):
        return not self.closed and time.monotonic() < self.until

    def describe(self, make_qr):
        return dict(code=make_qr(self.url), pin=self.pin, token=self.token,
                    origin=ORIGIN, seconds=900, preview=self.url)

    def receive_photo(self, app, token, attested, data):
        if not self.valid() or not secrets.compare_digest(token, self.token):
            raise Invalid("촬영 연결을 다시 열어 주세요.")
        if attested=="locate":
            return app.locate(self.work,data,self)
        if attested in ("begin","watch","snap"):
            from . import live
            if attested=="snap":
                return live.scan(app,self.work,data,self)
            return live.watch(app,self.work,data,self,restart=attested=="begin")
        if attested not in ("0", "1","region0","region1") or not data.startswith(b"\xff\xd8\xff"):
            raise Invalid("촬영한 JPEG 형식을 확인하세요.")
        if attested.startswith("region"):
            outcome = app.scan(self.work,data,attested=="region1",self,region=True)
        else:
            outcome = app.scan(self.work,data,attested=="1",self)
        return {"states": [row["status"] for row in outcome]}
