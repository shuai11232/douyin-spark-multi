"""Short-lived, single-purpose Playwright jobs. Never run the whole contact list here."""
from pathlib import Path
import json
import os
import sys
from contextlib import redirect_stdout

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spark as s

def run(job):
    kind = job["kind"]
    checked = []
    with (s.DATA/"lock").open("a+b") as lock:
        s.lock_task(lock)
        if kind == "send":
            items = s.validate(s.read(s.CONFIG))
            if job["revision"] != s.fingerprint(items):
                raise s.Stop("名单已更新，请刷新。")
            ids = s.approval(items)
            targets = [(i,x) for i,x in enumerate(items) if x["name"] == job["name"]]
            if len(targets) != 1:
                raise s.Stop("找不到唯一的好友。")
            idx, item = targets[0]
            day = s.today()
            if s.read(s.DATA/"history.json",{}).get(item["name"],{}).get("day") == day:
                raise s.Stop("今天已经尝试过，未重复发送。")
        with s.browser() as page:
            for _ in range(40):
                if s.has_list(page):
                    break
                s.guarded(page)
                page.wait_for_timeout(500)
            s.ensure_chat(page)
            page.wait_for_timeout(1000)
            if kind == "probe":
                return {"message":"已确认抖音登录有效。"}
            if kind == "check":
                contacts = s.validate(job["contacts"])
                dest = Path(job["directory"])
                for num, c in enumerate(contacts):
                    try:
                        name = c["name"]
                        checked.append(s.locate(page, name))
                        rect = s.header(page, name)
                        if not rect:
                            raise s.Stop("标题已改变，停止检查。")
                        page.screenshot(path=str(dest/f"{num}.png"),clip={
                            "x": max(0,rect["x"]-89), "y":max(0,rect["y"]-21),
                            "width":min(560,rect["width"]+168), "height":62})
                    except s.Stop as exc:
                        raise s.Stop(f"第 {num+1} 位「{c['name']}」：{exc}") from exc
                return {"message":"名单检查完成，请核对头像、备注和消息。","ids":checked}
            if kind == "send":
                ident = s.locate(page, item["name"], ids[idx])
                s.send(page, item, ident, day)
                return {"message":f"「{item['name']}」的网页会话出现新气泡，请在抖音确认送达。"}
            raise s.Stop("操作不受支持。")

if __name__=="__main__":
    os.umask(0o077)
    try:
        with open(os.devnull,"w") as null, redirect_stdout(null):
            answer = run(json.load(sys.stdin))
    except s.Stop as exc:
        answer = {"error":str(exc)}
    except s.BrowserError:
        answer = {"error":"网页没有正常响应，请检查登录或网络。发送结果请在抖音核对。"}
    except Exception:
        answer = {"error":"任务中断，请先检查抖音和当天记录。"}
    print(json.dumps(answer,ensure_ascii=False))
