"""One isolated systemd job. Only the account's browser state is persistent here."""
from pathlib import Path
from contextlib import redirect_stdout
import json
import os
import signal
import sys
import spark as s
import interactive
import jobs

JOB=Path("/run/job")
s.DATA=Path(os.environ['STATE_DIRECTORY'])/'data'
s.CONFIG=s.DATA/'config.json'


def publish(filename, data):
    tmp=JOB/(filename+'.part')
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    tmp.chmod(0o644)
    tmp.replace(JOB/filename)


class LoginNotice:
    def write(self, text):
        if text.startswith("READY "):
            publish("ready",{"key":text[6:].strip()})
        return len(text)

    def flush(self):
        pass


def execute(data):
    kind=data["kind"]
    if kind=="login":
        with redirect_stdout(LoginNotice()):
            interactive.login(data.get('demo',False))
        return {"message":"已确认抖音登录有效。"}
    if kind=="check":
        data["directory"]=str(JOB)
        result=jobs.run(data)
        for i in range(len(result["ids"])):
            (JOB/f"{i}.png").chmod(0o644)
        return result
    if kind in ("automatic","send"):
        current=s.validate(data["approvedItems"])
        s.write(s.CONFIG,current)
        s.write(s.DATA/'enabled.json',data['approval'])
        ids=s.approval(current)
        if kind=="automatic":
            with s.browser() as page:
                s.process(page,current,ids)
            return {"message":"本次定时任务已完成。"}
    return jobs.run(data)


if __name__=="__main__":
    os.umask(0o077)
    s.DATA.mkdir(mode=0o700,exist_ok=True)
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,interactive.interrupt)
    try:
        with open(os.devnull,"w") as sink, redirect_stdout(sink):
            result=execute(json.loads((JOB/'request').read_text(encoding='utf8')))
    except s.Stop as ex:
        result={"error":str(ex)}
    except Exception as ex:
        result={"error":"独立浏览器未完成操作，请稍后重试。","diagnostic":type(ex).__name__}
    result["history"]=s.read(s.DATA/'history.json',{})
    publish("response",result)
