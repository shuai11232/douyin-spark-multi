"""Offline tests. All browser requests are intercepted before navigation."""
from io import BytesIO
import base64
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import zxingcpp
from playwright.sync_api import sync_playwright

import spark as s


ITEM = {"name": "朋友(甲)", "message": "来续火花啦 🔥"}
HTML = """<!doctype html><meta charset=utf-8>
<style>
.conversationConversationItemtitle {width:200px; height:55px}
#title {position: absolute; top:20px; left:480px}
#edit {position: absolute; top:720px; left:420px; width:820px; height:64px; border:1px solid}
#history {position:absolute;right:95px;top:200px}
</style>
<div data-conversation-id="42"><div class="conversationConversationItemtitle">朋友(甲)</div></div>
<div id="title">另一个人</div>
<div id="history"></div><div id="edit" contenteditable="true"></div>
<script>
window.sent=0;
document.querySelector('.conversationConversationItemtitle').onclick = function() {
 document.querySelector('#title').innerText = this.innerText;
};
document.querySelector('#edit').onkeydown = function(e){
 if (e.key !== 'Enter') return;
 e.preventDefault();
 window.sent++;
 let el = document.createElement('p');
 el.textContent = this.innerText;
 this.innerText = '';
 if (window.fail) el.textContent = '发送失败';
 document.querySelector('#history').append(el);
};
</script>"""


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        p = patch.multiple(s, DATA=Path(temp.name), CONFIG=Path(temp.name) / "cfg.json")
        p.start()
        self.addCleanup(p.stop)

    def test_config(self):
        self.assertEqual(s.validate([ITEM]), [ITEM])
        for ok_msg in ("早安 ❤️☀️", "续火花 ❤️‍🔥 1️⃣", "续火花 [比心]", "[微笑][玫瑰]", "[表情包:续火花]", "[收藏表情:1]", "[收藏表情:50]"):
            self.assertEqual(s.validate([dict(ITEM, message=ok_msg)])[0]["message"], ok_msg)
        for bad in (
            [],
            [ITEM, ITEM],
            [dict(ITEM, message="hi\nbye")],
            [dict(ITEM, name=" ")],
            [dict(ITEM, message="早上好 [表情包:续火花]")],
            [dict(ITEM, message="[收藏表情:0]")],
            [dict(ITEM, message="[收藏表情:51]")],
            [dict(ITEM, message="[收藏表情:abc]")],
        ):
            with self.assertRaises(s.Stop):
                s.validate(bad)

    def test_before_confirmation(self):
        s.write(s.CONFIG, [ITEM])
        with self.assertRaises(s.Stop):
            s.execute("run")

    def test_reset_on_change(self):
        s.write(s.DATA / "enabled.json", {"config": s.fingerprint([ITEM]), "ids": ["42"]})
        with self.assertRaises(s.Stop):
            s.approval([dict(ITEM, message="已更改")])

    def test_midnight(self):
        with self.assertRaises(s.Stop):
            s.claim(ITEM["name"], "1990-01-01")

    def test_task_lock(self):
        path = s.DATA / "lock"
        with path.open("a+b") as first, path.open("a+b") as second:
            s.lock_task(first)
            with self.assertRaises(s.Stop):
                s.lock_task(second)
        with path.open("a+b") as third:
            s.lock_task(third)

    def test_temporary_probe(self):
        with patch.object(s, "browser") as browser, patch.object(s, "login") as login:
            s.execute("probe")
            browser.assert_called_once_with(visible=True, temporary=True)
            login.assert_called_once_with(browser.return_value.__enter__.return_value,
                                          visible=True, temporary=True)
        self.assertFalse(list(s.DATA.iterdir()))

    def test_qr(self):
        code = zxingcpp.create_barcode("offline-demo", zxingcpp.BarcodeFormat.QRCode)
        image = Image.frombytes("L", memoryview(code.to_image(scale=6)).shape[::-1],
                                bytes(code.to_image(scale=6)))
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        lines = s.qr_lines(buffer.getvalue())
        self.assertGreater(len(lines), 10)
        matrix = []
        for line in lines:
            for bit in (2, 1):
                matrix.extend(0 if " ▄▀█".index(c) & bit else 255 for c in line)
        restored = Image.frombytes("L", (len(lines[0]), 2 * len(lines)), bytes(matrix))
        self.assertEqual(zxingcpp.read_barcode(restored.resize((350, 350), Image.Resampling.NEAREST)).text, "offline-demo")

    def test_browser(self):
        with sync_playwright() as pw:
            opts = {}
            if os.name == "nt":
                opts["channel"] = "msedge"
            browser = pw.chromium.launch(**opts)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.route("**/*", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=HTML))
                page.goto(s.CHAT)
                self.exercise(page)
            finally:
                browser.close()

    def exercise(self, page):
        name = ITEM["name"]
        # Show a synthetic QR, then replace the dialog with the test inbox.
        code = zxingcpp.create_barcode("offline-demo", zxingcpp.BarcodeFormat.QRCode)
        img = code.to_image(scale=6)
        png = BytesIO()
        Image.frombytes("L", memoryview(img).shape[::-1], bytes(img)).save(png, "PNG")
        encoded = base64.b64encode(png.getvalue()).decode()
        page.set_content(f'<img id="animate_qrcode_container" src="data:image/png;base64,{encoded}">')
        page.evaluate("""() => setTimeout(() => document.body.innerHTML =
            '<div class="conversationConversationItemtitle">好友</div>', 1300)""")
        with patch("builtins.print") as log:
            s.login(page)
            self.assertTrue(any("二维码没有折行" in str(call) for call in log.call_args_list))
        self.assertFalse((s.DATA / "login.png").exists())
        page.goto(s.CHAT)
        self.check_editor_placeholder(page)
        s.write(s.CONFIG, [ITEM])
        s.process(page, [ITEM])
        self.assertEqual(page.evaluate("sent"), 0)
        self.assertTrue((s.DATA / "preview-1.png").is_file())
        with patch("builtins.input", return_value="YES"):
            s.execute("enable")
        ids = s.approval([ITEM])
        self.assertEqual(ids, ["42"])
        with self.assertRaises(s.Stop):
            s.locate(page, name, "different")
        page.locator("#title").evaluate("el => el.innerText='其他人'")
        with self.assertRaises(s.Stop):
            s.verify(page, name, "42")
        page.locator("#title").evaluate("el => el.innerText='朋友(甲)'")
        page.locator("#edit").fill("旧草稿")
        with self.assertRaises(s.Stop):
            s.send(page, ITEM, "42", s.today())
        self.assertEqual(page.evaluate("sent"), 0)
        page.locator("#edit").fill("")
        s.process(page, [ITEM], ids)
        self.assertEqual(page.evaluate("sent"), 1)
        s.execute("run")
        self.assertEqual(page.evaluate("sent"), 1)
        with patch.object(s, "today", return_value="2099-12-25"):
            page.evaluate("window.fail=true")
            with self.assertRaisesRegex(s.Stop, "失败"):
                s.send(page, ITEM, "42", s.today())
            self.assertEqual(s.read(s.DATA / "history.json")[name]["state"], "失败")
            # Retry is allowed when previous attempt failed
            page.evaluate("document.querySelector('#history').innerHTML=''")
            with self.assertRaisesRegex(s.Stop, "失败"):
                s.send(page, ITEM, "42", s.today())
            self.assertEqual(page.evaluate("sent"), 3)
            # Once retry succeeds, no further send is allowed on the same day
            page.evaluate("window.fail=false; document.querySelector('#history').innerHTML=''")
            s.process(page, [ITEM], ids)
            self.assertEqual(page.evaluate("sent"), 4)
            self.assertEqual(s.read(s.DATA / "history.json")[name]["state"], "成功")
            s.execute("run")
            self.assertEqual(page.evaluate("sent"), 4)
        page.locator(s.ROWS).evaluate("el=>el.after(el.cloneNode(true))")
        with self.assertRaises(s.Stop):
            s.match(page, name)
        page.evaluate("document.body.innerHTML='<h1>安全验证</h1>'")
        with self.assertRaises(s.Stop):
            s.guarded(page)
        s.disarm()
        with self.assertRaises(s.Stop):
            s.approval([ITEM])

    def check_editor_placeholder(self, page):
        editor = page.locator("#edit")
        editor.evaluate("el=>el.classList.add('messageEditorinputArea')")
        editor.evaluate("el=>el.innerHTML='<div class=ace-line><span>\\u200b</span></div>'")
        self.assertEqual(s.value(editor), "")
        editor.fill("\u200b已有草稿")
        self.assertEqual(s.value(editor), "已有草稿")
        editor.fill("续火花\u200b")
        self.assertEqual(s.value(editor), "续火花")
        editor.evaluate("el=>el.innerHTML='<span contenteditable=false>附件</span>'")
        self.assertIsNone(s.value(editor))
        editor.evaluate("""el=>el.innerHTML='续火花 <span class="TextMessageTextemoji" title="[比心]"><img src="data:image/gif;base64,R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs="></span>'""")
        self.assertEqual(s.value(editor), "续火花 [比心]")
        editor.fill("")
        self.check_douyin_emoji_and_stickers(page)

    def check_douyin_emoji_and_stickers(self, page):
        # Verify Douyin [表情] bubbles rendered as <span title="[比心]"><img></span> are counted properly
        page.evaluate("""() => {
            const box = document.createElement('div');
            box.className = 'MessageItemTextbubbleContent MessageItemTextcustomBubbleContent';
            box.style.cssText = 'position:absolute;right:95px;top:300px';
            box.innerHTML = '<div class="MessageItemTextbubbleTextContent">续火花 <span class="TextMessageTextemoji" title="[比心]"><img width="20" height="20"></span></div>';
            document.body.append(box);
            const large = document.createElement('div');
            large.className = 'MessageItemTextbubbleContent MessageItemTextlargeEmojiBubble';
            large.style.cssText = 'position:absolute;right:95px;top:360px';
            large.innerHTML = '<span class="TextMessageTextemoji TextMessageTextlargeEmoji" title="[思考]"><img width="48" height="48"></span>';
            document.body.append(large);
        }""")
        editor = page.locator("#edit")
        self.assertEqual(s.bubble_count(page, "续火花 [比心]", editor), 1)
        self.assertEqual(s.bubble_count(page, "[思考]", editor), 1)
        page.evaluate("() => document.querySelectorAll('.MessageItemTextbubbleContent').forEach(e => e.remove())")
        # Verify sticker panel selection & send_sticker
        page.evaluate("""() => {
            const btn = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
            btn.setAttribute('class', 'messageMsgInputiconAction');
            btn.style.cssText = 'position:absolute;left:1300px;top:730px;width:32px;height:32px;cursor:pointer';
            const panel = document.createElement('div');
            panel.className = 'componentsemojiemojiPanel';
            panel.style.cssText = 'display:none;position:absolute;left:1080px;top:480px;width:340px;height:220px';
            panel.innerHTML = `
              <div class="componentsemojitabPanel">
                <div class="emojiEmojiItememojiItem"><div class="emojiEmojiItemimgBox"><img width="55" height="55"></div><div class="emojiEmojiItememojiItemDesc">续火花</div></div>
              </div>
              <div class="emojiEmojisModalTabtabs"><div class="emojiEmojisModalTabtabList">
                <div class="emojiEmojisModalTabsubTab">t0</div>
                <div class="emojiEmojisModalTabsubTab">t1</div>
                <div class="emojiEmojisModalTabsubTab">t2</div>
              </div></div>`;
            btn.addEventListener('click', () => { panel.style.display = 'block'; });
            panel.querySelector('.emojiEmojiItemimgBox').addEventListener('click', () => {
                // Simulate virtual scroll: existing top sticker scrolls above y=105 while new sticker enters viewport
                const old = document.querySelector('#existing-sticker');
                if (old) old.style.top = '10px';
                const img = document.createElement('img');
                img.style.cssText = 'position:absolute;right:95px;top:420px;width:88px;height:88px';
                img.src = 'data:image/gif;base64,R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs=';
                document.body.append(img);
            });
            const existing = document.createElement('img');
            existing.id = 'existing-sticker';
            existing.style.cssText = 'position:absolute;right:95px;top:220px;width:88px;height:88px';
            existing.src = 'data:image/gif;base64,R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs=';
            document.body.append(existing, btn, panel);
        }""")
        with patch.object(s, "today", return_value="2099-12-26"):
            s.locate(page, ITEM["name"], "42")
            s.send(page, {"name": ITEM["name"], "message": "[表情包:续火花]"}, "42", "2099-12-26")
        self.assertEqual(s.read(s.DATA / "history.json")[ITEM["name"]]["state"], "成功")
        # Verify batch process continues to next friend even if an earlier friend fails
        page.evaluate("""() => {
            const r2 = document.createElement('div');
            r2.setAttribute('data-conversation-id', '43');
            r2.innerHTML = '<div class="conversationConversationItemtitle">朋友(乙)</div>';
            r2.querySelector('.conversationConversationItemtitle').onclick = function() {
                document.querySelector('#title').innerText = this.innerText;
                document.querySelector('#history').innerHTML = '';
            };
            document.querySelector('[data-conversation-id="42"]').after(r2);
        }""")
        item2 = {"name": "朋友(乙)", "message": "来续火花啦 🔥"}
        with patch.object(s, "today", return_value="2099-12-27"):
            page.evaluate("window.fail=true")
            orig_send = s.send
            def send_side_effect(pg, it, ident, day):
                if it["name"] == item2["name"]:
                    pg.evaluate("window.fail=false")
                return orig_send(pg, it, ident, day)
            with patch.object(s, "send", side_effect=send_side_effect):
                s.process(page, [ITEM, item2], ["42", "43"])
            hist = s.read(s.DATA / "history.json")
            self.assertEqual(hist[ITEM["name"]]["state"], "失败")
            self.assertEqual(hist[item2["name"]]["state"], "成功")
        (s.DATA / "history.json").unlink(missing_ok=True)
        page.evaluate("""() => {
            window.fail = false;
            window.sent = 0;
            document.querySelector('#history').innerHTML = '';
            document.querySelector('#title').innerText = '另一个人';
            document.querySelector('[data-conversation-id="43"]')?.remove();
            document.querySelectorAll('.MessageItemTextbubbleContent, .componentsemojiemojiPanel, .messageMsgInputiconAction').forEach(e => e.remove());
            document.querySelectorAll('body > img').forEach(e => e.remove());
        }""")
        self.check_list_conversations_and_scroll(page)

    def check_list_conversations_and_scroll(self, page):
        # Test list_conversations with wrapper/leaf titles, streaks, duplicates, and virtual scroll
        page.evaluate("""() => {
            const list = document.createElement('div');
            list.className = 'conversationConversationListwrapper';
            list.style.cssText = 'position:absolute;left:0;top:120px;width:280px;height:160px;overflow-y:scroll';
            const inner = document.createElement('div');
            inner.style.cssText = 'position:relative;height:900px';
            const allRows = [
                {idx: 0, name: '好友A', streak: '305', time: '02:06'},
                {idx: 1, name: '重名好友', streak: '', time: '01:50'},
                {idx: 2, name: '好友B', streak: '重燃中 1/3', time: '01:05'},
                {idx: 3, name: '重名好友', streak: '', time: '昨天'},
                {idx: 4, name: '远方好友', streak: '88', time: '03/25'},
            ];
            const renderWindow = () => {
                inner.innerHTML = '';
                const top = list.scrollTop;
                const slice = top < 200 ? allRows.slice(0, 3) : allRows.slice(2, 5);
                for (const r of slice) {
                    const holder = document.createElement('div');
                    holder.setAttribute('data-index', String(r.idx));
                    holder.style.cssText = 'position:absolute;left:0;width:260px;height:60px;top:' + (r.idx * 140) + 'px';
                    holder.innerHTML =
                        '<div class="conversationConversationItemwrapper" data-e2e="conversation-item">' +
                        '<div class="conversationConversationItemtitleWrapper">' +
                        '<div class="conversationConversationItemtitle">' + r.name + '</div>' +
                        (r.streak ? '<div class="commonStreaknormalText">' + r.streak + '</div>' : '') +
                        '<div class="ConversationItemTagNextToTitletimeStr">' + r.time + '</div>' +
                        '</div></div>';
                    inner.append(holder);
                }
            };
            list.addEventListener('scroll', renderWindow);
            list.append(inner);
            renderWindow();
            document.body.append(list);
        }""")
        found = s.list_conversations(page)
        by_name = {f["name"]: f for f in found}
        self.assertIn("好友A", by_name)
        self.assertEqual(by_name["好友A"]["streak"], "305")
        self.assertEqual(by_name["好友A"]["time"], "02:06")
        self.assertFalse(by_name["好友A"]["duplicate"])
        self.assertIn("好友B", by_name)
        self.assertEqual(by_name["好友B"]["streak"], "重燃中 1/3")
        self.assertIn("重名好友", by_name)
        self.assertTrue(by_name["重名好友"]["duplicate"])
        self.assertIn("远方好友", by_name)
        self.assertEqual(by_name["远方好友"]["streak"], "88")
        # Verify match() scrolls to locate off-screen friend
        row = s.match(page, "远方好友")
        self.assertEqual(row.count(), 1)
        # Verify group chat header with member count suffix like 群名(3) matches while unrelated suffixes do not,
        # and ensure sibling SVG icons like RightPanelHeadertitleBarMoreIcon never break header()
        page.evaluate("""() => {
            const grp = document.createElement('div');
            grp.className = 'RightPanelHeadertitle';
            grp.style.cssText = 'position:absolute;top:20px;left:366px;width:80px;height:21px';
            grp.innerText = '远方好友(3)';
            const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
            icon.setAttribute('class', 'RightPanelHeadertitleBarMoreIcon');
            icon.style.cssText = 'position:absolute;top:17px;left:1400px;width:24px;height:25px';
            document.body.append(grp, icon);
        }""")
        self.assertIsNotNone(s.header(page, "远方好友"))
        page.evaluate("() => { document.querySelector('.RightPanelHeadertitle').innerText = '远方好友（12）'; }")
        self.assertIsNotNone(s.header(page, "远方好友"))
        page.evaluate("() => { document.querySelector('.RightPanelHeadertitle').innerText = '远方好友(甲)'; }")
        self.assertIsNone(s.header(page, "远方好友"))
        page.evaluate("() => { document.querySelectorAll('.RightPanelHeadertitle, .RightPanelHeadertitleBarMoreIcon, .conversationConversationListwrapper').forEach(e => e.remove()); }")


if __name__ == "__main__":
    unittest.main()
