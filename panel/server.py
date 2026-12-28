"""Multi-user administration panel, served only on a Unix socket behind TLS."""
import asyncio
from collections import defaultdict, deque
from contextlib import contextmanager, suppress
from datetime import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import time
from aiohttp import web, WSMsgType

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0,str(ROOT))
import spark as s
import members, schedule

PUBLIC = os.environ.get("PANEL_ORIGIN","https://localhost")
RUNTIME = Path("/run/spark-panel")
COOKIE = "__Host-spark"
SECRET = json.loads((s.DATA/"panel-secret.json").read_text())
TIMERS = Path.home()/".config/systemd/user/douyin-spark.timer"
AUTH = {}
PANELS = {}
AUTH_MUTEX=asyncio.Lock()
MAX_BROWSERS=max(1,int(os.environ.get("PANEL_CONCURRENCY","3")))
BROWSER=asyncio.Semaphore(MAX_BROWSERS)
SIGNUPS=defaultdict(deque)
TEST_MEMBER=os.environ.get("SPARK_TEMP_TEST","")
ATTEMPTS = defaultdict(deque)
DEMO = os.environ.get("PANEL_OFFLINE_TEST") == "1"
now = time.monotonic
stamp = lambda: datetime.now(s.CST).strftime("%Y-%m-%d %H:%M:%S")
reply = web.json_response


class Failure(Exception):
    def __init__(self,message,code=400):
        self.message=message
        self.code=code


def state_error(condition,msg,code=400):
    if not condition:
        raise Failure(msg,code)


def valid_session(token):
    return token in AUTH and AUTH[token][0] > now()


def digest(password,salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),
                          n=2**15,r=8,p=1,maxmem=72*1024*1024).hex()


def valid_password(password):
    return type(password) is str and 6<=len(password)<=128


def attempt(table,ip,maximum,seconds):
    events=table[ip]
    while events and events[0]<now()-seconds: events.popleft()
    state_error(len(events)<maximum,"请求次数过多，请稍后再试。",429)
    if len(table)>5000:table.pop(next(iter(table)),None)
    events.append(now())


def expire_sessions():
    for key in list(AUTH):
        if not valid_session(key):AUTH.pop(key,None)


def invalidate(token):
    old=AUTH.pop(token,None)
    if not old:return
    panel=PANELS.get(old[1])
    if not panel:return
    if panel.pending and panel.pending["owner"]==token:panel.reset_pending()
    if panel.owner==token and panel.busy() and panel.task["kind"]=="login":
        panel.runner.cancel()


async def authenticate(req,body,register=False):
    ip=req.headers.get("X-Real-IP","local")
    name=body.get("username")
    password=body.get("password")
    state_error(type(name) is str and re.fullmatch(r"[a-zA-Z0-9_\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002fa1f]{3,24}",name),
                "用户名应为 3–24 位中文、英文字母、数字或下划线。")
    state_error(type(password) is str and 0<len(password)<=256,"请输入密码。")
    async with AUTH_MUTEX:
        attempt(ATTEMPTS,ip,8,300)
        record=members.lookup(name.lower())
        if register:
            state_error(valid_password(password),"密码最少需要 6 个字符。")
            state_error(record is None,"这个用户名已被使用，请换一个。",409)
            attempt(SIGNUPS,ip,6,3600)
            salt=secrets.token_hex(16)
            value=await asyncio.to_thread(digest,password,salt)
            uid=members.register(name,dict(salt=salt,digest=value))
        else:
            secret=record[2] if record else SECRET
            value=await asyncio.to_thread(digest,password,secret["salt"])
            state_error(hmac.compare_digest(value,secret["digest"]) and record,"用户名或密码不正确。",401)
            name,uid=record[:2]
        ATTEMPTS[ip].clear()
        expire_sessions()
        invalidate(req.cookies.get(COOKIE,""))
        token=secrets.token_urlsafe(36)
        AUTH[token]=(now()+43200,uid,secrets.token_hex(16))
        if uid not in PANELS:PANELS[uid]=Panel(uid,name)
        resp=reply({"ok":True})
        resp.set_cookie(COOKIE,token,secure=True,httponly=True,samesite="Strict",max_age=43200,path="/")
        return resp


