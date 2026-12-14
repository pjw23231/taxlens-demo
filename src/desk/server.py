"""Desktop is loopback-only. The opt-in phone listener can only receive photos for one workspace."""
import base64
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io
import ipaddress
import json
import os
from . import BASE
import secrets
import socket
import ssl
import threading
import time

from .records import Invalid,OPTIONS,Store,SecretBox,packed
from .scan import MAX,decode
from .locate import build_locator,preview
from .documents import build_document_reader
from . import web_link, live
from nacl.exceptions import CryptoError
import psutil
import segno

UI=BASE/"web"
PRACTICE=BASE/"demo"/"TaxLens_practice.mp4"
PRIVATE=[ipaddress.ip_network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")]


def adapters():
    stats=psutil.net_if_stats()
    return {x.address:name for name,addresses in psutil.net_if_addrs().items()
            if name in stats and stats[name].isup for x in addresses if x.family==socket.AF_INET
            and any(ipaddress.ip_address(x.address) in net for net in PRIVATE)}


def qr(url):
    buf=io.BytesIO()
    segno.make(url,error="m",micro=False).save(buf,kind="png",scale=6,border=4)
    return "data:image/png;base64,"+base64.b64encode(buf.getvalue()).decode()


def guide_page(template):
    if "__GUIDE_PANEL__" not in template:
        return template
    def source(name):
        return (UI/name).read_text("utf8")
    js="\n".join(("<script>"+source("guide_core.js")+"</script>",
                   "<script>window.TaxLensWeights="+source("guide_weights.json")+";</script>",
                   "<script>"+source("guide_ui.js")+"</script>"))
    return (template.replace("__GUIDE_PANEL__",source("guide_panel.html"))
            .replace("__GUIDE_CSS__",source("guide.css")).replace("__GUIDE_JS__",js))


def render(page):
    template=(UI/(page+".html")).read_text("utf8")
    template=guide_page(template)
    if page=="phone":
        template=(template.replace("__PIECES_JS__",(UI/"pieces.js").read_text("utf8"))
                  .replace("__PIECES_CSS__",(UI/"pieces.css").read_text("utf8")))
    if page=="computer":
        template=(template.replace("__WEB_CORE__",(UI/"peer.js").read_text("utf8"))
                  .replace("__LIVE_PANEL__",(UI/"live_panel.html").read_text("utf8"))
                  .replace("__LIVE_CSS__",(UI/"live.css").read_text("utf8"))
                  .replace("__LIVE_JS__",(UI/"live.js").read_text("utf8"))
                  .replace("__WEB_JS__",(UI/"web_link.js").read_text("utf8")))
    for token,name in (("STYLE","style.css"),("NACL","vendor/nacl-fast.min.js"),("CODE",page+".js")):
        if "__"+token+"__" in template:template=template.replace("__"+token+"__",(UI/name).read_text("utf8"))
    return template.encode("utf8")


def phone_tls():
    # Configure only with an existing certificate trusted by the handset for this IP.
    cert=os.environ.get("TAXLENS_PHONE_CERT")
    key=os.environ.get("TAXLENS_PHONE_KEY")
    if not cert and not key:
        return None
    if not cert or not key:
        raise Invalid("휴대폰 HTTPS용 인증서와 키 경로를 모두 확인하세요.")
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert,key,password=lambda:b"")
    except (OSError,ValueError) as exc:
        raise Invalid("휴대폰 HTTPS용 인증서와 키 파일을 확인하세요.") from exc
    return context


PRESENT_PORT=17826
PRESENT_PATH="/demo/"
PRESENT_URL=f"http://127.0.0.1:{PRESENT_PORT}{PRESENT_PATH}"


