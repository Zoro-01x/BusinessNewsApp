"""Minimal CDP websocket client helper (reused by chatgpt scripts)."""
import socket
import json
import base64
import os
import struct
import time
import urllib.request


def discover_target_id():
    with urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=5) as resp:
        targets = json.loads(resp.read().decode())
    meta_tab = next((t for t in targets if t.get("url") and "meta.ai" in t["url"]), None)
    target = meta_tab or (targets[0] if targets else None)
    if not target:
        raise RuntimeError("No Meta AI tab open in Default profile")
    return target["id"]


TARGET_ID = discover_target_id()


def make_frame(payload, opcode=0x1):
    if isinstance(payload, str):
        payload = payload.encode('utf-8')
    length = len(payload)
    if length < 126:
        header = struct.pack('BB', 0x80 | opcode, 0x80 | length)
    elif length < 65536:
        header = struct.pack('BBH', 0x80 | opcode, 0x80 | 126, length)
    else:
        header = struct.pack('BBQ', 0x80 | opcode, 0x80 | 127, length)
    mask_key = os.urandom(4)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return header + mask_key + masked


class CDP:
    def __init__(self, target_id=TARGET_ID):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(10)
        self.sock.connect(("localhost", 9222))
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            f"GET /devtools/page/{target_id} HTTP/1.1\r\n"
            f"Host: localhost:9222\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"\r\n"
        )
        self.sock.send(handshake.encode('utf-8'))
        resp = b''
        while b'\r\n\r\n' not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("Connection closed during handshake")
            resp += chunk
        self.cmd_id = 0
        self.buf = b''

    def send_cmd(self, method, params=None):
        self.cmd_id += 1
        msg = json.dumps({"id": self.cmd_id, "method": method, "params": params or {}})
        self.sock.send(make_frame(msg))
        return self.cmd_id

    def _frames(self):
        while True:
            while True:
                if len(self.buf) < 2:
                    break
                b1, b2 = self.buf[0], self.buf[1]
                length = b2 & 0x7F
                offset = 2
                if length == 126:
                    if len(self.buf) < 4:
                        break
                    length = struct.unpack('!H', self.buf[2:4])[0]
                    offset = 4
                elif length == 127:
                    if len(self.buf) < 10:
                        break
                    length = struct.unpack('!Q', self.buf[2:10])[0]
                    offset = 10
                masked = bool(b2 & 0x80)
                if masked:
                    offset += 4
                if len(self.buf) < offset + length:
                    break
                if masked:
                    mk = self.buf[offset - 4:offset]
                    data = bytes(b ^ mk[i % 4] for i, b in enumerate(self.buf[offset:offset + length]))
                else:
                    data = self.buf[offset:offset + length]
                self.buf = self.buf[offset + length:]
                try:
                    yield json.loads(data.decode('utf-8', errors='replace'))
                except Exception:
                    pass
            try:
                self.sock.settimeout(0.5)
                chunk = self.sock.recv(65536)
                if not chunk:
                    return
                self.buf += chunk
            except socket.timeout:
                return

    def read_response(self, expected_id, timeout=15):
        start = time.time()
        while time.time() - start < timeout:
            for obj in self._frames():
                if isinstance(obj, dict) and obj.get("id") == expected_id:
                    return obj
                if isinstance(obj, dict) and obj.get("id") != expected_id and obj.get("id") is not None:
                    pass
            time.sleep(0.2)
        return None

    def call(self, method, params=None, timeout=15):
        cid = self.send_cmd(method, params)
        return self.read_response(cid, timeout)

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass
