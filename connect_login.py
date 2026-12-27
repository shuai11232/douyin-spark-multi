"""Open one private noVNC login window through the user's OpenSSH client."""
import socket
import sys
import subprocess as sp
import re
from playwright.sync_api import sync_playwright, Error

PORT = 17564


def main():
    if len(sys.argv)>1:
        target=sys.argv[1]
    else:
        target=input("服务器 SSH 地址（用户名@主机）：").strip()
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_-]*@[A-Za-z0-9][a-zA-Z0-9.-]*',target):
        raise SystemExit("请填用户名@主机。")
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    print('交互登录，先在 password: 后输入 SSH 密码，密码不显示。',flush=True)
    print('抖音的短信验证码仅在接下来弹出的官方抖音页面填写。',flush=True)
    cmd=['ssh','-T','-o','StrictHostKeyChecking=yes','-o','ForwardAgent=no',
         '-o','UpdateHostKeys=no','-o','ExitOnForwardFailure=yes',
         '-o','NumberOfPasswordPrompts=1','-o','ServerAliveInterval=20',
         '-o','ConnectTimeout=15','-L',f'127.0.0.1:{port}:127.0.0.1:{PORT}',target,
         f'cd "$HOME/douyin-spark" && exec .venv/bin/python -u gui_login.py {PORT}']
    with sp.Popen(cmd,stdout=sp.PIPE,encoding='utf-8',errors='replace') as proc:
        try:
            line=proc.stdout.readline().strip()
            if not line.startswith('VIEW '):
                print("SSH 或远程窗口尚未就绪。",flush=True)
                return 1
            key=line.split()[1]
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='msedge',headless=False,
                     args=['--window-size=1360,930','--window-position=20,10'])
                try:
                    p=browser.new_page(no_viewport=True)
                    url=f'http://127.0.0.1:{port}/vnc.html#autoconnect=true&resize=scale&password={key}'
                    p.goto(url,wait_until='domcontentloaded',timeout=20000)
                    p.wait_for_function("() => !!document.querySelector('canvas') && document.querySelector('canvas').width >= 1000", timeout=20000)
                    p.evaluate("""() => {history.replaceState(null,'','/vnc.html');document.title='抖音登录 · SSH 私有窗口'}""")
                    print("WINDOW_READY 已显示远程浏览器。请在里面完成抖音登录。",flush=True)
                    done=False
                    for status in proc.stdout:
                        if status.strip()=='LOGIN_OK':
                            done=True
                            print('LOGIN_OK 已看到私信列表。',flush=True)
                            break
                finally:
                    browser.close()
                # OpenSSH can keep the session open while the forwarded WebSocket is active.
                try:
                    rc=proc.wait(timeout=15)
                except sp.TimeoutExpired:
                    proc.terminate()
                    rc=1
                return 0 if done and rc==0 else 1
        except Error as exc:
            print('窗口未正常连接：'+type(exc).__name__,flush=True)
            return 2
        finally:
            if proc.poll() is None:
                proc.terminate()


if __name__=='__main__':
    sys.exit(main())