class Port(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,app,host="127.0.0.1",work=None,*,presentation=False):
        # Only the explicit in-memory presentation can expose a stable entry point.
        if presentation and (host!="127.0.0.1" or work is not None or not app.db.demo):
            raise ValueError("시연 링크는 이 PC의 임시 작업대에서만 사용할 수 있습니다.")
        self.presentation=presentation
        if presentation and os.name=="nt":
            self.allow_reuse_address=False
        self.tls=phone_tls() if work and host!="127.0.0.1" else None
        super().__init__((host,PRESENT_PORT if presentation else 0),Request)
        self.app=app
        self.work=work
        self.authority=host+":"+str(self.server_port)
        self.origin=("https://" if self.tls else "http://")+self.authority
        self.prefix="/"+secrets.token_urlsafe(18)+"/"
        self.url=self.origin+self.prefix
        self.closed=False
        self.html=app.render("phone" if work else "computer")
        self.lock=threading.Lock()
        self.seen=set()
        if work:
            mode="시연용 · 종료하면 저장되지 않습니다" if app.db.demo else "연결한 PC의 선택한 작업으로 전송"
            self.html=self.html.replace(b"__MODE__",mode.encode())
            self.until=time.monotonic()+900
            self.box=SecretBox(secrets.token_bytes(32))
            self.link=self.url+"#"+base64.urlsafe_b64encode(bytes(self.box)).decode().rstrip("=")
            self.code=qr(self.link)

    def get_request(self):
        sock,peer=super().get_request()
        if self.tls:
            sock=self.tls.wrap_socket(sock,server_side=True,do_handshake_on_connect=False)
        return sock,peer

    def start(self):
        threading.Thread(target=self.serve_forever,daemon=True).start()
        if self.work:
            self.timer=threading.Timer(900,self.close)
            self.timer.daemon=True
            self.timer.start()
        return self

    def close(self):
        with self.lock:
            if self.closed:return
            self.closed=True
        if hasattr(self,"timer"):self.timer.cancel()
        self.shutdown()
        self.server_close()

    def valid(self):
        return not self.closed and (not self.work or self.until>time.monotonic())

    def receive(self,body):
        if not self.work or not self.valid():raise Invalid("연결 시간이 끝났습니다.")
        data=self.box.decrypt(body)
        # Encrypted first byte: original (0/1), preview (2), selected region (3/4).
        if not 1<len(data)<=MAX+1 or data[0] not in (0,1,2,3,4):raise Invalid("다시 촬영하세요.")
        with self.lock:
            nonce=body[:24]
            if nonce in self.seen or len(self.seen)>=180:raise Invalid("전송이 중복됐거나 한도에 도달했습니다.")
            self.seen.add(nonce)
        if data[0]==2:
            result=self.app.locate(self.work,data[1:],self)
        elif data[0] in (3,4):
            result=self.app.scan(self.work,data[1:],data[0]==4,self,region=True)
        else:
            result=self.app.scan(self.work,data[1:],data[0]==1,self)
        return bytes(self.box.encrypt(packed(result)))


