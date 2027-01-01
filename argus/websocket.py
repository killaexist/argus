"""Минимальный WebSocket-клиент (RFC 6455) на стандартной библиотеке."""

import base64
import hashlib
import os
import socket
import ssl
import struct

from urllib.parse import urlsplit


WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OPCODE_TEXT = 0x1
OPCODE_BINARY = 0x2
OPCODE_CLOSE = 0x8
OPCODE_PING = 0x9
OPCODE_PONG = 0xA


class WebSocketError(Exception):
    pass


class WebSocketClosed(WebSocketError):
    pass


def encode_frame(
    payload: bytes,
    opcode: int = OPCODE_TEXT,
    mask: bool = True,
    fin: bool = True,
) -> bytes:
    header = bytearray()
    header.append((0x80 if fin else 0) | opcode)
    length = len(payload)
    mask_bit = 0x80 if mask else 0

    if length < 126:
        header.append(mask_bit | length)
    elif length <= 0xFFFF:
        header.append(mask_bit | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(mask_bit | 127)
        header.extend(struct.pack("!Q", length))

    if not mask:
        return bytes(header) + payload

    key = os.urandom(4)
    masked = bytes(
        byte ^ key[index % 4] for index, byte in enumerate(payload)
    )
    return bytes(header) + key + masked


class FrameReader:

    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data: bytes) -> list[tuple[bool, int, bytes]]:
        self.buffer.extend(data)
        frames: list[tuple[bool, int, bytes]] = []

        while True:
            frame = self._pop()

            if frame is None:
                return frames

            frames.append(frame)

    def _pop(self) -> tuple[bool, int, bytes] | None:
        buffer = self.buffer

        if len(buffer) < 2:
            return None

        first, second = buffer[0], buffer[1]
        final = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        offset = 2

        if length == 126:
            if len(buffer) < offset + 2:
                return None
            length = struct.unpack("!H", buffer[offset:offset + 2])[0]
            offset += 2
        elif length == 127:
            if len(buffer) < offset + 8:
                return None
            length = struct.unpack("!Q", buffer[offset:offset + 8])[0]
            offset += 8

        key = b""

        if masked:
            if len(buffer) < offset + 4:
                return None
            key = bytes(buffer[offset:offset + 4])
            offset += 4

        if len(buffer) < offset + length:
            return None

        payload = bytes(buffer[offset:offset + length])
        del buffer[:offset + length]

        if masked:
            payload = bytes(
                byte ^ key[index % 4]
                for index, byte in enumerate(payload)
            )

        return final, opcode, payload


class WebSocketClient:

    def __init__(self, url: str, timeout: float = 10.0):
        self.url = url
        self.timeout = timeout
        self.socket: socket.socket | None = None
        self.reader = FrameReader()
        self.pending: list[tuple[bool, int, bytes]] = []
        self.fragments: list[bytes] = []
        self.fragment_opcode: int | None = None

    def connect(self) -> None:
        parts = urlsplit(self.url)

        if parts.scheme not in ("ws", "wss") or not parts.hostname:
            raise WebSocketError(f"Некорректный WebSocket-адрес: {self.url}")

        port = parts.port or (443 if parts.scheme == "wss" else 80)
        raw = socket.create_connection(
            (parts.hostname, port), timeout=self.timeout
        )

        connection: socket.socket

        if parts.scheme == "wss":
            context = ssl.create_default_context()
            connection = context.wrap_socket(
                raw, server_hostname=parts.hostname
            )
        else:
            connection = raw

        self.socket = connection
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parts.path or "/"

        if parts.query:
            path += "?" + parts.query

        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parts.hostname}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        connection.sendall(request.encode("utf-8"))
        head, rest = self._read_headers(connection)
        lines = head.decode("iso-8859-1").split("\r\n")

        if not lines or " 101 " not in lines[0] + " ":
            self.close()
            raise WebSocketError(f"WebSocket отклонён: {lines[0]!r}")

        headers = {}

        for line in lines[1:]:
            name, _, value = line.partition(":")

            if name:
                headers[name.strip().lower()] = value.strip()

        expected = base64.b64encode(
            hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
        ).decode("ascii")

        if headers.get("sec-websocket-accept") != expected:
            self.close()
            raise WebSocketError("Неверный Sec-WebSocket-Accept")

        if rest:
            self.pending.extend(self.reader.feed(rest))

    @staticmethod
    def _read_headers(connection) -> tuple[bytes, bytes]:
        buffer = b""

        while b"\r\n\r\n" not in buffer:
            chunk = connection.recv(4096)

            if not chunk:
                raise WebSocketClosed("Соединение закрыто при handshake")

            buffer += chunk

            if len(buffer) > 65_536:
                raise WebSocketError("Слишком большой HTTP-ответ")

        head, _, rest = buffer.partition(b"\r\n\r\n")
        return head, rest

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self.socket is None:
            raise WebSocketClosed("Нет соединения")

        self.socket.sendall(encode_frame(payload, opcode, mask=True))

    def send_text(self, text: str) -> None:
        self._send_frame(OPCODE_TEXT, text.encode("utf-8"))

    def send_pong(self, payload: bytes) -> None:
        self._send_frame(OPCODE_PONG, payload)

    def _recv_frame(self, timeout: float | None) -> tuple[bool, int, bytes]:
        if self.socket is None:
            raise WebSocketClosed("Нет соединения")

        while not self.pending:
            self.socket.settimeout(
                self.timeout if timeout is None else timeout
            )

            try:
                chunk = self.socket.recv(4096)
            except TimeoutError:
                if timeout is not None:
                    raise
                continue
            except OSError as error:
                raise WebSocketError(str(error)) from error

            if not chunk:
                raise WebSocketClosed("Соединение закрыто")

            self.pending.extend(self.reader.feed(chunk))

        return self.pending.pop(0)

    def recv_text(self, timeout: float | None = None) -> str:
        while True:
            final, opcode, payload = self._recv_frame(timeout)

            if opcode == OPCODE_PING:
                self.send_pong(payload)
                continue

            if opcode == OPCODE_PONG:
                continue

            if opcode == OPCODE_CLOSE:
                try:
                    self._send_frame(OPCODE_CLOSE, b"")
                except (OSError, WebSocketError):
                    pass
                raise WebSocketClosed("Соединение закрыто сервером")

            if opcode in (OPCODE_TEXT, OPCODE_BINARY):
                self.fragments = [payload]
                self.fragment_opcode = opcode

                if final:
                    data = payload
                    self.fragments = []
                    self.fragment_opcode = None
                    return data.decode("utf-8")

                continue

            if opcode == 0x0 and self.fragment_opcode is not None:
                self.fragments.append(payload)

                if final:
                    data = b"".join(self.fragments)
                    self.fragments = []
                    self.fragment_opcode = None
                    return data.decode("utf-8")

                continue

            raise WebSocketError(f"Неожиданный opcode: {opcode}")

    def close(self) -> None:
        if self.socket is None:
            return

        try:
            self._send_frame(OPCODE_CLOSE, b"")
        except (OSError, WebSocketError):
            pass

        try:
            self.socket.close()
        finally:
            self.socket = None
