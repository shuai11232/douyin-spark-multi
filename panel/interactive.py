"""Temporary, private, single-site Chromium login. No public VNC listener."""
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit
import os
import secrets
import signal
import subprocess as sp
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import spark as s


ALLOWED = {"www.douyin.com", "login.douyin.com", "douyin.com", "passport.douyin.com"}
ASSET_DOMAINS = (
    "douyin.com", "douyinpic.com", "douyinvod.com", "douyincdn.com",
    "douyinstatic.com", "douyinliving.com", "byteimg.com", "bytedance.com",
    "bytescm.com", "bytegoofy.com", "bytedstatic.com", "byteacctimg.com",
    "bytetos.com", "snssdk.com", "zijieapi.com", "toutiao.com", "bytednsdoc.com",
    "douyinmcn.com", "byteeffecttos.com", "douyinstatic.cn", "bytecdn.cn",
    "yhgfb-cn-static.com", "applogcdn.com", "ibytedapm.com",
    "iesdouyin.com", "bytecdntp.com", "bytegecko.com", "pstatp.com", "zjcdn.com",
    "bytedanceapi.com", "amemv.com",
)


def trusted(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc in ALLOWED


def shutdown(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(4)
        except sp.TimeoutExpired:
            child.kill()
            child.wait()


def interrupt(*unused):
    raise SystemExit(1)


def start_display(stack, temp, backend):
    # PrivateTmp hides the other X servers' lock files; vary the abstract socket name too.
    base = 1000 + secrets.randbelow(50000) if os.getenv("SPARK_MEMBER") == "1" else 115
    number = next(i for i in range(base, base + 90)
                  if not Path(f"/tmp/.X{i}-lock").exists()
                  and not Path(f"/tmp/.X11-unix/X{i}").exists())
    auth = temp / "Xauthority"
    auth.touch(mode=0o600)
    os.environ.update(DISPLAY=f":{number}", XAUTHORITY=str(auth))
    sp.run(["xauth", "add", f":{number}", ".", secrets.token_hex(16)],
           check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    key = secrets.token_urlsafe(6)
    password_file = temp / "display.auth"
    with password_file.open("wb") as stream:
        sp.run(["tigervncpasswd", "-f"], input=(key + "\n").encode(),
               stdout=stream, check=True, stderr=sp.DEVNULL)
    if backend.is_socket():
        backend.unlink()
    stack.callback(backend.unlink, missing_ok=True)
    x = sp.Popen([
        "Xtigervnc", f":{number}", "-geometry", "1200x800", "-depth", "24",
        "-localhost", "yes", "-nolisten", "tcp", "-rfbport", "-1",
        "-rfbunixpath", str(backend), "-rfbunixmode", "384",
        "-SecurityTypes", "VncAuth", "-PasswordFile", str(password_file),
        "-auth", str(auth), "-AcceptCutText=0", "-SendCutText=0",
    ], stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    stack.callback(shutdown, x)
    for _ in range(100):
        if x.poll() is not None:
            raise s.Stop("临时显示服务无法启动。")
        if backend.is_socket():
            backend.chmod(0o600)
            return x, key
        time.sleep(.1)
    raise s.Stop("临时显示服务启动超时。")


def allowed_resource(url, scheme="https"):
    try:
        u = urlsplit(url)
        return (u.scheme == scheme and u.port in (None, 443)
                and not u.username and not u.password and bool(u.hostname)
                and any(u.hostname == d or u.hostname.endswith("." + d)
                        for d in ASSET_DOMAINS))
    except ValueError:
        return False


def restrict(context, current, demo, member):
    def allow_request(route):
        request = route.request
        if demo or urlsplit(request.url).scheme != "https":
            return route.abort()
        if member and not allowed_resource(request.url):
            return route.abort()
        if request.is_navigation_request():
            try:
                if request.frame.parent_frame is None and not trusted(request.url):
                    return route.abort()
            except s.BrowserError:
                return route.abort()
        return route.continue_()

    context.route("**/*", allow_request)
    if member:
        def socket_route(ws):
            if not demo and allowed_resource(ws.url, "wss"):
                ws.connect_to_server()
            else:
                ws.close()

        context.route_web_socket("**/*", socket_route)
        context.add_init_script("""{
            window.open = () => null;
            document.addEventListener('contextmenu', e => e.preventDefault(), true);
            document.addEventListener('dragstart', e => e.preventDefault(), true);
            document.addEventListener('drop', e => e.preventDefault(), true);
            document.addEventListener('click', e => {
              if (e.target.closest?.('a[href],input[type=file]')) e.preventDefault();
            },true);
        }""")
    context.on("page", lambda extra: extra.close() if extra != current else None)
    current.on("filechooser", lambda chooser: chooser.set_files([]))
    current.on("download", lambda download: download.cancel())
    current.on("dialog", lambda dialog: dialog.dismiss())


def login(demo):
    os.umask(0o077)
    member = os.environ.get("SPARK_MEMBER") == "1"
    display_socket = Path(os.environ.get("SPARK_DISPLAY_SOCKET", "/run/spark-panel/display.sock"))
    if member and ("SPARK_DISPLAY_SOCKET" not in os.environ or not display_socket.is_absolute()):
        raise s.Stop("缺少个人窗口路径。")
    with ExitStack() as stack:
        lock = stack.enter_context((s.DATA / "lock").open("a+b"))
        s.lock_task(lock)
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="spark-view-")))
        internal = temp / "private.sock" if member else display_socket
        display, key = start_display(stack, temp, internal)
        pw = stack.enter_context(s.sync_playwright())
        profile = temp / "demo" if demo else s.DATA / "profile"
        context = pw.chromium.launch_persistent_context(
            str(profile), headless=False, no_viewport=True, locale="zh-CN",
            timezone_id="Asia/Shanghai", accept_downloads=False, offline=demo,
            service_workers="block",
            args=["--window-position=0,0", "--window-size=1200,800", "--kiosk",
                  "--mute-audio", "--disable-extensions", "--no-first-run"] +
                 (["--app=about:blank", "--disable-print-preview", "--disable-sync",
                   "--disable-notifications", "--disable-background-networking",
                   "--disable-session-crashed-bubble", "--disable-file-system",
                   "--disable-pinch"] if member else []),
        )
        stack.callback(context.close)
        page = context.pages[0] if context.pages else context.new_page()
        for extra in context.pages[1:]:
            extra.close()
        restrict(context, page, demo, member)
        if demo:
            page.set_content("""<!doctype html><meta charset="utf-8">
                <style>body{background:#fff8f5;font:24px sans-serif;text-align:center;
                padding:130px}button{font:inherit;padding:15px}</style>
                <h1>交互窗口自检</h1><p>当前为离线演示。请勿输入账号或验证码。</p>
                <button onclick="this.textContent='连接正常'">测试点击</button>""")
        else:
            page.goto(s.CHAT, wait_until="domcontentloaded", timeout=45000)
        if member:
            import rfb_filter
            # Do not relay pointer events outside the document viewport.
            x, y, w, h = page.evaluate("""() => {
                const border = Math.max(0,Math.floor((outerWidth-innerWidth)/2));
                return [screenX+border,screenY+outerHeight-innerHeight-border,innerWidth,innerHeight]
            }""")
            bounds = (max(0, x), max(0, y), min(1200, x+w), min(800, y+h))
            if bounds[2]-bounds[0] < 300 or bounds[3]-bounds[1] < 240:
                raise s.Stop("登录页显示区域异常。")
            rfb_filter.serve(stack, display_socket, internal, bounds)
        print("READY " + key, flush=True)
        deadline = time.monotonic() + (180 if demo else 600)
        while time.monotonic() < deadline:
            if page.is_closed() or display.poll() is not None:
                raise s.Stop("交互窗口已关闭。")
            if not demo:
                if not trusted(page.url):
                    raise s.Stop("页面已离开抖音，登录窗口已关闭。")
                if s.has_list(page):
                    page.wait_for_timeout(1800)
                    if s.has_list(page):
                        try:
                            s.guarded(page)
                        except s.Stop:
                            continue
                        return
            page.wait_for_timeout(600)
        raise s.Stop("登录已超时，请重新打开窗口。")


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, interrupt)
    try:
        login("--demo" in sys.argv[1:])
        print("LOGIN_OK", flush=True)
    except s.Stop as exc:
        print("ERROR " + str(exc), flush=True)
        sys.exit(1)
    except Exception:
        print("ERROR 交互窗口启动失败或页面连接中断，请重试。", flush=True)
        sys.exit(1)
