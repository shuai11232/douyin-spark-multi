"""抖音网页版个人会话助手。只在 run 且已确认配置时按一次回车。"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlparse

from playwright.sync_api import Error as BrowserError, sync_playwright

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
CONFIG = ROOT / "config.json"
CHAT = "https://www.douyin.com/chat"
CST = timezone(timedelta(hours=8))
ROWS = '[class*="conversationConversationItemtitle"]:not([class*="titleWrapper"]), [data-e2e="conversation-title"]'
LIST_SCROLLER = '[class*="conversationConversationListwrapper"]'
HEADER_TITLE = 'div.RightPanelHeadertitle, span.RightPanelHeadertitle'
EDIT = 'div[contenteditable="true"]:visible, textarea:visible, [contenteditable="plaintext-only"]:visible'
EMOJI_BTN = 'svg.messageMsgInputiconAction, [class*="messageMsgInputiconAction"], [data-e2e="emoji-btn"]'
EMOJI_PANEL = '[class*="componentsemojiemojiPanel"]'
EMOJI_SUBTABS = '[class*="emojiEmojisModalTabsubTab"]'
STICKER_ITEM = '[class*="emojiEmojiItememojiItem"]'
STICKER_DESC = '[class*="emojiEmojiItememojiItemDesc"]'
QR = '#animate_qrcode_container:visible, [data-e2e="login-qrcode"]:visible, [class*="qrcode-wrapper"]:visible'
STOP = re.compile(r"^(请完成安全验证|安全验证|请完成验证|操作过于频繁|操作频繁|请拖动滑块|请进行验证|访问过于频繁)")
BAD = re.compile(r"^(消息发送失败|发送失败|对方设置了隐私权限|消息未发送|私信功能已被限制)")
STICKER_RE = re.compile(r"^\[(表情包|收藏表情):([^\[\]]+)\]$")
ANY_STICKER_RE = re.compile(r"\[(表情包|收藏表情):[^\[\]]*\]")
DEFAULT = "来续火花啦 🔥"


class Stop(Exception):
    pass


class FatalStop(Stop):
    pass


def today():
    return datetime.now(CST).date().isoformat()


def save(path, payload):
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def read(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, obj):
    save(path, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode())


def _valid_char(c):
    o = ord(c)
    return (c.isprintable()
            or c in ("\u200d", "\ufe0e", "\ufe0f", "\u20e3")
            or 0xE0020 <= o <= 0xE007F)


def clean(value, limit):
    return (isinstance(value, str) and 0 < len(value) <= limit and value.strip() == value
            and all(_valid_char(c) for c in value))


def sticker_spec(message):
    m = STICKER_RE.fullmatch(message)
    if not m:
        return None
    kind, target = m.group(1), m.group(2).strip()
    if kind == "收藏表情":
        if not target.isdigit() or not 1 <= int(target) <= 50:
            raise Stop("收藏表情序号请填写 1–50 之间的整数，例如 [收藏表情:1]。")
        return ("favorite", int(target))
    if not target:
        raise Stop("表情包名称不能为空，例如 [表情包:续火花]。")
    return ("official", target)


def validate(items):
    if not isinstance(items, list) or not items:
        raise Stop("请先执行 setup，为好友设置独一无二的备注。")
    names = set()
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"name", "message"}
                or not clean(item["name"], 60) or not clean(item["message"], 200)):
            raise Stop("每项只填 name 和 message，分别为 1–60、1–200 个字符的单行文字，首尾不留空格。")
        if ANY_STICKER_RE.search(item["message"]):
            if not STICKER_RE.fullmatch(item["message"]):
                raise Stop("表情包消息须单独发送，请勿与文字混写，例如 [表情包:续火花] 或 [收藏表情:1]。")
            sticker_spec(item["message"])
        if item["name"] in names:
            raise Stop("好友备注重复，请勿添加同名会话。")
        names.add(item["name"])
    return items


def fingerprint(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def disarm():
    for key in ["enabled.json", "checked.json"]:
        (DATA / key).unlink(missing_ok=True)
    for path in DATA.glob("preview-*.png"):
        path.unlink()


def setup():
    items = []
    print("请先在抖音给好友设唯一备注，并确认对方同意。按网页版会话中的名称填写。")
    while True:
        name = input("好友备注（填完后直接回车结束）：").strip()
        if not name:
            break
        msg = input(f"每天发送的文字（回车默认「{DEFAULT}」）：").strip() or DEFAULT
        items.append({"name": name, "message": msg})
    validate(items)
    disarm()
    write(CONFIG, items)
    print("已保存 config.json，发送处于关闭状态。请运行 check。")


@contextmanager
def browser(visible=False, temporary=False):
    with sync_playwright() as pw:
        options = dict(headless=not visible, args=["--mute-audio"])
        if os.name == "nt":
            options["channel"] = "msedge"
        settings = dict(locale="zh-CN", timezone_id="Asia/Shanghai",
                        viewport={"width": 1440, "height": 900})
        if temporary:
            engine = pw.chromium.launch(**options)
            ctx = engine.new_context(**settings)
        else:
            ctx = pw.chromium.launch_persistent_context(
                str(DATA / "profile"), **settings, **options)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(6000)
            page.goto(CHAT, wait_until="domcontentloaded", timeout=45000)
            yield page
        finally:
            ctx.close()
            if temporary:
                engine.close()


def on_chat(page):
    u = urlparse(page.url)
    return u.scheme == "https" and u.netloc == "www.douyin.com" and u.path.rstrip("/") == "/chat"


def guarded(page):
    if page.get_by_text(STOP).first.is_visible() or page.locator(
            '#captcha_container:visible, iframe[src*="captcha"]:visible').count():
        raise FatalStop("遇到验证或访问限制。请在官方客户端手动处理，本次停止。")


def has_list(page):
    return on_chat(page) and page.locator(ROWS).first.is_visible() and not page.locator(QR).count()


def qr_lines(png):
    from PIL import Image
    import zxingcpp
    codes = zxingcpp.read_barcodes(Image.open(BytesIO(png)).convert("L"),
                                   formats=zxingcpp.BarcodeFormat.QRCode)
    if len(codes) != 1 or not codes[0].valid:
        return []
    pixels = memoryview(codes[0].to_image()).tolist()
    if len(pixels) % 2:
        pixels.append([255] * len(pixels[0]))
    return ["".join(" ▄▀█"[2 * int(a < 128) + int(b < 128)] for a, b in zip(top, bottom))
            for top, bottom in zip(pixels[::2], pixels[1::2])]


def login(page, *, visible=False, temporary=False):
    path = DATA / "login.png"
    deadline = time.monotonic() + 150
    last = None
    attempted = False
    print("请用本人抖音 App 扫码并在手机确认。仅扫描官方登录码，不要转发。")
    try:
        while time.monotonic() < deadline:
            guarded(page)
            if has_list(page):
                page.wait_for_timeout(1200)
                if has_list(page):
                    print("已看到私信会话列表。", "本次临时会话即将关闭。" if temporary else "登录资料仅存于 data/profile。")
                    return
            u = urlparse(page.url)
            if u.scheme != "https" or u.hostname not in ("www.douyin.com", "douyin.com", "login.douyin.com"):
                raise Stop("未停留在抖音登录页面，已停止。")
            box = page.locator(QR).first
            if not box.is_visible() and not attempted:
                button = page.get_by_text("登录", exact=True)
                if button.count() == 1 and button.is_visible():
                    attempted = True
                    button.click(timeout=4000)
                    page.wait_for_timeout(1200)
                    continue
            if visible:
                page.wait_for_timeout(1200)
                continue
            if box.is_visible():
                try:
                    png = box.screenshot(timeout=5000)
                except BrowserError:
                    # Login dialog may disappear while the phone approves the session.
                    page.wait_for_timeout(600)
                    continue
                lines = qr_lines(png)
                if lines and lines != last:
                    print("请放大终端，确保二维码没有折行。也可用 scp 取图：", path)
                    for line in lines:
                        print("\033[30;107m" + line + "\033[0m")
                    last = lines
                save(path, png)
            elif not page.locator(ROWS).count():
                save(path, page.screenshot())
            if path.exists() and last is None:
                print("如终端未出码，可在另一终端用 scp 下载查看", path)
                last = []
            page.wait_for_timeout(1800)
        raise Stop("150 秒内未看到会话列表。请确认网页版可用、已有近期聊天，再重新 login。")
    finally:
        if not visible:
            path.unlink(missing_ok=True)


def ensure_chat(page):
    guarded(page)
    if not has_list(page):
        raise FatalStop("无法确认私信列表，请检查登录状态、网页权限或页面结构。")


def rows(page, name):
    return page.locator(ROWS).filter(visible=True, has_text=re.compile(r"^\s*" + re.escape(name) + r"\s*$"))


def list_conversations(page, limit=120):
    ensure_chat(page)
    raw = page.evaluate(r"""async ([rowSel, scrollerSel, limit]) => {
        const scroller = document.querySelector(scrollerSel);
        const seen = new Map();
        const nodeIds = new WeakMap();
        let nextNodeId = 1;
        let order = 0;
        const collect = () => {
            const nodes = [...document.querySelectorAll(rowSel)]
                .filter(el => !el.querySelector(rowSel));
            for (const el of nodes) {
                const r = el.getBoundingClientRect();
                if (!r.width || !r.height) continue;
                const name = (el.innerText || '').trim();
                if (!name) continue;
                const row = el.closest('[data-e2e="conversation-item"]')
                    || el.closest('[class*="conversationConversationItemwrapper"]')
                    || el.closest('[data-conversation-id],[data-conversation-short-id]')
                    || el.parentElement;
                const idxHolder = row ? row.closest('[data-index]') : null;
                const idxStr = idxHolder?.dataset?.index ?? '';
                const idx = /^\d+$/.test(idxStr) ? Number(idxStr) : null;
                const cid = row?.dataset?.conversationId || row?.dataset?.conversationShortId || '';
                let key;
                if (idx !== null) key = `idx:${idx}`;
                else if (cid) key = `cid:${cid}`;
                else {
                    if (!nodeIds.has(el)) nodeIds.set(el, nextNodeId++);
                    key = `node:${nodeIds.get(el)}`;
                }
                const streak = row?.querySelector('[class*="commonStreaknormalText"]')?.innerText?.trim() || '';
                const time = row?.querySelector('[class*="timeStr"]')?.innerText?.trim() || '';
                const group = Boolean(row?.querySelector('[class*="commonConversationIconnoDrag"]')
                    && !row?.querySelector('[class*="commonIMAvataravatarContainer"]'));
                if (!seen.has(key)) {
                    seen.set(key, {idx, order: order++, name, streak, time, group});
                } else {
                    const prev = seen.get(key);
                    if (!prev.streak && streak) prev.streak = streak;
                    if (!prev.time && time) prev.time = time;
                    if (!prev.group && group) prev.group = group;
                }
            }
        };
        if (scroller && scroller.scrollHeight > scroller.clientHeight + 5) {
            scroller.scrollTop = 0;
            await new Promise(r => setTimeout(r, 140));
            collect();
            const step = Math.max(240, Math.floor((scroller.clientHeight || 600) * 0.7));
            let y = 0;
            let stagnant = 0;
            for (let iter = 0; iter < 30 && seen.size < limit; iter++) {
                const prevSize = seen.size;
                const maxY = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
                if (maxY <= 0) break;
                y = Math.min(y + step, maxY);
                scroller.scrollTop = y;
                await new Promise(r => setTimeout(r, 180));
                collect();
                if (y >= maxY - 2) {
                    if (seen.size === prevSize) stagnant++;
                    else stagnant = 0;
                    if (stagnant >= 2) break;
                }
            }
            scroller.scrollTop = 0;
            await new Promise(r => setTimeout(r, 120));
        } else {
            collect();
        }
        return [...seen.values()].sort((a, b) => {
            if (a.idx !== null && b.idx !== null) return a.idx - b.idx;
            return a.order - b.order;
        });
    }""", [ROWS, LIST_SCROLLER, limit])
    guarded(page)
    counts = {}
    valid = []
    for entry in raw:
        name = (entry.get("name") or "").strip()
        if not clean(name, 60):
            continue
        counts[name] = counts.get(name, 0) + 1
        valid.append(entry)
    result = []
    emitted = set()
    for entry in valid:
        name = entry["name"].strip()
        if name in emitted:
            continue
        emitted.add(name)
        streak = str(entry.get("streak") or "").strip()[:40]
        time_text = str(entry.get("time") or "").strip()[:30]
        result.append({
            "name": name,
            "streak": streak,
            "time": time_text,
            "duplicate": counts[name] > 1,
            "group": bool(entry.get("group")),
        })
        if len(result) >= limit:
            break
    return result


def match(page, name):
    ensure_chat(page)
    found = rows(page, name)
    if found.count() == 1:
        return found
    if found.count() > 1:
        raise Stop("当前可见列表中找到多个同名会话。请先在抖音设唯一备注。")
    scroller = page.locator(LIST_SCROLLER).first
    if scroller.count():
        max_scroll = scroller.evaluate("el => Math.max(0, el.scrollHeight - el.clientHeight)")
        client_h = scroller.evaluate("el => el.clientHeight || 600")
        if max_scroll > 0:
            step = max(240, int(client_h * 0.7))
            y = 0
            for _ in range(35):
                scroller.evaluate("(el, pos) => { el.scrollTop = pos; }", y)
                page.wait_for_timeout(220)
                ensure_chat(page)
                found = rows(page, name)
                if found.count() == 1:
                    return found
                if found.count() > 1:
                    raise Stop("当前可见列表中找到多个同名会话。请先在抖音设唯一备注。")
                cur_max = scroller.evaluate("el => Math.max(0, el.scrollHeight - el.clientHeight)")
                if y >= cur_max:
                    break
                y = min(y + step, cur_max)
    raise Stop("当前会话列表中未找到唯一同名会话。请设唯一备注、置顶并用手机先聊一次。")


def row_id(row):
    return row.evaluate("""el => {
      const r = el.closest('[data-conversation-id],[data-conversation-short-id]');
      return r ? (r.dataset.conversationId || r.dataset.conversationShortId || '') : '';
    }""")


def locate(page, name, expected=None):
    row = match(page, name)
    identifier = row_id(row)
    if expected is not None and identifier != expected:
        raise Stop("网页会话标识已变，请重新 check。")
    row.click()
    for _ in range(20):
        page.wait_for_timeout(300)
        ensure_chat(page)
        if header(page, name) and page.locator(EDIT).count() == 1:
            # Allow the previous conversation and any restored draft to finish switching.
            page.wait_for_timeout(800)
            verify(page, name, identifier)
            return identifier
    raise Stop("未能核对右侧会话标题和唯一输入框，已停止。")


def header(page, name):
    row = rows(page, name)
    min_x = 300
    if row.count() == 1:
        bounds = row.bounding_box()
        if bounds:
            min_x = max(300, bounds["x"] + bounds["width"])
    pattern = re.compile(r"^\s*" + re.escape(name) + r"(?:\s*[（(]\d+[）)])?\s*$")
    exact = page.locator(HEADER_TITLE)
    candidates = exact.all() if exact.count() else page.get_by_text(pattern).all()
    titles = []
    for el in candidates:
        rect = el.bounding_box()
        if not rect or rect["x"] < min_x or not (0 <= rect["y"] < 105):
            continue
        info = el.evaluate(
            f"e => (e instanceof HTMLElement && !e.closest({json.dumps(ROWS)})) ? (e.innerText || '').trim() : null"
        )
        if info is not None and pattern.fullmatch(info):
            titles.append(rect)
    return titles[0] if len(titles) == 1 else None


def verify(page, name, identifier, text=""):
    if row_id(match(page, name)) != identifier or not header(page, name):
        raise Stop("当前会话与目标不一致。")
    editor = page.locator(EDIT)
    if editor.count() != 1 or not editor.is_editable():
        raise Stop("未找到唯一可用的消息输入框。")
    rect = editor.bounding_box()
    if not rect or rect["x"] < 300 or rect["y"] < 400:
        raise Stop("输入框位置异常。")
    if value(editor) != text:
        raise Stop("输入框已有草稿或与配置不一致，未按回车。")
    return editor


def value(editor):
    return editor.evaluate(r"""e => {
        const isEmoji = el => {
            if (el.tagName === 'IMG') {
                const t = el.getAttribute('alt') || el.getAttribute('title') || el.parentElement?.getAttribute('title') || '';
                return /^\[[^\[\]]+\]$/.test(t);
            }
            const t = el.getAttribute('title') || '';
            return /^\[[^\[\]]+\]$/.test(t) && !!el.querySelector('img');
        };
        for (const el of e.querySelectorAll('img,video,canvas,[contenteditable=false]')) {
            if (el.tagName === 'VIDEO' || el.tagName === 'CANVAS') return null;
            if (!isEmoji(el)) return null;
        }
        if (e.value !== undefined) {
            return e.value.replace(/\n$/, '');
        }
        const walk = node => {
            if (node.nodeType === 3) return node.nodeValue || '';
            if (node.nodeType !== 1) return '';
            const t = node.getAttribute('title') || node.getAttribute('alt') || '';
            if (/^\[[^\[\]]+\]$/.test(t) && (node.tagName === 'IMG' || node.querySelector('img'))) return t;
            if (node.tagName === 'BR') return '\n';
            let out = '';
            for (const child of node.childNodes) out += walk(child);
            return out;
        };
        const text = walk(e).replace(/\n$/, '');
        // The web chat editor keeps a zero-width space in an empty line.
        return e.matches('.messageEditorinputArea') ? text.replace(/\u200b/g, '') : text;
    }""")


def _text_bubbles_js(mode):
    return r"""([target, bottom, mark]) => {
        const walk = node => {
            if (node.nodeType === 3) return node.nodeValue || '';
            if (node.nodeType !== 1) return '';
            const t = node.getAttribute('title') || node.getAttribute('alt') || '';
            if (/^\[[^\[\]]+\]$/.test(t) && (node.tagName === 'IMG' || node.querySelector('img'))) return t;
            if (node.tagName === 'BR') return '\n';
            let out = '';
            for (const child of node.childNodes) out += walk(child);
            return out;
        };
        const norm = s => s.replace(/\u200b/g, '').trim();
        const want = norm(target);
        const bubbles = document.querySelectorAll('[class*="MessageItemTextbubbleContent"], [class*="MessageItemTextbubbleTextContent"]');
        const nodes = [];
        if (bubbles.length) {
            for (const el of bubbles) {
                if (el.closest('[contenteditable],textarea')) continue;
                if (el.matches('[class*="MessageItemTextbubbleContent"]') && el.querySelector('[class*="MessageItemTextbubbleTextContent"]')) continue;
                const r = el.getBoundingClientRect();
                if (!r.width || !r.height || r.x + r.width <= 780) continue;
                if (!mark && (r.y <= 105 || r.y >= bottom)) continue;
                if (norm(walk(el)) === want) nodes.push(el);
            }
        } else {
            for (const el of document.querySelectorAll('p, div, span')) {
                if (el.closest('[contenteditable],textarea')) continue;
                const r = el.getBoundingClientRect();
                if (!r.width || !r.height || r.x + r.width <= 780) continue;
                if (!mark && (r.y <= 105 || r.y >= bottom)) continue;
                const childMatch = [...el.children].some(ch => norm(walk(ch)) === want);
                if (!childMatch && norm(walk(el)) === want) nodes.push(el);
            }
        }
        if (mark) {
            window.__sparkSeenText = new WeakSet(nodes);
            return nodes.filter(el => { const r = el.getBoundingClientRect(); return r.y > 105 && r.y < bottom; }).length;
        }
        const seen = window.__sparkSeenText;
        const fresh = seen ? nodes.filter(el => !seen.has(el)).length : 0;
        return {count: nodes.length, fresh};
    }"""


def bubble_count(page, message, editor):
    bottom = editor.bounding_box()["y"]
    return page.evaluate(_text_bubbles_js("count"), [message, bottom, False])["count"]


def mark_text_bubbles(page, message, editor):
    bottom = editor.bounding_box()["y"]
    return page.evaluate(_text_bubbles_js("mark"), [message, bottom, True])


def has_new_text_bubble(page, message, editor, before):
    bottom = editor.bounding_box()["y"]
    res = page.evaluate(_text_bubbles_js("check"), [message, bottom, False])
    return res["fresh"] > 0 or res["count"] > before


def _sticker_bubbles_js():
    return r"""([bottom, mark]) => {
        const nodes = [];
        for (const img of document.querySelectorAll('img')) {
            if (img.closest('[class*="componentsemojiemojiPanel"], [contenteditable], textarea, [class*="semi-avatar"], [class*="ShareAwemeref"]')) continue;
            const r = img.getBoundingClientRect();
            if (r.width < 44 || r.height < 44 || r.x + r.width <= 780) continue;
            if (!mark && (r.y <= 105 || r.y >= bottom)) continue;
            nodes.push(img);
        }
        if (mark) {
            window.__sparkSeenStickers = new WeakSet(nodes);
            return nodes.filter(el => { const r = el.getBoundingClientRect(); return r.y > 105 && r.y < bottom; }).length;
        }
        const seen = window.__sparkSeenStickers;
        const fresh = seen ? nodes.filter(el => !seen.has(el)).length : 0;
        return {count: nodes.length, fresh};
    }"""


def sticker_bubble_count(page, editor):
    bottom = editor.bounding_box()["y"]
    return page.evaluate(_sticker_bubbles_js(), [bottom, False])["count"]


def mark_sticker_bubbles(page, editor):
    bottom = editor.bounding_box()["y"]
    return page.evaluate(_sticker_bubbles_js(), [bottom, True])


def has_new_sticker_bubble(page, editor, before):
    bottom = editor.bounding_box()["y"]
    res = page.evaluate(_sticker_bubbles_js(), [bottom, False])
    return res["fresh"] > 0 or res["count"] > before


def send_sticker(page, name, identifier, day, spec):
    kind, target = spec
    editor = verify(page, name, identifier)
    panel = page.locator(EMOJI_PANEL).first
    try:
        if not panel.is_visible():
            btn = page.locator(EMOJI_BTN).first
            if not btn.is_visible():
                raise Stop("未找到抖音表情面板按钮，请检查网页结构。")
            btn.click()
            for _ in range(12):
                page.wait_for_timeout(250)
                if panel.is_visible():
                    break
        if not panel.is_visible():
            raise Stop("未能打开抖音表情面板。")
        subtabs = panel.locator(EMOJI_SUBTABS)
        if kind == "favorite":
            if subtabs.count() < 3:
                raise Stop("未找到抖音收藏表情包标签。")
            subtabs.nth(2).click()
            page.wait_for_timeout(600)
            items = panel.locator(STICKER_ITEM)
            if items.count() < target:
                raise Stop(f"收藏表情包不足 {target} 个，请先在抖音收藏对应表情。")
            chosen = items.nth(target - 1)
        else:
            if subtabs.count() >= 1:
                subtabs.nth(0).click()
                page.wait_for_timeout(500)
            matches = panel.locator(STICKER_ITEM).filter(
                has=page.locator(STICKER_DESC, has_text=re.compile(r"^\s*" + re.escape(target) + r"\s*$")))
            if matches.count() < 1:
                raise Stop(f"未在抖音表情包中找到「{target}」。")
            chosen = matches.first
        chosen.scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        verify(page, name, identifier)
        before = mark_sticker_bubbles(page, editor)
        claim(name, day)
        box = chosen.locator('[class*="emojiEmojiItemimgBox"]').first
        (box if box.count() and box.is_visible() else chosen).click()
        for _ in range(16):
            page.wait_for_timeout(500)
            ensure_chat(page)
            if page.get_by_text(BAD).first.is_visible() or not header(page, name):
                break
            if has_new_sticker_bubble(page, editor, before):
                page.wait_for_timeout(1000)
                ensure_chat(page)
                if not page.get_by_text(BAD).first.is_visible() and header(page, name):
                    history = read(DATA / "history.json")
                    history[name]["state"] = STATE_OK
                    write(DATA / "history.json", history)
                    print("发送成功。")
                    return
                break
        raise Stop("表情包发送失败，可重试。")
    finally:
        try:
            if panel.is_visible():
                page.keyboard.press("Escape")
                page.wait_for_timeout(250)
        except BrowserError:
            pass


STATE_OK = "成功"
STATE_FAIL = "失败"


def normalize_state(state):
    if state in (STATE_OK, "网页出现新气泡"):
        return STATE_OK
    if state:
        return STATE_FAIL
    return ""


def sent_today(history, name, day):
    rec = history.get(name, {})
    return rec.get("day") == day and normalize_state(rec.get("state")) == STATE_OK


def mark_failed(name, day):
    history = read(DATA / "history.json", {})
    if not sent_today(history, name, day):
        history[name] = {"day": day, "state": STATE_FAIL}
        write(DATA / "history.json", history)


def claim(name, day):
    history = read(DATA / "history.json", {})
    if today() != day:
        raise FatalStop("已跨日，停止本次发送。")
    if sent_today(history, name, day):
        raise Stop("今天已发送成功，跳过。")
    history[name] = {"day": day, "state": STATE_FAIL}
    write(DATA / "history.json", history)


def send(page, item, identifier, day):
    name, msg = item["name"], item["message"]
    spec = sticker_spec(msg)
    if spec:
        return send_sticker(page, name, identifier, day, spec)
    editor = verify(page, name, identifier)
    before = mark_text_bubbles(page, msg, editor)
    editor.click()
    verify(page, name, identifier)
    if not editor.evaluate("e => e.contains(document.activeElement)"):
        raise Stop("输入框没有焦点。")
    page.keyboard.insert_text(msg)
    page.wait_for_timeout(400)
    verify(page, name, identifier, msg)
    if not editor.evaluate("e => e.contains(document.activeElement)"):
        raise Stop("输入焦点发生变化，未按回车。")
    claim(name, day)
    editor.press("Enter")
    for _ in range(16):
        page.wait_for_timeout(500)
        ensure_chat(page)
        if page.get_by_text(BAD).first.is_visible() or not header(page, name):
            break
        if not value(editor) and has_new_text_bubble(page, msg, editor, before):
            page.wait_for_timeout(1000)
            ensure_chat(page)
            if not page.get_by_text(BAD).first.is_visible() and header(page, name):
                history = read(DATA / "history.json")
                history[name]["state"] = STATE_OK
                write(DATA / "history.json", history)
                print("发送成功。")
                return
            break
    raise Stop("消息发送失败，可重试。")


def approval(items):
    approved = read(DATA / "enabled.json", {})
    if approved.get("config") != fingerprint(items):
        raise Stop("尚未启用或配置已修改。请依次运行 check、enable。")
    return approved["ids"]


def process(page, items, ids=None):
    day = today()
    if ids is None:
        disarm()
    for _ in range(25):
        if has_list(page):
            break
        guarded(page)
        page.wait_for_timeout(600)
    ensure_chat(page)
    page.wait_for_timeout(1200)
    checked = []
    skipped = []
    for i, item in enumerate(items, 1):
        name = item["name"]
        print(f"会话 #{i}", flush=True)
        if ids is not None and sent_today(read(DATA / "history.json", {}), name, day):
            print("今天已发送成功，跳过。")
            continue
        if ids is None:
            identifier = locate(page, name, None)
            checked.append(identifier)
            title = header(page, name)
            shot = page.screenshot(clip={"x": max(0, title["x"] - 90), "y": max(0, title["y"] - 24),
                                         "width": min(540, title["width"] + 160), "height": 68})
            save(DATA / f"preview-{i}.png", shot)
            print(f"核对 data/preview-{i}.png：{name}，计划发送「{item['message']}」。未输入、未发送。")
        else:
            try:
                identifier = locate(page, name, ids[i - 1])
                send(page, item, identifier, day)
            except FatalStop:
                raise
            except Stop as exc:
                mark_failed(name, day)
                skipped.append((i, name, str(exc)))
                print(f"会话 #{i} 发送失败，继续下一位：{exc}", flush=True)
                try:
                    if page.locator(EMOJI_PANEL).first.is_visible():
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(250)
                except BrowserError:
                    pass
                ensure_chat(page)
    if ids is None:
        write(DATA / "checked.json", {"config": fingerprint(items), "ids": checked, "time": time.time()})
        print("已暂停自动发送。核对每个预览后再运行 enable。")
    elif skipped:
        print(f"本轮批量发送结束，共 {len(skipped)} 位好友发送失败，可稍后重试。", flush=True)


def execute(cmd):
    if cmd == "probe":
        with browser(visible=True, temporary=True) as page:
            return login(page, visible=True, temporary=True)
    if cmd == "setup":
        return setup()
    if cmd == "disable":
        disarm()
        print("已关闭发送。")
        return
    if cmd == "login":
        disarm()
        with browser(visible=os.name == "nt") as page:
            return login(page, visible=os.name == "nt")
    items = validate(read(CONFIG))
    if cmd == "status":
        print("已启用" if read(DATA / "enabled.json", {}).get("config") == fingerprint(items) else "发送已关闭")
        history = read(DATA / "history.json", {})
        for item in items:
            record = history.get(item["name"], {})
            print(item["name"], record.get("day", ""), normalize_state(record.get("state", "")) or "尚未发送")
        return
    if cmd == "enable":
        preview = read(DATA / "checked.json", {})
        if preview.get("config") != fingerprint(items) or not 0 <= time.time() - preview["time"] < 1800:
            raise Stop("请先用当前配置运行 check，30 分钟内完成核对。")
        for i, item in enumerate(items, 1):
            print(f"#{i}  {item['name']}  →  {item['message']}")
        print("未经平台允许自动发送私信有违规和账号受限风险。仅在获准、对方同意并核对预览后启用。")
        if input("输入 YES 启用实际发送（此命令不发消息）：") != "YES":
            raise Stop("未确认。")
        disarm()
        write(DATA / "enabled.json", preview)
        print("已启用。run 将立即尝试发送，定时任务可单独设置。")
        return
    ids = None if cmd == "check" else approval(items)
    if cmd == "ready":
        return
    if cmd == "check":
        disarm()
    elif all(sent_today(read(DATA / "history.json", {}), x["name"], today()) for x in items):
        print("今天所有会话都已发送成功，不重复发送。")
        return
    with browser() as page:
        process(page, items, ids)


def lock_task(lock):
    if os.name == "nt":
        import msvcrt
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise Stop("已有任务执行中或无法锁定文件。") from exc
    else:
        import fcntl
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Stop("已有任务执行中。") from exc


def main():
    parser = argparse.ArgumentParser(description="个人会话助手")
    parser.add_argument("command", choices="probe login setup check enable run status disable ready".split())
    cmd = parser.parse_args().command
    os.umask(0o077)
    DATA.mkdir(mode=0o700, exist_ok=True)
    DATA.chmod(0o700)
    with (DATA / "lock").open("a+b") as lock:
        lock_task(lock)
        execute(cmd)


if __name__ == "__main__":
    try:
        main()
    except (Stop, OSError, ValueError, EOFError) as exc:
        sys.exit(f"已停止：{exc}")
    except BrowserError as exc:
        sys.exit(f"浏览器操作失败（{type(exc).__name__}）。请检查依赖、网络、登录和网页结构。有过发送尝试时先查看 status。")
    except KeyboardInterrupt:
        sys.exit("已取消。")