async def password_update(req,body,token,panel):
    old,new=body.get("oldPassword"),body.get("newPassword")
    state_error(type(old) is str and 1<=len(old)<=256 and valid_password(new) and new!=old,"新密码最少需要 6 个字符，且不能与原密码相同。")
    async with AUTH_MUTEX:
        ip=req.headers.get("X-Real-IP","local")
        attempt(ATTEMPTS,ip,7,300)
        secret=members.lookup(panel.username.lower())[2]
        value=await asyncio.to_thread(digest,old,secret["salt"])
        state_error(hmac.compare_digest(value,secret["digest"]),"原密码不正确。",403)
        salt=secrets.token_hex(16)
        new_value=await asyncio.to_thread(digest,new,salt)
        state_error(valid_session(token),"会话已过期。",401)
        members.update(panel.uid,dict(salt=salt,digest=new_value))
        ATTEMPTS[ip].clear()
        for other in list(AUTH):
            if AUTH[other][1]==panel.uid and other!=token:invalidate(other)
        return reply({"ok":True})

async def command(*args):
    proc=await asyncio.create_subprocess_exec(*args,cwd=ROOT,stdout=asyncio.subprocess.PIPE,
                                             stderr=asyncio.subprocess.DEVNULL,env=dict(os.environ,LC_ALL="C",TZ="Asia/Shanghai"))
    try:
        output,_=await asyncio.wait_for(proc.communicate(),12)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise Failure("系统服务响应超时。",503)
    if proc.returncode:
        raise Failure("系统服务操作失败，请检查定时器。",503)
    return output.decode()


