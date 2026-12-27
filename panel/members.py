"""Member storage and the limited IPC bridge to DynamicUser browsers."""
from pathlib import Path
import os, re, sqlite3, asyncio, json, stat, secrets, shutil, time
import spark as s

HOME=s.DATA/"members"
HOME.mkdir(mode=0o700,exist_ok=True)
DB=sqlite3.connect(HOME/"users.db")
DB.execute("CREATE TABLE IF NOT EXISTS users (login TEXT PRIMARY KEY, username TEXT NOT NULL, uid TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, digest TEXT NOT NULL)")
DB.commit()
RUNTIME=Path("/run/spark-panel/jobs")
RUNTIME.mkdir(mode=0o700,exist_ok=True)
RUNTIME.chmod(0o700)


def lookup(login):
    if login=="admin":
        return ("admin","admin",s.read(s.DATA/"panel-secret.json"))
    found=DB.execute("SELECT username,uid,salt,digest FROM users WHERE login=?", (login,)).fetchone()
    if found:
        return (found[0],found[1],dict(salt=found[2],digest=found[3]))


def register(username,secret):
    uid=secrets.token_hex(12)
    (HOME/uid).mkdir(mode=0o700)
    with DB:
        DB.execute("INSERT INTO users VALUES(?,?,?,?,?)",(username.lower(),username,uid,secret["salt"],secret["digest"]))
    return uid


def update(uid,secret):
    if uid=="admin":
        s.write(s.DATA/"panel-secret.json",secret)
    else:
        with DB:
            DB.execute("UPDATE users SET salt=?,digest=? WHERE uid=?",(secret["salt"],secret["digest"],uid))


def scheduled():
    for row in DB.execute("SELECT username,uid FROM users"):
        if (HOME/row[1]/"schedule.json").exists():
            yield row


def readfile(path,limit=512*1024):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        meta=os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_size>limit or meta.st_nlink!=1:
            raise ValueError("invalid job file")
        return f.read(limit)


def validate(items):
    if any(not isinstance(i,dict) for i in items):
        raise s.Stop("名单格式不正确。")
    return s.validate(items) if items else []


async def run(panel,kind,kwargs,cmd,demo):
    uid=panel.uid
    if not re.fullmatch("[a-f0-9]{24}",uid):
        raise ValueError("Unknown account")
    unit=f"spark-user@{uid}.service"
    root=RUNTIME/uid
    ctl=("systemctl","--no-ask-password")
    job=dict(kind=kind,**kwargs)
    if kind=="login":
        job["demo"]=demo
    if kind in ("automatic","send"):
        job["approvedItems"]=panel.items()
        job["approval"]=s.read(panel.data/"enabled.json")
    if shutil.disk_usage(s.DATA).free<2**30:
        raise s.Stop("服务器可用空间不足，请联系管理员。")
    if root.exists():
        await cmd(*ctl,"stop",unit)
        shutil.rmtree(root)
    # The parent is 0700. The worker sees this one job via an isolated bind mount.
    root.mkdir(mode=0o700)
    root.chmod(0o777)
    s.write(root/"request",job)
    (root/"request").chmod(0o644)
    try:
        await cmd(*ctl,"start",unit)
        deadline=time.monotonic()+660
        checks=0
        while time.monotonic()<deadline:
            if kind=="login" and panel.key is None and (root/"ready").exists():
                panel.key=json.loads(readfile(root/"ready",1024))["key"]
                panel.message("ready","请用抖音扫码并完成验证。","/view/")
            if (root/"response").exists():
                result=json.loads(readfile(root/"response"))
                if kind in ("automatic","send"):
                    history=result.get("history")
                    if isinstance(history,dict):
                        s.write(panel.data/"history.json",history)
                if kind=="check" and "ids" in result:
                    if len(result["ids"])!=len(job["contacts"]):
                        raise s.Stop("预览不完整。")
                    for i in range(len(result["ids"])):
                        name=f"{i}.png"
                        image=readfile(root/name)
                        if not image.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError()
                        s.save(Path(kwargs['directory'])/name,image)
                return result
            checks+=1
            if not checks%15:
                state=(await cmd(*ctl,"show",unit,"-p","ActiveState","--value")).strip()
                if state not in {"active","activating","deactivating"} and not (root/"response").exists():
                    raise s.Stop("独立浏览器已关闭，请稍后再试。")
            await asyncio.sleep(.35)
        raise s.Stop("任务已超时。")
    finally:
        await asyncio.shield(cmd(*ctl,"stop",unit))
        shutil.rmtree(root,ignore_errors=True)
