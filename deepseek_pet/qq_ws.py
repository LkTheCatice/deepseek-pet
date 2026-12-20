"""A tiny RFC 6455 WebSocket implementation (server + client) on the stdlib.

Only what an OneBot v11 link needs: text frames, ping/pong, close, and the
HTTP upgrade handshake.  No third-party dependency — the pet ships with Pillow
only, and PyInstaller would have to grow an extra wheel otherwise.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import socket
import struct
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA


def _accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        piece = sock.recv(size - len(chunks))
        if not piece:
            raise ConnectionError("connection closed")
        chunks.extend(piece)
    return bytes(chunks)


def _encode_frame(payload: bytes, opcode: int = OP_TEXT, mask: bool = False) -> bytes:
    header = bytearray()
    header.append(0x80 | opcode)
    length = len(payload)
    flag = 0x80 if mask else 0
    if length < 126:
        header.append(flag | length)
    elif length < (1 << 16):
        header.append(flag | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(flag | 127)
        header.extend(struct.pack("!Q", length))
    if not mask:
        return bytes(header) + payload
    key = b"\x01\x02\x03\x04"
    header.extend(key)
    masked = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    return bytes(header) + masked


class WebSocket:
    """One established WebSocket connection."""

    def __init__(self, sock: socket.socket, *, client_side: bool, peer: str = "") -> None:
        self.sock = sock
        self.client_side = client_side
        self.peer = peer
        self.closed = False
        self._send_lock = threading.Lock()
        self.sock.settimeout(None)

    # ---------- framing ----------

    def send_text(self, text: str) -> None:
        self._send_frame(text.encode("utf-8"), OP_TEXT)

    def _send_frame(self, payload: bytes, opcode: int) -> None:
        if self.closed:
            raise ConnectionError("socket closed")
        frame = _encode_frame(payload, opcode, mask=self.client_side)
        with self._send_lock:
            self.sock.sendall(frame)

    def _read_frame(self) -> tuple[int, bytes]:
        b1, b2 = _recv_exact(self.sock, 2)
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", _recv_exact(self.sock, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", _recv_exact(self.sock, 8))[0]
        key = _recv_exact(self.sock, 4) if masked else b""
        payload = _recv_exact(self.sock, length) if length else b""
        if masked and key:
            payload = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
        if not fin:
            # Fragmented message: glue continuation frames together.
            while True:
                b1next, b2next = _recv_exact(self.sock, 2)
                op2 = b1next & 0x0F
                masked2 = bool(b2next & 0x80)
                length2 = b2next & 0x7F
                if length2 == 126:
                    length2 = struct.unpack("!H", _recv_exact(self.sock, 2))[0]
                elif length2 == 127:
                    length2 = struct.unpack("!Q", _recv_exact(self.sock, 8))[0]
                key2 = _recv_exact(self.sock, 4) if masked2 else b""
                chunk = _recv_exact(self.sock, length2) if length2 else b""
                if masked2 and key2:
                    chunk = bytes(b ^ key2[i % 4] for i, b in enumerate(chunk))
                payload += chunk
                if b1next & 0x80:
                    break
                if op2 != OP_CONT:
                    break
        return opcode, payload

    def recv_text(self) -> str | None:
        """Next text message, or None when the peer closed the socket."""
        while not self.closed:
            try:
                opcode, payload = self._read_frame()
            except (ConnectionError, OSError):
                self.closed = True
                return None
            if opcode == OP_TEXT:
                return payload.decode("utf-8", "replace")
            if opcode == OP_PING:
                try:
                    self._send_frame(payload, OP_PONG)
                except OSError:
                    self.closed = True
                    return None
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                try:
                    self._send_frame(b"", OP_CLOSE)
                except OSError:
                    pass
                self.closed = True
                return None
        return None

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self._send_frame(b"", OP_CLOSE)
        except Exception:
            pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _read_http_head(sock: socket.socket, limit: int = 65536) -> tuple[str, dict[str, str]]:
    data = bytearray()
    while b"\r\n\r\n" not in data:
        if len(data) > limit:
            raise ConnectionError("handshake too large")
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("connection closed during handshake")
        data.extend(chunk)
    head = data.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1")
    lines = head.split("\r\n")
    request_line = lines[0] if lines else ""
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
    return request_line, headers


def server_handshake(sock: socket.socket, token: str = "") -> tuple[str, dict[str, str]]:
    request_line, headers = _read_http_head(sock)
    if "websocket" not in headers.get("upgrade", "").lower():
        _http_error(sock, 400, "Bad Request")
        raise ConnectionError("not a websocket handshake")
    if token:
        supplied = headers.get("authorization", "")
        if supplied.lower().startswith("bearer "):
            supplied = supplied[7:].strip()
        elif not supplied:
            path = request_line.split(" ")[1] if " " in request_line else ""
            query = path.split("?", 1)[1] if "?" in path else ""
            for pair in query.split("&"):
                if pair.startswith("access_token="):
                    supplied = pair.split("=", 1)[1]
        if supplied != token:
            _http_error(sock, 401, "Unauthorized")
            raise ConnectionError("bad token")
    key = headers.get("sec-websocket-key", "")
    if not key:
        _http_error(sock, 400, "Bad Request")
        raise ConnectionError("missing key")
    accept = _accept_key(key)
    response = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
    )
    sock.sendall(response.encode("ascii"))
    return request_line, headers


def client_handshake(sock: socket.socket, host: str, path: str = "/", token: str = "") -> None:
    key = base64.b64encode(hashlib.sha256(str(time.time()).encode()).digest()[:16]).decode()
    extra = f"Authorization: Bearer {token}\r\n" if token else ""
    request = (
        f"GET {path or '/'} HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        f"{extra}\r\n"
    )
    sock.sendall(request.encode("ascii"))
    status_line, headers = _read_http_head(sock)
    if "101" not in status_line:
        raise ConnectionError(f"handshake rejected: {status_line}")
    if headers.get("sec-websocket-accept", "") != _accept_key(key):
        raise ConnectionError("bad Sec-WebSocket-Accept")


def _http_error(sock: socket.socket, code: int, text: str) -> None:
    body = text.encode()
    try:
        sock.sendall(
            f"HTTP/1.1 {code} {text}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


class WebSocketServer:
    """Reverse-WS listener: the OneBot client (NapCat) dials in and pushes events."""

    def __init__(
        self,
        host: str,
        port: int,
        token: str,
        on_open: Callable[[WebSocket, dict[str, str]], None],
        on_message: Callable[[WebSocket, str], None],
        on_close: Callable[[WebSocket], None],
    ) -> None:
        self.host = host
        self.port = port
        self.token = token
        self.on_open = on_open
        self.on_message = on_message
        self.on_close = on_close
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._running = threading.Event()
        self._clients: set[WebSocket] = set()
        self._lock = threading.Lock()
        self.error = ""

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def start(self) -> bool:
        if self.running:
            return True
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self.host, self.port))
            sock.listen(8)
        except OSError as exc:
            self.error = f"监听 {self.host}:{self.port} 失败：{exc}"
            try:
                sock.close()
            except OSError:
                pass
            return False
        sock.settimeout(1.0)
        self._sock = sock
        self.error = ""
        self._running.set()
        self._thread = threading.Thread(target=self._accept_loop, daemon=True, name="qq-ws-accept")
        self._thread.start()
        return True

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while self._running.is_set():
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._serve, args=(conn, addr), daemon=True, name="qq-ws-conn"
            ).start()

    def _serve(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        peer = f"{addr[0]}:{addr[1]}"
        try:
            conn.settimeout(15.0)
            _request, headers = server_handshake(conn, self.token)
        except Exception as exc:
            log.info("QQ 连接握手失败（%s）：%s", peer, exc)
            try:
                conn.close()
            except OSError:
                pass
            return
        ws = WebSocket(conn, client_side=False, peer=peer)
        with self._lock:
            self._clients.add(ws)
        try:
            self.on_open(ws, headers)
        except Exception:
            log.exception("QQ 连接建立回调失败")
        while not ws.closed:
            text = ws.recv_text()
            if text is None:
                break
            try:
                self.on_message(ws, text)
            except Exception:
                log.exception("QQ 消息处理失败")
        with self._lock:
            self._clients.discard(ws)
        try:
            self.on_close(ws)
        except Exception:
            log.exception("QQ 连接关闭回调失败")
        ws.close()

    def broadcast(self, text: str) -> int:
        with self._lock:
            clients = list(self._clients)
        sent = 0
        for ws in clients:
            try:
                ws.send_text(text)
                sent += 1
            except OSError:
                continue
        return sent

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def stop(self) -> None:
        self._running.clear()
        try:
            if self._sock is not None:
                self._sock.close()
        except OSError:
            pass
        with self._lock:
            clients = list(self._clients)
        for ws in clients:
            ws.close()
        with self._lock:
            self._clients.clear()


class WebSocketClient:
    """Forward-WS mode: we dial NapCat's own WebSocket server instead."""

    def __init__(self, url: str, token: str, on_message: Callable[[str], None],
                 on_close: Callable[[], None]) -> None:
        self.url = url
        self.token = token
        self.on_message = on_message
        self.on_close = on_close
        self.ws: WebSocket | None = None
        self.error = ""
        self._thread: threading.Thread | None = None
        self._running = threading.Event()
        self._reconnect = 3.0

    @property
    def connected(self) -> bool:
        return self.ws is not None and not self.ws.closed

    def start(self) -> bool:
        self._running.set()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="qq-ws-client")
        self._thread.start()
        return True

    def _parse(self) -> tuple[str, int, str]:
        raw = self.url.strip()
        if raw.startswith("ws://"):
            raw = raw[5:]
        elif raw.startswith("wss://"):
            raw = raw[6:]
        hostport, _, path = raw.partition("/")
        host, _, port = hostport.partition(":")
        return host or "127.0.0.1", int(port or 3001), "/" + path if path else "/"

    def _loop(self) -> None:
        while self._running.is_set():
            host, port, path = self._parse()
            sock = None
            try:
                sock = socket.create_connection((host, port), timeout=8)
                client_handshake(sock, f"{host}:{port}", path, self.token)
                ws = WebSocket(sock, client_side=True, peer=f"{host}:{port}")
                self.ws = ws
                self.error = ""
                while self._running.is_set():
                    text = ws.recv_text()
                    if text is None:
                        break
                    try:
                        self.on_message(text)
                    except Exception:
                        log.exception("QQ 正向消息处理失败")
            except Exception as exc:
                self.error = f"连接 {host}:{port} 失败：{exc}"
            finally:
                self.ws = None
                try:
                    if sock is not None:
                        sock.close()
                except OSError:
                    pass
                try:
                    self.on_close()
                except Exception:
                    pass
            if self._running.is_set():
                time.sleep(self._reconnect)

    def send_text(self, text: str) -> bool:
        ws = self.ws
        if ws is None or ws.closed:
            return False
        try:
            ws.send_text(text)
            return True
        except OSError:
            return False

    def stop(self) -> None:
        self._running.clear()
        ws = self.ws
        if ws is not None:
            ws.close()
        self.ws = None


def dumps(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
