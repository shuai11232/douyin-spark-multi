import RFB from './core/rfb.js';

const display = document.getElementById('display');
const status = document.getElementById('status');
const zoom = document.getElementById('zoom');
const keyboard = document.getElementById('keyboard');
const keys = document.getElementById('keys');
let rfb;
let connected = false;

function end(message) {
  connected = false;
  status.hidden = false;
  status.textContent = message;
  zoom.disabled = keyboard.disabled = true;
  keys.hidden = true;
}

// Buttons dispatch keypresses directly to the selected remote input.
for (const label of [...'1234567890', '删除', '回车']) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = label;
  if (label.length !== 1) button.className = 'action';
  button.addEventListener('click', () => {
    if (!connected) return;
    const [sym, code] = label === '删除' ? [0xff08, 'Backspace']
      : label === '回车' ? [0xff0d, 'Enter'] : [label.charCodeAt(0), 'Digit' + label];
    rfb.sendKey(sym, code);
    rfb.focus();
  });
  keys.append(button);
}
keyboard.addEventListener('click', () => {
  keys.hidden = !keys.hidden;
  keyboard.setAttribute('aria-pressed', String(!keys.hidden));
  keyboard.textContent = keys.hidden ? '数字键盘' : '收起键盘';
});
zoom.addEventListener('click', () => {
  const full = zoom.getAttribute('aria-pressed') !== 'true';
  zoom.setAttribute('aria-pressed', String(full));
  zoom.textContent = full ? '适应窗口' : '放大画面';
  display.style.inset = full ? '-50%' : '0';
});
function blockShortcut(event) {
  if (event.altKey || event.ctrlKey || event.metaKey ||
      /^(Alt|Meta|Control|F\d+$|ContextMenu)/.test(event.key)) {
    event.stopImmediatePropagation();
    event.preventDefault();
  }
}
for (const type of ['keydown', 'keyup']) {
  display.addEventListener(type, blockShortcut, true);
}
display.addEventListener('contextmenu', e => e.preventDefault());
window.addEventListener('pagehide', () => rfb?.disconnect(), {once: true});

async function open() {
  const response = await fetch('/view/key', {cache: 'no-store', headers: {'X-Panel':'1'}});
  if (!response.ok) throw new Error();
  const {key} = await response.json();
  rfb = new RFB(display, 'wss://' + location.host + '/view/ws', {
    credentials: {password: key},
    shared: false,
    wsProtocols: ['binary']
  });
  rfb.scaleViewport = true;
  rfb.resizeSession = false;
  rfb.focusOnClick = true;
  rfb.addEventListener('connect', () => {
    connected = true;
    status.hidden = true;
    zoom.disabled = keyboard.disabled = false;
    rfb.focus();
  });
  rfb.addEventListener('disconnect', () => {
    end('登录窗口已关闭，请查看控制台显示的登录状态。');
  });
  rfb.addEventListener('securityfailure', () => {
    end('登录窗口已失效，请重新连接。');
  });
}
open().catch(() => end('无法连接登录窗口，请返回控制台重试。'));
