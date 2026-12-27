"""Small, fail-closed RFB 3.8 input boundary for the noVNC login window.

Reference: RFC 6143, sections 7.1 to 7.5. TigerVNC still performs all
authentication. Only the standard noVNC display and input subset is relayed.
"""
import selectors
import socket
import struct
import threading
from contextlib import closing, suppress
from pathlib import Path


class InvalidMessage(ValueError):
    pass


VERSION = b"RFB 003.008\n"
PIXELS = bytes.fromhex("00000000 20180001 00ff00ff00ff 000810 000000")
ENCODINGS = {0, 1, 2, 5, 7, -260, -224, -239, *range(-32, -22), *range(-256, -246)}
KEYS = {0xff08, 0xff0d, *range(0x30, 0x3a)}


class ClientStream:
    """Parse client messages across arbitrary socket boundaries, with bounded state."""
    def __init__(self, bounds=(0, 0, 1200, 800)):
        self.bounds = bounds
        self.buf = bytearray()
        self.step = 0

    def consume(self, count):
        part = bytes(self.buf[:count])
        del self.buf[:count]
        return part

    def feed(self, data):
        self.buf.extend(data)
        out = bytearray()
        while self.buf:
            if self.step < 4:
                # Protocol version, VncAuth selection, opaque response, ClientInit.
                size = (12, 1, 16, 1)[self.step]
                if len(self.buf) < size:
                    break
                payload = self.consume(size)
                if ((self.step == 0 and payload != VERSION)
                        or (self.step == 1 and payload != b"\x02")
                        or (self.step == 3 and payload[0] not in (0, 1))):
                    raise InvalidMessage()
                self.step += 1
                out.extend(payload)
                continue
            kind = self.buf[0]
            if kind == 2:
                if len(self.buf) < 4:
                    break
                count, = struct.unpack_from(">H", self.buf, 2)
                if count > 64:
                    raise InvalidMessage()
                size = 4 + 4 * count
            elif kind in (0, 3, 4, 5):
                size = {0: 20, 3: 10, 4: 8, 5: 6}[kind]
            else:
                # No clipboard, resize, scancodes, file transfers or extensions.
                raise InvalidMessage()
            if len(self.buf) < size:
                break
            msg = self.consume(size)
            if kind == 0:
                if msg != PIXELS:
                    raise InvalidMessage()
                out.extend(PIXELS)
            elif kind == 2:
                allowed = [value for value, in struct.iter_unpack(">i", msg[4:])
                           if value in ENCODINGS]
                out.extend(struct.pack(">BBH", 2, 0, len(allowed)))
                for value in allowed:
                    out.extend(struct.pack(">i", value))
            elif kind == 3:
                _, inc, x, y, width, height = struct.unpack(">BBHHHH", msg)
                if inc > 1 or x + width > 1200 or y + height > 800 or not width * height:
                    raise InvalidMessage()
                out.extend(msg)
            elif kind == 4:
                _, down, key = struct.unpack(">BBxxI", msg)
                if 0xffb0 <= key <= 0xffb9:
                    key = key - 0xffb0 + 0x30
                if key in KEYS and down <= 1:
                    out.extend(struct.pack(">BBxxI", 4, down, key))
            elif kind == 5:
                _, mask, x, y = struct.unpack(">BBHH", msg)
                left, top, right, bottom = self.bounds
                if mask in (0, 1, 8, 16):
                    if not (left <= x < right and top <= y < bottom):
                        if mask:
                            continue
                        # Release an in-progress drag without reaching browser chrome.
                        x = min(max(x, left), right-1)
                        y = min(max(y, top), bottom-1)
                    out.extend(struct.pack(">BBHH", 5, mask, x, y))
        return bytes(out)


def relay(front, backend, bounds, stopping):
    stream = ClientStream(bounds)
    with socket.socket(socket.AF_UNIX) as desktop, selectors.DefaultSelector() as sel:
        desktop.settimeout(4)
        desktop.connect(str(backend))
        front.settimeout(4)
        sel.register(front, selectors.EVENT_READ)
        sel.register(desktop, selectors.EVENT_READ)
        while not stopping.is_set():
            for event, _ in sel.select(.25):
                source = event.fileobj
                buf = source.recv(32768)
                if not buf:
                    return
                if source is front:
                    filtered = stream.feed(buf)
                    if filtered:
                        desktop.sendall(filtered)
                else:
                    front.sendall(buf)


def serve(stack, public_path, backend_path, bounds):
    """Make the filtered endpoint available only inside the private bind mount."""
    public_path = Path(public_path)
    if public_path.is_socket():
        public_path.unlink()
    server = stack.enter_context(closing(socket.socket(socket.AF_UNIX)))
    server.bind(str(public_path))
    stack.callback(public_path.unlink, missing_ok=True)
    public_path.chmod(0o666)
    server.listen(1)
    server.settimeout(.25)
    stopping = threading.Event()

    def run():
        while not stopping.is_set():
            with suppress(OSError, InvalidMessage):
                front, _ = server.accept()
                with front:
                    relay(front, backend_path, bounds, stopping)

    thread = threading.Thread(target=run, name="login-display", daemon=True)
    thread.start()
    stack.callback(thread.join, 4.5)
    stack.callback(stopping.set)