class Application:
    render=staticmethod(render)

    def __init__(self,folder=None,*,cloud=False):
        if cloud and folder is not None:raise ValueError("A cloud desk is memory-only.")
        self.cloud=cloud
        self.db=Store(folder)
        self.pc=None
        self.phone=None
        self.scan_lock=threading.Lock()
        self.live_lock=threading.Lock()
        self.live_work=self.live_tracker=self.live_model=None
        self.link_lock=threading.Lock()
        self.reader=None
        self.locator=None
        self.busy=0
        self.last=time.monotonic()
        self.shutdown=threading.Event()

    def start(self,*,presentation=False):
        self.pc=Port(self,presentation=presentation).start()
        return self.pc.url

    def stop_phone(self):
        if self.phone:self.phone.close()
        self.phone=None

    def close(self):
        with self.link_lock:self.stop_phone()
        if self.pc:self.pc.close()
        with self.scan_lock:self.db.close()

    def mobile(self,w,host):
        self.db.profile(w)
        if host!="127.0.0.1" and host not in adapters():raise Invalid("이 PC의 사설 네트워크를 선택하세요.")
        with self.link_lock:
            self.stop_phone()
            try:self.phone=Port(self,host,w).start()
            except OSError:raise Invalid("연결할 수 없습니다. PC 사진 가져오기를 이용하세요.")
            return dict(code=self.phone.code,preview=self.phone.link if host=="127.0.0.1" else "",seconds=900)

    def locate(self,w,raw,listener):
        self.db.profile(w)
        if not listener.valid() or listener is not self.phone or w!=listener.work:
            raise Invalid("촬영 연결을 다시 열어 주세요.")
        if not self.scan_lock.acquire(timeout=1):raise Invalid("기존 판독이 끝나면 다시 시도하세요.")
        self.busy=1
        try:
            image=preview(raw)
            if self.locator is None:self.locator=build_locator()
            boxes=self.locator(image)
            if not listener.valid() or listener is not self.phone:
                raise Invalid("연결 시간이 끝났습니다.")
            return {"boxes":boxes}
        finally:
            self.busy=0
            self.last=time.monotonic()
            self.scan_lock.release()

    def scan(self,w,raw,approved,listener=None,*,region=False,clip=None):
        self.db.profile(w)
        if not self.scan_lock.acquire(timeout=1):raise Invalid("한 장을 처리 중입니다. 잠시 후 다시 보내세요.")
        self.busy=1
        try:
            p=decode(raw)
            if self.reader is None:self.reader=build_document_reader()
            page=self.reader(p,region=True) if region else self.reader(p)
            if clip:
                if os.getenv("TAXLENS_VIDEO_FIELDS")=="yolo26n":
                    from .movie_recovery import review
                    review(page,p,clip,self.reader.read_lines,self.reader.movie_models)
                else:
                    from .movie import compare_views
                    compare_views(page,p,*clip,self.reader.read_lines)
            if listener and not listener.valid():raise Invalid("연결 시간이 끝났습니다.")
            return self.db.ingest(w,page,approved)
        finally:
            self.busy=0
            self.last=time.monotonic()
            self.scan_lock.release()

    def command(self,op,x):
        w=x.get("work")
        if op=="init":
            return dict(works=self.db.works(),options=OPTIONS,adapters={} if self.cloud else adapters(),
                        demo=self.db.demo,cloud=self.cloud,
                        examples=False,
                        practice=self.db.demo and PRACTICE.is_file(),
                        detector=os.getenv("TAXLENS_PAPER_MODEL","yolo26n"))
        if op in ("sample","example"):
            raise Invalid("이 작업대에서는 연습용 파일을 직접 선택해 주세요.")
        if op=="add":
            return self.db.add_work(x.get("name"),x.get("period"),x.get("industry"),x.get("tax"))
        if op=="rows":
            ph=self.phone
            return dict(rows=self.db.rows(w),scanning=self.busy,
                        internet=isinstance(ph,web_link.WebLink) and ph.work==w and ph.valid(),
                        seconds=int(ph.until-time.monotonic()) if ph and ph.work==w and ph.valid() else 0)
        if op=="edit":
            self.db.edit(w,x.get("id"),x.get("version"),x.get("op"),x)
            return {}
        if op=="connect" and not self.cloud:return self.mobile(w,x.get("host"))
        if op=="internet" and type(self) is Application:
            self.db.profile(w)
            with self.link_lock:
                self.stop_phone()
                self.phone=web_link.WebLink(w)
                return dict(**self.phone.describe(qr),model=(UI/"guide_weights.json").read_text("utf8"))
        if op=="disconnect":
            with self.link_lock:self.stop_phone()
            return {}
        if op=="quit":
            self.shutdown.set()
            return {}
        raise Invalid("지원하지 않는 요청입니다.")