def clock_text(text):
    if not text or text in ("n/a","0"): return ""
    found=re.search(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d",text)
    return found.group() if found else ""


def hhmm(text):
    state_error(isinstance(text,str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",text),"请输入 24 小时制时间。")
    return int(text[:2])*60+int(text[-2:])


def clean_friends(raw):
    if not isinstance(raw, list):
        return []
    out = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not s.clean(name, 60) or name in seen:
            continue
        seen.add(name)
        streak = str(item.get("streak") or "").strip()[:40]
        time_text = str(item.get("time") or "").strip()[:30]
        out.append({"name": name, "streak": streak, "time": time_text,
                    "duplicate": bool(item.get("duplicate")), "group": bool(item.get("group"))})
        if len(out) >= 200:
            break
    return out


class Panel:
    def __init__(self,uid,username):
        self.uid=uid
        self.username=username
        self.admin=uid=="admin"
        self.data=s.DATA if self.admin else members.HOME/uid
        self.config=s.CONFIG if self.admin else self.data/"config.json"
        self.status=self.data/"panel-douyin.json"
        self.friends_path=self.data/"friends.json"
        self.socket=RUNTIME/"display.sock" if self.admin else members.RUNTIME/uid/"display.sock"
        self.task={"kind":"","status":"idle","message":"","view":""}
        self.runner=None
        self.owner=None
        self.key=None
        self.ws=None
        self.pending=None
        self.timer_cache=None
        self.mutex=asyncio.Lock()

    def items(self):
        return members.validate(s.read(self.config,[]))

    def approval(self,current):
        approved=s.read(self.data/"enabled.json",{})
        state_error(current and approved.get("config")==s.fingerprint(current),"请先检查并确认好友名单。",409)

    def account(self,status):
        s.write(self.status,{"status":status,"checked":stamp()})

    @contextmanager
    def exclusive(self):
        with (self.data/"lock").open("a+b") as file:
            s.lock_task(file)
            yield

    def busy(self):
        return self.runner is not None and not self.runner.done()

    def message(self,status,msg,view=""):
        self.task.update(status=status,message=msg,view=view)

    def reset_pending(self):
        if self.pending:
            self.pending["folder"].cleanup()
            self.pending=None

    def expire(self):
        if self.pending and self.pending["expires"]<now():
            self.reset_pending()
        expire_sessions()

    def owns(self,token):
        return valid_session(token) and token==self.owner and self.task["status"]=="ready" and self.key

    async def timer(self):
        if not self.admin:return schedule.get(self.data)
        if self.timer_cache and self.timer_cache[0]>now():
            return self.timer_cache[1]
        text=TIMERS.read_text() if TIMERS.exists() else ""
        start=re.search(r"^OnCalendar=\*-\*-\* (\d\d:\d\d)",text,re.M)
        start=start.group(1) if start else "20:00"
        delay=re.search(r"^RandomizedDelaySec=(\d+)s",text,re.M)
        minutes=hhmm(start)+(int(delay[1])//60 if delay else 0)
        end=f"{minutes//60:02}:{minutes%60:02}" if minutes>hhmm(start) else ""
        out=await command("systemctl","--user","show","douyin-spark.timer","-p","NextElapseUSecRealtime","-p","LastTriggerUSec","-p","ActiveState")
        info=dict(line.split("=",1) for line in out.splitlines() if "=" in line)
        result=(await command("systemctl","--user","show","douyin-spark.service","-p","Result","--value")).strip()
        data=dict(active=info.get("ActiveState")=="active",start=start,end=end,
                  next=clock_text(info.get("NextElapseUSecRealtime")),last=clock_text(info.get("LastTriggerUSec")),result=result)
        self.timer_cache=(now()+5,data)
        return data

    async def state(self,token):
        self.expire()
        current=self.items()
        rev=s.fingerprint(current)
        approved=s.read(self.data/"enabled.json",{}).get("config")==rev
        history=s.read(self.data/"history.json",{})
        contacts=[dict(**entry,day=history.get(entry["name"],{}).get("day",""),
                       state=s.normalize_state(history.get(entry["name"],{}).get("state",""))) for entry in current]
        pending=None
        if self.pending and self.pending["owner"]==token:
            tag=self.pending["token"]
            pending={"token":tag,"contacts":[dict(**v,preview=f"/api/preview/{tag}/{i}") for i,v in enumerate(self.pending["contacts"])]}
        task=dict(self.task)
        if task["kind"]=="login" and self.owner!=token and self.busy():
            task.update(view="",message="另一会话正在处理登录。",status="running")
        return reply(dict(username=self.username,admin=self.admin,workspace=AUTH[token][2],contacts=contacts,today=s.today(),revision=rev,approved=approved,
                          douyin=s.read(self.status,{"status":"unknown","checked":""}),
                          friends=s.read(self.friends_path,{"updated":"","items":[]}),
                          schedule=await self.timer(),
                          task=task,pending=pending))



    async def operate(self,kind,body,token):
        async with self.mutex:
            self.expire()
            state_error(valid_session(token),"请登录。",401)
            if kind=="logout":
                AUTH.pop(token,None)
                if self.owner==token and self.task["kind"]=="login" and self.busy():
                    self.runner.cancel()
                if self.pending and self.pending["owner"]==token: self.reset_pending()
                res=reply({"ok":True})
                res.del_cookie(COOKIE,path="/",secure=True,httponly=True,samesite="Strict")
                return res
            if kind=="cancel":
                state_error(self.busy() and self.task["kind"]=="login" and self.owner==token,"登录窗口已关闭。",409)
                self.runner.cancel()
                return reply({"ok":True})
            state_error(not self.busy(),"正在执行其他操作，请稍候。",409)
            current=self.items()
            rev=s.fingerprint(current)
            if kind in ("check","send"):
                state_error(body.get("revision")==rev,"名单已更新，请刷新后重试。",409)
            if kind=="check":
                new=s.validate(body.get("contacts"))
                self.reset_pending()
                approved=s.read(self.data/"enabled.json",{})
                if (current and approved.get("config")==rev
                        and isinstance(approved.get("ids"),list) and len(approved["ids"])==len(current)):
                    known={entry["name"]:approved["ids"][i] for i,entry in enumerate(current)}
                    if all(entry["name"] in known for entry in new):
                        new_ids=[known[entry["name"]] for entry in new]
                        with self.exclusive():
                            state_error(s.fingerprint(self.items())==rev,"名单已更新，请刷新后重试。",409)
                            try:
                                s.write(self.config,new)
                                s.write(self.data/"enabled.json",{"config":s.fingerprint(new),"ids":new_ids,"time":time.time()})
                            except Exception:
                                s.write(self.config,current)
                                s.write(self.data/"enabled.json",approved)
                                raise
                        self.message("done","名单已保存。")
                        return reply({"ok":True,"instant":True,"message":"名单已保存。"})
                self.start(kind,token,contacts=new,revision=rev)
            elif kind=="apply":
                pending=self.pending
                state_error(pending and pending["owner"]==token and body.get("token")==pending["token"] and pending["revision"]==rev,
                            "名单预览已过期或发生变化，请重新检查。",409)
                with self.exclusive():
                    state_error(s.fingerprint(self.items())==rev,"名单有变，请重新检查。",409)
                    new=pending["contacts"]
                    old=s.read(self.data/"enabled.json",{})
                    try:
                        s.write(self.config,new)
                        s.write(self.data/"enabled.json",{"config":s.fingerprint(new),"ids":pending["ids"],"time":time.time()})
                    except Exception:
                        s.write(self.config,current)
                        s.write(self.data/"enabled.json",old)
                        raise
                self.reset_pending()
                self.message("done","名单已更新。")
            elif kind=="discard":
                state_error(not self.pending or self.pending["owner"]==token,"请回到原窗口操作。",403)
                self.reset_pending()
                self.message("idle","")
            elif kind=="schedule":
                active=body.get("active")
                state_error(type(active) is bool,"请选择定时状态。")
                if active:
                    start,end=body.get("start"),body.get("end","")
                    state_error(isinstance(end,str),"时间格式不正确。")
                    hhmm(start)
                    if end:
                        state_error(hhmm(end)>hhmm(start),"结束时间必须晚于开始时间，不支持跨午夜。")
                    self.approval(current)
                    if self.admin:await command("/usr/bin/bash","timer.sh",start,*([end] if end else []))
                    else:schedule.prepare(self.data,True,start,end)
                else:
                    if self.admin:await command("/usr/bin/bash","timer.sh","stop")
                    else:schedule.prepare(self.data,False)
                self.timer_cache=None
            elif kind=="send":
                name=body.get("name")
                state_error(any(entry["name"]==name for entry in current),"好友不在名单中。")
                self.approval(current)
                state_error(not s.sent_today(s.read(self.data/"history.json",{}),name,s.today()),"这位好友今天已发送成功，未重发。",409)
                self.start(kind,token,name=name,revision=rev)
            elif kind in ("probe","login","friends"):
                self.start(kind,token)
            else:
                raise Failure("未知操作。",404)
            return reply({"ok":True})

    def start(self,kind,token,**kwargs):
        self.owner=token
        self.task={"kind":kind,"status":"running","message":"正在连接抖音网页版…","view":""}
        self.runner=asyncio.create_task(self.queued(kind,token,kwargs))

    async def queued(self,kind,token,kwargs):
        if BROWSER.locked():self.message("running","正在排队，浏览器空闲后自动继续。")
        try:
            async with BROWSER:
                if kind=="automatic":
                    if not schedule.claim(self.data):
                        self.message("idle","")
                        return
                elif not valid_session(token):
                    self.message("idle","会话已过期，请重新登录。")
                    return
                self.message("running","正在连接抖音网页版…")
                await self.run(kind,token,kwargs)
                if kind=="automatic":schedule.finish(self.data,self.task["status"]=="done")
        except asyncio.CancelledError:
            self.message("idle","已取消。")
        except Exception as exc:
            print("job error",type(exc).__name__)
            self.message("error","操作未完成，请稍后重试。")

    async def run(self,kind,token,kwargs):
        proc=folder=None
        try:
            if kind=="check":
                folder=tempfile.TemporaryDirectory(dir=RUNTIME)
                kwargs["directory"]=folder.name
            if not self.admin:
                result=await members.run(self,kind,kwargs,command,self.uid==TEST_MEMBER)
            else:
                login=kind=="login"
                args=[sys.executable,"-u",str(HERE/("interactive.py" if login else "jobs.py"))]
                if DEMO and login: args.append("--demo")
                proc=await asyncio.create_subprocess_exec(*args,cwd=ROOT,stdin=asyncio.subprocess.DEVNULL if login else asyncio.subprocess.PIPE,
                                stderr=asyncio.subprocess.DEVNULL,stdout=asyncio.subprocess.PIPE)
                if login:
                    async with asyncio.timeout(650):
                        result={"error":"登录窗口已关闭，未确认登录。"}
                        while True:
                            raw=await proc.stdout.readline()
                            if not raw:break
                            msg=raw.decode().strip()
                            if msg.startswith("READY "):
                                self.key=msg[6:]
                                self.message("ready","请用抖音扫码并完成验证。","/view/")
                            elif msg=="LOGIN_OK":
                                result={"message":"抖音已登录。"}
                                break
                            elif msg.startswith("ERROR "):
                                raise Failure(msg[6:140])
                        await proc.wait()
                else:
                    payload=json.dumps(dict(kind=kind,**kwargs)).encode()
                    out,_=await asyncio.wait_for(proc.communicate(payload),540)
                    result=json.loads(out)
            if result.get("error"):
                raise Failure(result["error"])
            if "friends" in result and isinstance(result["friends"], list):
                s.write(self.friends_path, {"updated": stamp(), "items": clean_friends(result["friends"])})
            if kind=="check" and valid_session(token):
                self.pending=dict(folder=folder,expires=now()+1800,owner=token,token=secrets.token_hex(16),
                                  contacts=kwargs["contacts"],revision=kwargs["revision"],ids=result["ids"])
                folder=None
            self.account("ok")
            self.message("done",result["message"])

        except asyncio.CancelledError:
            self.message("idle","已关闭登录窗口。")
        except (Failure,s.Stop) as error:
            exc=Failure(str(error)) if isinstance(error,s.Stop) else error
            if any(v in exc.message for v in ("私信列表","遇到验证","登录失效")):
                self.account("expired")
            self.message("error",exc.message)
        except Exception as exc:
            print("worker error",type(exc).__name__)
            self.message("error","操作未完成，请检查登录状态和网络。")
        finally:
            self.key=None
            if self.ws:
                await self.ws.close()
            if folder: folder.cleanup()
            if proc and proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.terminate()
                    try: await asyncio.wait_for(proc.wait(),8)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()

    async def stream(self,req,token):
        state_error(req.headers.get("Origin")==PUBLIC,"来源无效。",403)
        state_error(self.ws is None,"登录窗口已经打开。",409)
        reader,writer=await asyncio.open_unix_connection(str(self.socket))
        ws=web.WebSocketResponse(protocols=("binary",),heartbeat=18,compress=False,max_msg_size=512*1024)
        self.ws=ws
        async def to_view():
            try:
                while self.owns(token):
                    buf=await reader.read(65536)
                    if not buf:break
                    await ws.send_bytes(buf)
            finally:
                await ws.close()
        relay=None
        try:
            await ws.prepare(req)
            relay=asyncio.create_task(to_view())
            async for event in ws:
                if not self.owns(token) or event.type!=WSMsgType.BINARY:break
                writer.write(event.data)
                await writer.drain()
        finally:
            self.ws=None
            if relay:relay.cancel()
            writer.close()
            await ws.close()
        return ws

    async def stop(self,app):
        if self.busy():
            self.runner.cancel()
            with suppress(asyncio.CancelledError): await self.runner
        self.reset_pending()


async def scheduler():
    while True:
        expire_sessions()
        for p in list(PANELS.values()):
            p.expire()
            if p.busy() and p.task["kind"]=="login" and not valid_session(p.owner):
                p.runner.cancel()
        for name,uid in members.scheduled():
            try:
                if schedule.due(members.HOME/uid):
                    if uid not in PANELS:PANELS[uid]=Panel(uid,name)
                    p=PANELS[uid]
                    if not p.busy():p.start("automatic",None)
            except Exception as exc:
                print("schedule error",type(exc).__name__)
        await asyncio.sleep(5)


async def schedule_lifetime(app):
    routine=asyncio.create_task(scheduler())
    yield
    routine.cancel()
    with suppress(asyncio.CancelledError):await routine
    await asyncio.gather(*(p.stop(app) for p in PANELS.values()),return_exceptions=True)


async def handle(req):
    path=req.path
    if req.method=="GET" and path in ("/","/app.css","/app.js"):
        return web.FileResponse(HERE/"static"/(path[1:] or "index.html"))
    if req.method=="GET" and re.fullmatch(r"/assets/(?:dy|stickers)/[0-9]{1,3}\.webp",path):
        src=HERE/"static"/path[1:]
        if src.is_file():return web.FileResponse(src,headers={"Content-Type":"image/webp"})
    if req.method=="POST":
        state_error(req.headers.get("Origin")==PUBLIC and req.headers.get("X-Panel")=="1" and
                    req.content_type=="application/json","页面来源无效，请刷新。",403)
        body=await req.json()
        state_error(isinstance(body,dict),"参数错误。")
        if path in ("/api/auth","/api/register"):return await authenticate(req,body,path=="/api/register")
    token=req.cookies.get(COOKIE,"")
    state_error(valid_session(token),"请先登录控制台。",401)
    panel=PANELS[AUTH[token][1]]
    if req.method=="POST" and path.startswith("/api/"):
        state_error(req.headers.get("X-Workspace")==AUTH[token][2],"登录账户已变化，请刷新后再操作。",409)
        if path=="/api/password":return await password_update(req,body,token,panel)
        return await panel.operate(path[5:],body,token)
    state_error(req.method=="GET","请求方式无效。",405)
    if path=="/api/state":return await panel.state(token)
    match=re.fullmatch(r"/api/preview/([0-9a-f]{32})/([0-9]{1,4})",path)
    if match:
        panel.expire()
        p=panel.pending
        state_error(p and p["owner"]==token and p["token"]==match[1] and int(match[2])<len(p["contacts"]),"未找到预览。",404)
        return web.FileResponse(Path(p["folder"].name)/(match[2]+".png"))
    if path.startswith("/view/"):
        state_error(panel.owns(token),"登录窗口不可用。",403)
        if path=="/view/ws":return await panel.stream(req,token)
        if path=="/view/key":return reply({"key":panel.key})
        if path in ("/view/","/view/view.js"):
            return web.FileResponse(HERE/("view.html" if path.endswith("/") else "view.js"))
        if re.fullmatch(r"/view/(core|vendor)/[a-zA-Z0-9._/-]+\.js",path) and ".." not in path:
            src=Path("/usr/share/novnc")/path[6:]
            if src.is_file():return web.FileResponse(src)
    raise Failure("页面不存在。",404)


async def headers(req,response):
    view=req.path.startswith("/view/")
    asset=req.path.startswith("/assets/")
    origin="wss://"+PUBLIC.split("://",1)[1]
    response.headers.update({"Cache-Control":"public, max-age=86400" if asset else "no-store","Referrer-Policy":"no-referrer",
        "X-Content-Type-Options":"nosniff","X-Frame-Options":"SAMEORIGIN" if view else "DENY",
        "Permissions-Policy":"camera=(), microphone=(), geolocation=()",
        "Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; img-src 'self' data: blob:; "
        f"connect-src 'self' {origin}; frame-ancestors "+("'self'" if view else "'none'")})


@web.middleware
async def safety(req,handler):
    try:
        return await handler(req)
    except Failure as exc:return reply({"error":exc.message},status=exc.code)
    except s.Stop as exc:return reply({"error":str(exc)},status=409)
    except (ValueError,TypeError):return reply({"error":"请求格式不正确。"},status=400)
    except web.HTTPException:raise
    except Exception as exc:
        print("Panel exception",type(exc).__name__)
        return reply({"error":"暂时无法完成，请稍后重试。"},status=500)


if __name__=="__main__":
    os.umask(0o077)
    app=web.Application(middlewares=[safety],client_max_size=96*1024)
    app.on_response_prepare.append(headers)
    app.cleanup_ctx.append(schedule_lifetime)
    app.router.add_route("*","/{any:.*}",handle)
    async def main():
        runner=web.AppRunner(app,access_log=None,handle_signals=True)
        await runner.setup()
        sock=RUNTIME/"app.sock"
        sock.unlink(missing_ok=True)
        site=web.UnixSite(runner,str(sock))
        await site.start()
        sock.chmod(0o660)
        try:await asyncio.Event().wait()
        finally:await runner.cleanup()
    try:asyncio.run(main())
    except web.GracefulExit:pass
