"""Temporary Linux display for interactive Douyin login over a local SSH forward."""
from contextlib import ExitStack
from pathlib import Path
import os
import secrets
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time
import urllib.request
import spark as s


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(4)
        except sp.TimeoutExpired:
            p.kill()
            p.wait()


def wait_for(p, ready):
    for _ in range(100):
        if p.poll() is not None:
            raise s.Stop("临时显示服务启动失败")
        try:
            if ready():
                return
        except OSError:
            pass
        time.sleep(.1)
    raise s.Stop("临时显示服务启动超时")


def login(port, test):
    os.umask(0o077)
    s.DATA.mkdir(mode=0o700, exist_ok=True)
    with ExitStack() as stack:
        lock=stack.enter_context((s.DATA/'lock').open('a+b'))
        s.lock_task(lock)
        if not test and (s.DATA/'enabled.json').exists():
            raise s.Stop("请先用 spark.py disable 关闭发送，再更新登录。")
        temp=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="spark-view-")))
        number=next(i for i in range(115,205) if not Path(f"/tmp/.X{i}-lock").exists() and
                    not Path(f"/tmp/.X11-unix/X{i}").exists())
        os.environ.update(DISPLAY=f":{number}",XAUTHORITY=str(temp/'Xauthority'))
        (temp/'Xauthority').touch(mode=0o600)
        sp.run(['xauth','add',f':{number}','.',secrets.token_hex(16)],check=True)
        key=secrets.token_urlsafe(6)
        with (temp/'vnc').open('wb') as pwd:
            sp.run(['tigervncpasswd','-f'],input=(key+'\n').encode(),stdout=pwd,check=True)
        sock=str(temp/'display.sock')
        def start(cmd):
            p=sp.Popen(cmd,stdout=sp.DEVNULL,stderr=sp.DEVNULL,stdin=sp.DEVNULL)
            stack.callback(stop,p)
            return p
        x=start(['Xtigervnc',f':{number}','-geometry','1280x820','-depth','24',
                 '-localhost','yes','-nolisten','tcp','-rfbport','-1','-rfbunixpath',sock,
                 '-SecurityTypes','VncAuth','-PasswordFile',str(temp/'vnc'),
                 '-auth',str(temp/'Xauthority'),'-AcceptCutText=0','-SendCutText=0'])
        wait_for(x,lambda: Path(sock).is_socket())
        proxy=start(['websockify','--web=/usr/share/novnc','--unix-target='+sock,
                     '127.0.0.1:'+str(port)])
        def ready():
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/vnc.html',timeout=2) as r:
                return r.status==200
        wait_for(proxy,ready)
        pw=stack.enter_context(s.sync_playwright())
        profile=temp/'test' if test else s.DATA/'profile'
        ctx=pw.chromium.launch_persistent_context(str(profile),headless=False,
            locale='zh-CN',timezone_id='Asia/Shanghai',no_viewport=True,
            args=['--window-position=0,0','--window-size=1280,820','--mute-audio'])
        stack.callback(ctx.close)
        p=ctx.pages[0] if ctx.pages else ctx.new_page()
        if test:
            p.set_content('<h1>Test</h1>')
            assert p.locator('h1').inner_text()=='Test'
            with socket.socket(socket.AF_UNIX) as u:
                u.settimeout(3)
                u.connect(sock)
                assert u.recv(12).startswith(b'RFB ')
            print('GUI_TEST_OK',flush=True)
            return
        s.disarm()
        print('VIEW '+key,flush=True)
        p.goto(s.CHAT,wait_until='domcontentloaded',timeout=45000)
        end=time.monotonic()+600
        while time.monotonic()<end:
            if x.poll() is not None or proxy.poll() is not None:
                raise s.Stop('临时显示服务已停止')
            p.wait_for_timeout(1500)
            if s.has_list(p):
                p.wait_for_timeout(2500)
                if s.has_list(p):
                    s.guarded(p)
                    return
        raise s.Stop('十分钟内没有确认私信列表，会话已结束。')


def end_session(*args):
    raise SystemExit(1)


if __name__ == '__main__':
    for sig in (signal.SIGHUP,signal.SIGTERM):
        signal.signal(sig,end_session)
    try:
        port=int(sys.argv[1])
        if not 1024 <= port <= 65535:
            raise s.Stop("无效端口")
        test='--test' in sys.argv[2:]
        login(port,test)
        if not test:
            print("LOGIN_OK",flush=True)
    except s.Stop as e:
        sys.exit(str(e))
    except s.BrowserError as e:
        sys.exit("浏览器错误 "+type(e).__name__+" "+str(e).splitlines()[0][:100])