def dispatch(app,action,data):
    """Shared desktop and Streamlit handlers. Transport checks run before this call."""
    def send(obj,mime="application/json; charset=utf-8"):
        return obj,mime

    if action.startswith("direct/"):
        _,token,checked=action.split("/")
        link=app.phone
        if not isinstance(link,web_link.WebLink):
            raise Invalid("PC에서 새 인터넷 연결을 만들어 주세요.")
        return send(link.receive_photo(app,token,checked,data))
    if action.startswith("upload/"):
        _,w,attest=action.split("/")
        if attest in ("clip-begin","clip-watch"):
            return send(live.watch(app,w,data,recording=True,restart=attest=="clip-begin"))
        if attest=="clip":
            from .movie import unpack
            first,clip=unpack(data)
            return send(live.scan(app,w,first,clip=clip))
        if attest in ("begin","watch"):
            return send(live.watch(app,w,data,restart=attest=="begin"))
        if attest=="snap":
            return send(live.scan(app,w,data))
        return send(app.scan(w,data,attest=="1"))
    x=json.loads(data)
    if not isinstance(x,dict):raise Invalid("요청을 확인하세요.")
    if action=="export-checked":
        from .xlsx_export import build,MIME
        return send(build(app.db.rows(x.get("work"))),MIME)
    return send(app.command(action,x))


class Request(BaseHTTPRequestHandler):
    def log_message(self,*a):pass

    def setup(self):
        super().setup()
        self.connection.settimeout(25)

    def reply(self,status,obj,mime="application/json; charset=utf-8"):
        body=obj if isinstance(obj,bytes) else packed(obj)
        try:
            self.send_response(status)
            for k,v in {"Content-Type":mime,"Content-Length":str(len(body)),"Cache-Control":"no-store",
                        "Referrer-Policy":"no-referrer","X-Frame-Options":"DENY","X-Content-Type-Options":"nosniff",
                        "Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; media-src blob:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"+("" if self.server.work else "; frame-src "+web_link.ORIGIN)}.items():
                self.send_header(k,v)
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass

    def route(self,post=False):
        s=self.server
        if not s.valid() or self.headers.get("Host")!=s.authority or not self.path.startswith(s.prefix):return None
        if post and (self.headers.get("Origin")!=s.origin or self.headers.get("X-TaxLens")!="1"):return None
        if not s.work:s.app.last=time.monotonic()
        return self.path[len(s.prefix):]

    def presentation_link(self):
        s=self.server
        if (not s.presentation or not s.valid() or self.headers.get("Host")!=s.authority
                or self.path!=PRESENT_PATH):
            return False
        # Office can probe the link with HEAD before passing it to the browser.
        head=self.command=="HEAD"
        self.send_response(200 if head else 302)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length","0")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-TaxLens-Trial","1")
        if not head:
            self.send_header("Location",s.prefix+"#scan")
            s.app.last=time.monotonic()
        self.end_headers()
        return True

    def do_HEAD(self):
        if not self.presentation_link():
            self.send_error(404)

    def do_GET(self):
        if self.presentation_link():return
        path=self.route()
        if path=="":return self.reply(200,self.server.html,"text/html; charset=utf-8")
        if (path=="practice.mp4" and not self.server.work and self.server.app.db.demo
                and PRACTICE.is_file()):
            return self.reply(200,PRACTICE.read_bytes(),"video/mp4")
        if path and not self.server.work and path.startswith("photo/"):
            parts=path.split("/")
            if len(parts)==3:
                try:return self.reply(200,self.server.app.db.preview(*parts[1:]),"image/jpeg")
                except Invalid:pass
        self.reply(404,{})

    def do_POST(self):
        action=self.route(True)
        s=self.server
        if not action or (s.work and action!="receive"):return self.reply(403,{})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if self.headers.get("Transfer-Encoding") or n<1 or n>(MAX if action.startswith("direct/") else MAX+50 if action.startswith("upload/") or s.work else 4096):
                return self.reply(413,dict(error="사진 크기는 16MB 이하로 제한됩니다."))
            data=self.rfile.read(n)
            if len(data)!=n:raise Invalid("전송이 중단되었습니다.")
            if s.work:return self.reply(200,s.receive(data),"application/octet-stream")
            result,mime=dispatch(s.app,action,data)
            self.reply(200,result,mime)
        except CryptoError:self.reply(403,{})
        except Invalid as e:self.reply(400,dict(error=str(e)))
        except (TypeError,KeyError,ValueError):self.reply(400,dict(error="입력 내용을 확인하세요."))
        except Exception:
            self.reply(500,dict(error="판독 또는 저장에 실패했습니다. 원본과 저장 공간을 확인하고 다시 시도하세요."))
