#!/usr/bin/env python3
"""RadiaBridge - single-file RadiaCode -> CMF Watch Pro 3 bridge.

    python3 radiabridge.py test                  logic + protocol tests, no hardware
    python3 radiabridge.py sim                   full pipeline against a simulated watch
    python3 radiabridge.py scan                  dump RadiaCode notification text (adb)
    python3 radiabridge.py run                   real watch over BLE, adb source
    python3 radiabridge.py run --transport bleak --script demo
    python3 radiabridge.py dump                  print raw watch button codes
    python3 radiabridge.py scaffold DIR          write the Android app tree

Stdlib only. `bleak` is required for --transport bleak (real watch from a Mac or
Linux box). The detector link is never touched: readings come from the official
RadiaCode app's ongoing notification.

Framing: F5 | len u16 | cmd1 u16 | count u16 | index u16 | cmd2 u16 | AES-CBC(chunk || CRC32_LE)
"""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import struct
import subprocess
import sys
import time
import unittest
import zlib
from dataclasses import dataclass

PKG = "com.almacode.radiacode"
STALE_S = 90.0
MAX_GAP_S = 90.0
MTU = 247
MUSIC_PLAYING = 2

DOSE_UNITS = {"nsv": 0.001, "usv": 1.0, "\u00b5sv": 1.0, "msv": 1000.0, "sv": 1e6,
              "nr": 1e-5, "ur": 0.01, "\u00b5r": 0.01, "mr": 10.0, "r": 10000.0}
DOSE_RE = re.compile(r"([\d]+(?:[.,]\d+)?)\s*(nSv|uSv|\u00b5Sv|mSv|Sv|nR|uR|\u00b5R|mR|R)\s*/\s*h", re.I)
RATE_RE = re.compile(r"([\d]+(?:[.,]\d+)?)\s*(CPM|CPS)\b", re.I)


# ---------------------------------------------------------------- AES-128-CBC
def _make_sbox() -> list[int]:
    p = q = 1
    box = [0] * 256
    while True:
        p = (p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q
        for s in (1, 2, 3, 4):
            x ^= ((q << s) | (q >> (8 - s))) & 0xFF
        box[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    box[0] = 0x63
    return box


SBOX = _make_sbox()
INV_SBOX = [0] * 256
for _i, _v in enumerate(SBOX):
    INV_SBOX[_v] = _i
RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _xt(a: int) -> int:
    a <<= 1
    return (a ^ 0x1B) & 0xFF if a & 0x100 else a


def _expand(key: bytes) -> bytes:
    w = list(key)
    for i in range(4, 44):
        t = w[(i - 1) * 4:i * 4]
        if i % 4 == 0:
            t = [SBOX[t[1]] ^ RCON[i // 4 - 1], SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]]
        w += [w[(i - 4) * 4 + j] ^ t[j] for j in range(4)]
    return bytes(w)


def _ark(s: list[int], k: bytes, r: int) -> list[int]:
    return [s[i] ^ k[r * 16 + i] for i in range(16)]


def _shift(s: list[int]) -> list[int]:
    return [s[4 * ((c + r) % 4) + r] for c in range(4) for r in range(4)]


def _inv_shift(s: list[int]) -> list[int]:
    return [s[4 * ((c - r) % 4) + r] for c in range(4) for r in range(4)]


def _mix(s: list[int]) -> list[int]:
    out = []
    for c in range(4):
        a = s[c * 4:c * 4 + 4]
        t = a[0] ^ a[1] ^ a[2] ^ a[3]
        out += [a[0] ^ t ^ _xt(a[0] ^ a[1]), a[1] ^ t ^ _xt(a[1] ^ a[2]),
                a[2] ^ t ^ _xt(a[2] ^ a[3]), a[3] ^ t ^ _xt(a[3] ^ a[0])]
    return out


def _inv_mix(s: list[int]) -> list[int]:
    out = []
    for c in range(4):
        a = s[c * 4:c * 4 + 4]
        x2 = [_xt(v) for v in a]
        x4 = [_xt(v) for v in x2]
        x8 = [_xt(v) for v in x4]
        out += [
            x8[0] ^ x4[0] ^ x2[0] ^ x8[1] ^ x2[1] ^ a[1] ^ x8[2] ^ x4[2] ^ a[2] ^ x8[3] ^ a[3],
            x8[0] ^ a[0] ^ x8[1] ^ x4[1] ^ x2[1] ^ x8[2] ^ x2[2] ^ a[2] ^ x8[3] ^ x4[3] ^ a[3],
            x8[0] ^ x4[0] ^ a[0] ^ x8[1] ^ a[1] ^ x8[2] ^ x4[2] ^ x2[2] ^ x8[3] ^ x2[3] ^ a[3],
            x8[0] ^ x2[0] ^ a[0] ^ x8[1] ^ x4[1] ^ a[1] ^ x8[2] ^ a[2] ^ x8[3] ^ x4[3] ^ x2[3],
        ]
    return out


def _enc_block(block: bytes, rk: bytes) -> bytes:
    s = _ark(list(block), rk, 0)
    for r in range(1, 11):
        s = [SBOX[x] for x in _shift(s)]
        if r != 10:
            s = _mix(s)
        s = _ark(s, rk, r)
    return bytes(s)


def _dec_block(block: bytes, rk: bytes) -> bytes:
    s = _ark(list(block), rk, 10)
    s = [INV_SBOX[x] for x in _inv_shift(s)]
    for r in range(9, 0, -1):
        s = _ark(s, rk, r)
        s = _inv_mix(s)
        s = [INV_SBOX[x] for x in _inv_shift(s)]
    return bytes(_ark(s, rk, 0))


IV = bytes([0x50, 0x51, 0x52, 0x53, 0x54, 0x55, 0x56, 0x57,
            0x60, 0x61, 0x62, 0x63, 0x64, 0x65, 0x66, 0x5A])


def aes_cbc(data: bytes, key: bytes, encrypt: bool, iv: bytes = IV) -> bytes:
    rk = _expand(key)
    out = bytearray()
    prev = iv
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]
        if encrypt:
            prev = _enc_block(bytes(a ^ b for a, b in zip(blk, prev)), rk)
            out += prev
        else:
            plain = _dec_block(blk, rk)
            out += bytes(a ^ b for a, b in zip(plain, prev))
            prev = blk
    return bytes(out)


def pad(data: bytes) -> bytes:
    n = 16 - len(data) % 16
    return data + bytes([n]) * n


def unpad(data: bytes) -> bytes:
    n = data[-1]
    if not 1 <= n <= 16 or data[-n:] != bytes([n]) * n:
        raise ValueError("bad padding")
    return data[:-n]


# ---------------------------------------------------------------- framing
class Op:
    TIME = (0xFFFF, 0x8004)
    PAIR_REQ = (0xFFFF, 0x8047)
    PAIR_REPLY = (0xFFFF, 0x0048)
    PHONE_NAME = (0xFFFF, 0x8049)
    WATCH_MAC = (0xFFFF, 0x0049)
    NONCE_REQ = (0xFFFF, 0x804B)
    NONCE_REPLY = (0xFFFF, 0x004C)
    CONFIRM_REQ = (0xFFFF, 0x804D)
    CONFIRM_REPLY = (0xFFFF, 0x0004)
    AUTH_FAILED = (0xFFFF, 0xA061)
    NOTIFY = (0x0065, 0x0001)
    FIND = (0x005D, 0x0001)
    MUSIC = (0xFFFF, 0x905C)
    BUTTON = (0xFFFF, 0xA05D)
    CONTACTS = (0x00D5, 0x0001)
    WEATHER = (0xFFFF, 0x906B)


HEADER = 11


def capacity(mtu: int, encrypted: bool) -> int:
    max_write = mtu - 3
    return ((max_write - HEADER) // 16) * 16 - 5 if encrypted else max_write - HEADER - 6


def encode(op, payload: bytes, key: bytes | None, mtu: int = MTU) -> list[bytes]:
    cap = max(1, capacity(mtu, key is not None))
    pieces = [payload[i:i + cap] for i in range(0, len(payload), cap)] or [b""]
    frames = []
    for idx, piece in enumerate(pieces, 1):
        body = piece + struct.pack("<I", zlib.crc32(piece))
        wire = aes_cbc(pad(body), key, True) if key else body
        frames.append(
            struct.pack(">BHHHHH", 0xF5, len(wire), op[0], len(pieces), idx, op[1]) + wire
        )
    return frames


def decode(wire: bytes, key: bytes | None) -> bytes:
    plain = unpad(aes_cbc(wire, key, False)) if key else wire
    body, crc = plain[:-4], struct.unpack("<I", plain[-4:])[0]
    if zlib.crc32(body) != crc:
        raise ValueError("crc mismatch")
    return body


def sha256(*parts: bytes) -> bytes:
    import hashlib
    h = hashlib.sha256()
    for p in parts:
        h.update(p)
    return h.digest()


def sign(rnd: bytes, secret: bytes) -> bytes:
    return sha256(rnd, secret)


def auth_key(rnd1: bytes, rnd2: bytes, secret: bytes) -> bytes:
    return sha256(rnd1, rnd2, secret)[:16]


def session_key(nonce: bytes, ak: bytes) -> bytes:
    return sha256(nonce, ak)[:16]


# ---------------------------------------------------------------- payloads
def fixed(text: str, size: int) -> bytes:
    raw = text.encode()
    return raw[:size].ljust(size, b"\x00")


def p_time(epoch: int, offset_s: int) -> bytes:
    return struct.pack(">Ii", epoch & 0xFFFFFFFF, offset_s * 1000)


def p_notification(title: str, body: str, icon: int = 0xFF, when: int | None = None) -> bytes:
    t = title.encode()[:20]
    b = body.encode()[:128]
    stamp = (when if when is not None else int(time.time())) & 0xFFFFFFFF
    return bytes([icon, 0]) + struct.pack(">I", stamp) + bytes([len(t)]) + t + b


def p_music(track: str, artist: str, state: int = MUSIC_PLAYING) -> bytes:
    return bytes([state, 8, 16]) + fixed(track, 64) + fixed(artist, 64)


def p_weather(city: str, temp_c: int = 20) -> bytes:
    def t(c: int) -> int:
        return (c + 100) & 0xFF
    day = bytes([1, t(temp_c), t(temp_c - 3), t(temp_c + 3)]) + bytes(5)
    out = bytearray(199)
    for d in range(7):
        out[d * 9:(d + 1) * 9] = day
    for h in range(24):
        out[63 + h * 2] = 1
        out[64 + h * 2] = t(temp_c)
    out[111:143] = fixed(city, 32)
    return bytes(out)


def p_contacts(rows) -> bytes:
    out = bytearray(57 * min(len(rows), 20))
    for i, (name, detail) in enumerate(rows[:20]):
        out[i * 57:i * 57 + 32] = fixed(name, 32)
        out[i * 57 + 32:i * 57 + 57] = fixed(detail, 25)
    return bytes(out)


def parse_notification(body: bytes) -> tuple[str, str]:
    tlen = body[6]
    return body[7:7 + tlen].decode(), body[7 + tlen:].decode()


def parse_music(body: bytes) -> tuple[str, str]:
    return body[3:67].rstrip(b"\x00").decode(), body[67:131].rstrip(b"\x00").decode()


def parse_weather_city(body: bytes) -> str:
    return body[111:143].rstrip(b"\x00").decode()


# ---------------------------------------------------------------- reading
@dataclass
class Reading:
    dose: float
    cpm: float
    at: float


def parse(text: str) -> Reading | None:
    d = DOSE_RE.search(text)
    if not d:
        return None
    dose = float(d.group(1).replace(",", ".")) * DOSE_UNITS[d.group(2).lower()]
    cpm = 0.0
    r = RATE_RE.search(text)
    if r:
        cpm = float(r.group(1).replace(",", "."))
        if r.group(2).upper() == "CPS":
            cpm *= 60
    return Reading(dose, cpm, 0.0)


class Integrator:
    """Trapezoidal dose integral. Never rate * elapsed."""

    def __init__(self, max_gap_s: float = MAX_GAP_S):
        self.prev: Reading | None = None
        self.session = 0.0
        self.event = 0.0
        self.max_gap_s = max_gap_s

    def add(self, r: Reading) -> float:
        p, self.prev = self.prev, r
        if p is None:
            return 0.0
        dt = max(0.0, min(r.at - p.at, self.max_gap_s))
        inc = (p.dose + r.dose) / 2.0 * (dt / 3600.0)
        self.session += inc
        self.event += inc
        return inc

    def start_event(self) -> None:
        self.event = 0.0

    def pause(self) -> None:
        """Break the integral: the next sample starts a fresh segment."""
        self.prev = None


@dataclass
class Cfg:
    rate: float = 0.50
    dose: float = 20.0
    dwell_s: float = 3.0
    clear_s: float = 20.0
    hysteresis: float = 0.15
    latching: bool = True
    idle_s: float = 30.0
    active_s: float = 2.0
    alarm_s: float = 1.0
    active_button: int = 1
    ack_button: int = 2


class Alarm:
    def __init__(self, cfg: Cfg):
        self.cfg = cfg
        self.state = "normal"
        self.started = 0.0
        self.above = None
        self.below = None

    def update(self, r: Reading, session: float) -> str | None:
        over = r.dose >= self.cfg.rate or session >= self.cfg.dose
        if self.state == "normal":
            if not over:
                self.above = None
                return None
            self.above = r.at if self.above is None else self.above
            if r.at - self.above >= self.cfg.dwell_s:
                self.state, self.started = "alarm", r.at
                return "trigger"
            return None
        if r.dose < self.cfg.rate * (1 - self.cfg.hysteresis):
            self.below = r.at if self.below is None else self.below
            if r.at - self.below >= self.cfg.clear_s and not self.cfg.latching:
                self.state, self.below = "normal", None
                return "clear"
        else:
            self.below = None
        return None

    def ack(self) -> None:
        self.state, self.above, self.below = "normal", None, None

    def pause(self) -> None:
        """Drop dwell/clear timers so they never span a NO DATA gap."""
        self.above, self.below = None, None

    def elapsed(self, now: float) -> str:
        s = int(max(0.0, now - self.started))
        return f"{s // 60:02d}:{s % 60:02d}"


# ---------------------------------------------------------------- clocks
class RealClock:
    def now(self) -> float:
        return time.monotonic()

    async def sleep(self, s: float) -> None:
        await asyncio.sleep(s)


class VirtualClock:
    def __init__(self) -> None:
        self.t = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s

    def advance(self, s: float) -> None:
        self.t += s


# ---------------------------------------------------------------- transport
class SimWatch:
    """In-process watch: same framing, crypto and handshake as the real thing."""

    def __init__(self, secret: bytes | None = None):
        self.secret = secret or bytes(range(32))
        self.key: bytes | None = None
        self.ak: bytes | None = None
        self.on_button = None
        self.on_state = None
        self.events: list[tuple] = []
        self.frames = 0
        self._partial: dict[tuple, list[bytes]] = {}
        self._pending_pair = bytes(range(16, 32))

    async def connect(self) -> bool:
        return True

    async def disconnect(self) -> None:
        pass

    async def shell(self, cmd: str) -> str:
        if cmd == "GETSECRET":
            return f"GETSECRET:{self.secret.hex().upper()}\r\nOK"
        return "ERROR"

    async def pair(self) -> None:
        rnd1 = bytes(range(16))
        self._pending_pair = bytes(range(16, 32))
        await self._receive(encode(Op.PAIR_REQ, rnd1 + sign(rnd1, self.secret), None)[0])
        await self.send(Op.PHONE_NAME, b"\xa5test")
        await self.send(Op.NONCE_REQ, b"\xa5")
        await self.send(Op.CONFIRM_REQ, b"\xa5")

    async def _emit(self, op, payload: bytes, plain: bool = False) -> None:
        for frame in encode(op, payload, None if plain else self.key):
            await self._receive(frame)

    async def send(self, op, payload: bytes) -> None:
        for frame in encode(op, payload, self.key):
            await self._receive(frame)

    async def _receive(self, frame: bytes) -> None:
        self.frames += 1
        _, _, a, count, idx, b = struct.unpack(">BHHHHH", frame[:HEADER])
        op = (a, b)
        piece = decode(frame[HEADER:], None if op == Op.PAIR_REPLY else self.key)
        if count > 1:
            buf = self._partial.setdefault(op, [])
            if idx == 1:
                buf.clear()
            buf.append(piece)
            if idx != count:
                return
            piece = b"".join(buf)
            self._partial.pop(op, None)
        await self._handle(op, piece)

    async def _handle(self, op, payload: bytes) -> None:
        if op == Op.PAIR_REQ:
            rnd1 = payload[:16]
            if payload[16:48] != sign(rnd1, self.secret):
                return await self._emit(Op.AUTH_FAILED, b"", plain=True)
            rnd2 = self._pending_pair
            self.ak = auth_key(rnd1, rnd2, self.secret)
            self.key = self.ak
            return await self._emit(Op.PAIR_REPLY, rnd2 + sign(rnd2, self.secret), plain=True)
        if op == Op.PHONE_NAME:
            return
        if op == Op.WATCH_MAC:
            return await self._emit(Op.WATCH_MAC, b"\x11" * 6)
        if op == Op.NONCE_REQ:
            self.key = session_key(b"\x33" * 16, self.ak)
            return await self._emit(Op.NONCE_REPLY, b"\x33" * 16)
        if op == Op.CONFIRM_REQ:
            return await self._emit(Op.CONFIRM_REPLY, b"\xa5")
        if op == Op.MUSIC:
            self.events.append(("music", *parse_music(payload)))
        elif op == Op.NOTIFY:
            self.events.append(("notify", *parse_notification(payload)))
        elif op == Op.FIND:
            self.events.append(("buzz",))
        elif op == Op.WEATHER:
            self.events.append(("weather", parse_weather_city(payload)))
        elif op == Op.CONTACTS:
            self.events.append(("log", len(payload) // 57))

    async def press(self, code: int) -> None:
        if self.on_button:
            self.on_button(code)

    def music(self) -> list[tuple]:
        return [e for e in self.events if e[0] == "music"]

    def buzzes(self) -> int:
        return sum(1 for e in self.events if e[0] == "buzz")


class BleTransport:
    """Real watch. Needs `pip install bleak`."""

    CMD_WRITE = "0000fff2-0000-1000-8000-00805f9b34fb"
    CMD_NOTIFY = "0000fff1-0000-1000-8000-00805f9b34fb"
    SHELL_WRITE = "77d4ff01-2fe2-2334-0d35-9ccd078f529c"
    SHELL_NOTIFY = "77d4ff02-2fe2-2334-0d35-9ccd078f529c"

    def __init__(self) -> None:
        self.client = None
        self.key: bytes | None = None
        self.ak: bytes | None = None
        self.mtu = MTU
        self.on_button = None
        self.on_state = None
        self._buf = b""
        self._partial: dict[tuple, list[bytes]] = {}
        self._waiters: dict[tuple, asyncio.Future] = {}
        self._shell_buf = ""
        self._shell_waiter: asyncio.Future | None = None

    async def connect(self) -> bool:
        from bleak import BleakClient, BleakScanner

        def match(dev, _ad):
            return (dev.name or "").startswith("CMF Watch")

        dev = await BleakScanner.find_device_by_filter(match, timeout=45)
        if dev is None:
            return False
        self.client = BleakClient(
            dev, disconnected_callback=lambda _c: self.on_state and self.on_state("disconnected")
        )
        await self.client.connect()
        await self.client.start_notify(self.CMD_NOTIFY, self._on_cmd)
        try:
            await self.client.start_notify(self.SHELL_NOTIFY, self._on_shell)
        except Exception:
            pass
        return True

    async def disconnect(self) -> None:
        if self.client:
            await self.client.disconnect()

    async def shell(self, cmd: str) -> str:
        loop = asyncio.get_running_loop()
        self._shell_waiter = loop.create_future()
        await self.client.write_gatt_char(self.SHELL_WRITE, f"AT {cmd}\r\n".encode(), response=True)
        return await asyncio.wait_for(self._shell_waiter, 6)

    async def pair(self) -> None:
        secret = bytes.fromhex(
            re.search(r"GETSECRET:([0-9A-Fa-f]{32})", await self.shell("GETSECRET")).group(1)
        )
        rnd1 = os.urandom(16)
        reply = await self.request(Op.PAIR_REQ, rnd1 + sign(rnd1, secret), Op.PAIR_REPLY,
                                   plain=True, timeout=10)
        rnd2 = reply[:16]
        if reply[16:48] != sign(rnd2, secret):
            raise RuntimeError("bad watch signature")
        self.ak = auth_key(rnd1, rnd2, secret)
        self.key = self.ak
        if self.on_state:
            self.on_state("accept on watch")
        await self.request(Op.PHONE_NAME, b"\xa5CMF Watch 3 Pro", Op.WATCH_MAC, timeout=60)
        nonce = await self.request(Op.NONCE_REQ, b"\xa5", Op.NONCE_REPLY)
        self.key = session_key(nonce, self.ak)
        await self.request(Op.CONFIRM_REQ, b"\xa5", Op.CONFIRM_REPLY)
        await self.send(Op.TIME, p_time(int(time.time()), 0))
        if self.on_state:
            self.on_state("connected")

    async def request(self, op, payload, reply_op, plain=False, timeout=8) -> bytes:
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._waiters[reply_op] = fut
        saved = self.key
        if plain:
            self.key = None
        await self.send(op, payload)
        self.key = saved
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._waiters.pop(reply_op, None)

    async def send(self, op, payload: bytes) -> None:
        for frame in encode(op, payload, self.key, self.mtu):
            await self.client.write_gatt_char(self.CMD_WRITE, frame, response=True)

    def _on_shell(self, _c, data: bytearray) -> None:
        self._shell_buf += data.decode(errors="ignore")
        if self._shell_buf.rstrip().endswith("OK") or "ERROR" in self._shell_buf:
            if self._shell_waiter and not self._shell_waiter.done():
                self._shell_waiter.set_result(self._shell_buf.strip())
            self._shell_buf = ""

    def _on_cmd(self, _c, data: bytearray) -> None:
        self._buf += bytes(data)
        while len(self._buf) >= HEADER:
            if self._buf[0] != 0xF5:
                self._buf = self._buf[1:]
                continue
            _, length, a, count, idx, b = struct.unpack(">BHHHHH", self._buf[:HEADER])
            if len(self._buf) < HEADER + length:
                return
            op, wire = (a, b), self._buf[HEADER:HEADER + length]
            self._buf = self._buf[HEADER + length:]
            try:
                piece = decode(wire, None if op == Op.PAIR_REPLY else self.key)
            except Exception:
                continue
            if count > 1:
                buf = self._partial.setdefault(op, [])
                if idx == 1:
                    buf.clear()
                buf.append(piece)
                if idx != count:
                    continue
                piece = b"".join(buf)
                self._partial.pop(op, None)
            self._deliver(op, piece)

    def _deliver(self, op, payload: bytes) -> None:
        fut = self._waiters.get(op)
        if fut and not fut.done():
            fut.set_result(payload)
        if op == Op.BUTTON and payload and self.on_button:
            self.on_button(payload[0])


# ---------------------------------------------------------------- sources
class ScriptSource:
    """Yields scripted readings. With a clock, delays ride the clock, not wall time."""

    def __init__(self, steps: list[tuple[float, str | None]], clock=None):
        self.steps = list(steps)
        self.clock = clock
        self.i = 0
        self.done = False

    async def poll(self) -> str | None:
        if self.i >= len(self.steps):
            self.done = True
            return None
        delay, text = self.steps[self.i]
        self.i += 1
        if delay:
            if self.clock:
                await self.clock.sleep(delay)
            else:
                await asyncio.sleep(delay)
        return text


class AdbSource:
    done = False

    async def poll(self) -> str | None:
        try:
            out = await asyncio.to_thread(
                subprocess.run,
                ["adb", "shell", "dumpsys", "notification", "--noredact"],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        for line in out.stdout.splitlines():
            if PKG in line or DOSE_RE.search(line):
                line = line.strip()
                if DOSE_RE.search(line):
                    return line
        return None

    async def lines(self) -> list[str]:
        """Every notification line that looks like a reading (for `scan`)."""
        try:
            out = await asyncio.to_thread(
                subprocess.run,
                ["adb", "shell", "dumpsys", "notification", "--noredact"],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        return [ln.strip() for ln in out.stdout.splitlines() if DOSE_RE.search(ln)]


DEMO: list[tuple[float, str]] = (
    [(0.0, "RadiaCode: 0.12 \u00b5Sv/h, 14 CPM")]
    + [(30.0, "RadiaCode: 0.12 \u00b5Sv/h, 14 CPM")] * 2
    + [(30.0, "RadiaCode: 0.31 \u00b5Sv/h, 35 CPM")]
    + [(1.0, "RadiaCode: 0.85 \u00b5Sv/h, 96 CPM")]
    + [(1.0, "RadiaCode: 1.24 \u00b5Sv/h, 141 CPM")] * 8
    + [(1.0, "RadiaCode: 1.10 \u00b5Sv/h, 125 CPM")] * 5
    + [(1.0, "RadiaCode: 0.28 \u00b5Sv/h, 32 CPM")]
    + [(1.0, "RadiaCode: 0.14 \u00b5Sv/h, 16 CPM")] * 4
    + [(30.0, "RadiaCode: 0.13 \u00b5Sv/h, 15 CPM")]
)


# ---------------------------------------------------------------- bridge
class Bridge:
    def __init__(self, cfg: Cfg, clock, watch, verbose: bool = True):
        self.cfg, self.clock, self.watch = cfg, clock, watch
        self.integ, self.alarm = Integrator(), Alarm(cfg)
        self.active = False
        self.last_push: tuple[str, str] | None = None
        self.verbose = verbose
        self.last_at: float | None = None

    def on_button(self, code: int) -> None:
        if code == self.cfg.ack_button and self.alarm.state == "alarm":
            self.alarm.ack()
            self.last_push = None
            self.say("acknowledged")
        elif code == self.cfg.active_button:
            self.active = not self.active
            self.say(f"active mode {'on' if self.active else 'off'}")

    def say(self, msg: str) -> None:
        if self.verbose:
            print(f"[{self.clock.now():9.1f}] {msg}")

    async def push(self, track: str, artist: str) -> None:
        if self.last_push == (track, artist):
            return
        self.last_push = (track, artist)
        await self.watch.send(Op.MUSIC, p_music(track, artist))
        self.say(f"music: {track} | {artist}")

    async def tick(self, text: str | None) -> None:
        now = self.clock.now()
        r = parse(text) if text else None
        if r is None:
            self.integ.pause()
            self.alarm.pause()
            await self.push("NO DATA", "waiting for RadiaCode")
            return

        if self.last_at is not None and now - self.last_at > STALE_S:
            self.say(f"gap {now - self.last_at:.0f}s, integral clamped")
        self.last_at = now
        r.at = now
        self.integ.add(r)

        event = self.alarm.update(r, self.integ.session)
        if event == "trigger":
            self.integ.start_event()
            body = f"{r.dose:.2f} uSv/h over {self.cfg.rate:.2f}"
            await self.watch.send(Op.NOTIFY, p_notification("RADIATION ALARM", body))
            await self.watch.send(Op.FIND, b"\x01")
            self.say(f"ALARM {body}")
        elif event == "clear":
            await self.watch.send(Op.NOTIFY, p_notification(
                "Radiation normal", f"{self.integ.event:.2f} uSv in event"))

        if self.alarm.state == "alarm":
            await self.push(f"{r.dose:.2f} uSv/h",
                            f"{self.alarm.elapsed(now)} +{self.integ.event:.2f} uSv")
        else:
            await self.push(f"{r.dose:.2f} uSv/h",
                            f"{r.cpm:.0f} CPM  D {self.integ.session:.3f} uSv")

    def interval(self) -> float:
        if self.alarm.state == "alarm":
            return self.cfg.alarm_s
        return self.cfg.active_s if self.active else self.cfg.idle_s

    async def run(self, source) -> None:
        while True:
            text = await source.poll()
            if text is None and getattr(source, "done", False):
                return
            await self.tick(text)
            await self.clock.sleep(self.interval())


# ---------------------------------------------------------------- tests
FIXTURES = [
    "RadiaCode: 0.12 \u00b5Sv/h, 14 CPM",
    "RadiaCode: 0,12 \u00b5Sv/h, 14 CPM",
    "RadiaCode: 1.85 \u00b5Sv/h, 210 CPM",
    "RadiaCode: 12.4 \u00b5R/h, 8 CPM",
    "RadiaCode: 0.0004 mSv/h, 5 CPM",
    "RadiaCode: 22.5 CPS, 0.31 \u00b5Sv/h",
]


class TestAes(unittest.TestCase):
    def test_fips197_block(self):
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        pt = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(_enc_block(pt, _expand(key)).hex(),
                         "69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual(_dec_block(bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a"),
                                    _expand(key)), pt)

    def test_cbc_vector(self):
        key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
        iv = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        pt = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
        ct = aes_cbc(pt, key, True, iv)
        self.assertEqual(ct.hex(), "7649abac8119b246cee98e9b12e9197d")
        self.assertEqual(aes_cbc(ct, key, False, iv), pt)

    def test_inv_mix_roundtrip(self):
        state = list(bytes.fromhex("2b7e1516" + "00" * 12))
        self.assertEqual(_inv_mix(_mix(state)), state)


class TestFrame(unittest.TestCase):
    KEY = bytes(range(16))

    def test_roundtrip_single(self):
        frames = encode(Op.MUSIC, p_music("0.12", "14 CPM"), self.KEY)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0][0], 0xF5)
        self.assertEqual(decode(frames[0][HEADER:], self.KEY), p_music("0.12", "14 CPM"))

    def test_chunking_small_mtu(self):
        payload = p_contacts([(f"n{i}", "d") for i in range(20)])
        frames = encode(Op.CONTACTS, payload, self.KEY, mtu=23)
        self.assertGreater(len(frames), 5)
        joined = b"".join(decode(f[HEADER:], self.KEY) for f in frames)
        self.assertEqual(joined, payload)
        for i, f in enumerate(frames, 1):
            self.assertEqual(struct.unpack(">H", f[5:7])[0], len(frames))
            self.assertEqual(struct.unpack(">H", f[7:9])[0], i)

    def test_header_layout(self):
        frame = encode(Op.MUSIC, b"abc", None)[0]
        magic, length, a, count, idx, b = struct.unpack(">BHHHHH", frame[:HEADER])
        self.assertEqual((magic, a, count, idx, b), (0xF5, Op.MUSIC[0], 1, 1, Op.MUSIC[1]))
        self.assertEqual(length, len(frame) - HEADER)

    def test_plain_has_no_padding(self):
        frames = encode(Op.PAIR_REQ, b"x" * 8, None)
        self.assertEqual(len(frames[0]), HEADER + 8 + 4)

    def test_crc_rejects_tamper(self):
        frame = bytearray(encode(Op.NOTIFY, p_notification("a", "b"), self.KEY)[0])
        frame[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            decode(bytes(frame[HEADER:]), self.KEY)

    def test_padding_boundary(self):
        self.assertEqual(len(pad(b"x" * 16)), 32)
        self.assertEqual(unpad(pad(b"x" * 16)), b"x" * 16)


class TestPayloads(unittest.TestCase):
    def test_notification_layout(self):
        body = p_notification("RADIATION ALARM", "0.85 uSv/h over 0.50", when=7)
        self.assertEqual(body[:2], b"\xff\x00")
        self.assertEqual(struct.unpack(">I", body[2:6])[0], 7)
        self.assertEqual(body[6], 15)
        self.assertEqual(parse_notification(body), ("RADIATION ALARM", "0.85 uSv/h over 0.50"))
        self.assertLessEqual(len(body), 2 + 4 + 1 + 20 + 128)

    def test_notification_truncates(self):
        body = p_notification("t" * 40, "b" * 400)
        self.assertEqual(body[6], 20)
        self.assertEqual(len(body), 2 + 4 + 1 + 20 + 128)

    def test_music_fixed_fields(self):
        body = p_music("0.12 \u00b5Sv/h", "14 CPM  D 0.043")
        self.assertEqual(len(body), 131)
        self.assertEqual(body[:3], bytes([2, 8, 16]))
        self.assertEqual(parse_music(body), ("0.12 \u00b5Sv/h", "14 CPM  D 0.043"))
        self.assertEqual(len(p_music("x" * 300, "y" * 300)), 131)

    def test_weather_city_slot(self):
        body = p_weather("0.12 uSv/h")
        self.assertEqual(len(body), 199)
        self.assertEqual(parse_weather_city(body), "0.12 uSv/h")

    def test_contacts_grid(self):
        self.assertEqual(len(p_contacts([("a", "b")])), 57)
        self.assertEqual(len(p_contacts([("a", "b")] * 30)), 57 * 20)


class TestParser(unittest.TestCase):
    def test_fixtures(self):
        for line in FIXTURES:
            self.assertIsNotNone(parse(line), line)

    def test_units(self):
        self.assertAlmostEqual(parse("1 mSv/h").dose, 1000.0)
        self.assertAlmostEqual(parse("10 \u00b5R/h").dose, 0.1)
        self.assertAlmostEqual(parse("1 R/h").dose, 10000.0)

    def test_cps_to_cpm(self):
        self.assertAlmostEqual(parse("22.5 CPS, 0.31 uSv/h").cpm, 1350.0)
        self.assertAlmostEqual(parse("0.12 uSv/h, 14 CPM").cpm, 14.0)

    def test_comma_locale(self):
        self.assertAlmostEqual(parse("0,12 \u00b5Sv/h").dose, 0.12)

    def test_rejects_garbage(self):
        self.assertIsNone(parse("\u2014 no data \u2014"))
        self.assertIsNone(parse("RadiaCode connected"))

    def test_missing_cpm_is_zero(self):
        self.assertEqual(parse("0.4 uSv/h").cpm, 0.0)


def _r(dose: float, at: float, cpm: float = 0.0) -> Reading:
    return Reading(dose, cpm, at)


class TestIntegrator(unittest.TestCase):
    def test_first_sample_adds_nothing(self):
        self.assertEqual(Integrator().add(_r(1.0, 0.0)), 0.0)

    def test_trapezoid_value(self):
        i = Integrator()
        i.add(_r(1.0, 0.0))
        inc = i.add(_r(3.0, 10.0))
        self.assertAlmostEqual(inc, 2.0 * 10 / 3600)
        self.assertAlmostEqual(i.session, inc)
        self.assertAlmostEqual(i.event, inc)

    def test_beats_rate_times_elapsed(self):
        i = Integrator()
        i.add(_r(0.1, 0.0))
        inc = i.add(_r(10.0, 60.0))
        naive = 10.0 * 60 / 3600
        self.assertAlmostEqual(inc, 5.05 * 60 / 3600)
        self.assertLess(inc, naive / 2 + 0.001)

    def test_gap_clamped(self):
        i = Integrator()
        i.add(_r(1.0, 0.0))
        self.assertAlmostEqual(i.add(_r(1.0, 600.0)), 1.0 * 90 / 3600)

    def test_backwards_timestamp(self):
        i = Integrator()
        i.add(_r(1.0, 100.0))
        self.assertEqual(i.add(_r(1.0, 40.0)), 0.0)

    def test_event_resets(self):
        i = Integrator()
        i.add(_r(1.0, 0.0))
        i.add(_r(1.0, 10.0))
        i.start_event()
        self.assertEqual(i.event, 0.0)
        self.assertGreater(i.session, 0.0)

    def test_pause_adds_no_dose_across_gap(self):
        i = Integrator()
        i.add(_r(1.0, 0.0))
        i.pause()
        self.assertEqual(i.add(_r(1.0, 10.0)), 0.0)
        self.assertEqual(i.session, 0.0)
        self.assertGreater(i.add(_r(1.0, 20.0)), 0.0)


class TestAlarm(unittest.TestCase):
    def setUp(self):
        self.a = Alarm(Cfg(latching=True))

    def test_single_spike_does_not_trip(self):
        self.assertIsNone(self.a.update(_r(1.0, 0.0), 0.0))
        self.assertIsNone(self.a.update(_r(1.0, 1.0), 0.0))
        self.assertEqual(self.a.state, "normal")

    def test_dwell_then_trigger(self):
        self.assertIsNone(self.a.update(_r(1.0, 0.0), 0.0))
        self.assertEqual(self.a.update(_r(1.0, 3.0), 0.0), "trigger")
        self.assertEqual(self.a.state, "alarm")

    def test_dose_trip(self):
        a = Alarm(Cfg())
        a.update(_r(0.01, 0.0), 25.0)
        self.assertEqual(a.update(_r(0.01, 3.0), 25.0), "trigger")

    def test_dwell_does_not_span_no_data_gap(self):
        self.assertIsNone(self.a.update(_r(1.0, 0.0), 0.0))
        self.a.pause()
        self.assertIsNone(self.a.update(_r(1.0, 60.0), 0.0))
        self.assertEqual(self.a.state, "normal")
        self.assertEqual(self.a.update(_r(1.0, 63.0), 0.0), "trigger")

    def test_hysteresis_blocks_clear(self):
        self.a.update(_r(1.0, 0.0), 0.0)
        self.a.update(_r(1.0, 3.0), 0.0)
        self.assertIsNone(self.a.update(_r(0.46, 40.0), 0.0))

    def test_latching_stays(self):
        self.a.update(_r(1.0, 0.0), 0.0)
        self.a.update(_r(1.0, 3.0), 0.0)
        self.assertIsNone(self.a.update(_r(0.1, 40.0), 0.0))
        self.assertIsNone(self.a.update(_r(0.1, 200.0), 0.0))
        self.assertEqual(self.a.state, "alarm")

    def test_non_latching_clears(self):
        a = Alarm(Cfg(latching=False))
        a.update(_r(1.0, 0.0), 0.0)
        a.update(_r(1.0, 3.0), 0.0)
        self.assertIsNone(a.update(_r(0.1, 10.0), 0.0))
        self.assertEqual(a.update(_r(0.1, 30.0), 0.0), "clear")
        self.assertEqual(a.state, "normal")

    def test_ack(self):
        self.a.update(_r(1.0, 0.0), 0.0)
        self.a.update(_r(1.0, 3.0), 0.0)
        self.a.ack()
        self.assertEqual(self.a.state, "normal")

    def test_elapsed_format(self):
        self.a.update(_r(1.0, 0.0), 0.0)
        self.a.update(_r(1.0, 3.0), 0.0)
        self.assertEqual(self.a.elapsed(3.0 + 125.0), "02:05")


class TestPipeline(unittest.IsolatedAsyncioTestCase):
    async def run_script(self, steps):
        watch, clock = SimWatch(), VirtualClock()
        bridge = Bridge(Cfg(), clock, watch, verbose=False)
        watch.on_button = bridge.on_button
        source = ScriptSource(steps, clock)
        while True:
            text = await source.poll()
            if text is None and source.done:
                break
            await bridge.tick(text)
            await clock.sleep(bridge.interval())
        return watch, clock, bridge

    async def test_live_reading_reaches_watch(self):
        watch, _, _ = await self.run_script([(0.0, "RadiaCode: 0.12 uSv/h, 14 CPM")] * 2)
        self.assertEqual(watch.music()[0][1], "0.12 uSv/h")
        self.assertIn("14 CPM", watch.music()[0][2])

    async def test_dedupe_suppresses_identical_frames(self):
        watch, clock = SimWatch(), VirtualClock()
        bridge = Bridge(Cfg(), clock, watch, verbose=False)
        await bridge.push("0.12 uSv/h", "14 CPM")
        await bridge.push("0.12 uSv/h", "14 CPM")
        self.assertEqual(len(watch.music()), 1)

    async def test_no_data_pauses(self):
        watch, _, bridge = await self.run_script(
            [(0.0, "0.12 uSv/h, 14 CPM"), (0.0, None), (0.0, None)])
        self.assertEqual(watch.music()[-1][1], "NO DATA")
        self.assertIsNone(bridge.integ.prev)

    async def test_no_data_gap_does_not_add_phantom_dose(self):
        steps = [(0.0, "1.00 uSv/h"), (0.0, None), (0.0, "1.00 uSv/h"), (0.0, "1.00 uSv/h")]
        _, _, bridge = await self.run_script(steps)
        # only the final two readings form a segment: 30 s at 1.00 uSv/h
        self.assertAlmostEqual(bridge.integ.session, 1.0 * 30 / 3600, places=9)

    async def test_idle_cadence(self):
        _, clock, _ = await self.run_script([(0.0, "0.12 uSv/h")] * 2)
        self.assertEqual(clock.sleeps, [30.0, 30.0])

    async def test_alarm_sequence(self):
        steps = [(0.0, "0.12 uSv/h")] + [(1.0, "1.20 uSv/h")] * 5
        watch, clock, _ = await self.run_script(steps)
        self.assertTrue(any(e[0] == "notify" for e in watch.events))
        self.assertGreaterEqual(watch.buzzes(), 1)
        self.assertIn(1.0, clock.sleeps)

    async def test_alarm_ack_returns_to_normal(self):
        steps = [(0.0, "0.12 uSv/h")] + [(1.0, "1.20 uSv/h")] * 5
        watch, _, bridge = await self.run_script(steps)
        self.assertEqual(bridge.alarm.state, "alarm")
        await watch.press(2)
        self.assertEqual(bridge.alarm.state, "normal")

    async def test_ack_while_normal_is_harmless(self):
        watch, _, bridge = await self.run_script([(0.0, "0.12 uSv/h")] * 2)
        await watch.press(2)
        self.assertEqual(bridge.alarm.state, "normal")

    async def test_custom_button_codes(self):
        watch, clock = SimWatch(), VirtualClock()
        bridge = Bridge(Cfg(active_button=7, ack_button=9), clock, watch, verbose=False)
        watch.on_button = bridge.on_button
        await watch.press(1)  # default code: ignored when remapped
        self.assertFalse(bridge.active)
        await watch.press(7)
        self.assertTrue(bridge.active)
        steps = [(0.0, "0.12 uSv/h")] + [(1.0, "1.20 uSv/h")] * 5
        watch2, _, bridge2 = await self.run_script(steps)
        self.assertEqual(bridge2.alarm.state, "alarm")
        bridge2.cfg.ack_button = 9
        await watch2.press(9)
        self.assertEqual(bridge2.alarm.state, "normal")

    async def test_event_dose_reported(self):
        steps = [(0.0, "0.12 uSv/h")] + [(1.0, "1.20 uSv/h")] * 6
        _, _, bridge = await self.run_script(steps)
        self.assertGreater(bridge.integ.event, 0.0)
        self.assertLess(bridge.integ.event, bridge.integ.session + 1e-9)


class TestSimWatch(unittest.IsolatedAsyncioTestCase):
    async def test_handshake_and_encrypted_push(self):
        watch = SimWatch()
        await watch.pair()
        self.assertIsNotNone(watch.ak)
        await watch.send(Op.MUSIC, p_music("t", "a"))
        self.assertEqual(watch.music()[0][1], "t")

    async def test_rejects_bad_signature(self):
        watch = SimWatch()
        watch.secret = b"\x00" * 32
        await watch._receive(encode(Op.PAIR_REQ, b"\x01" * 16 + b"\x02" * 32, None)[0])
        self.assertIsNone(watch.ak)


def cmd_test() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    print(f"\n{result.testsRun} tests, {len(result.failures)} failures, "
          f"{len(result.errors)} errors")
    return 0 if result.wasSuccessful() else 1


# ---------------------------------------------------------------- scaffold
ANDROID: dict[str, str] = {}

ANDROID["settings.gradle.kts"] = """pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }
dependencyResolutionManagement { repositories { google(); mavenCentral() } }
rootProject.name = "RadiaBridge"
include(":app")
"""

ANDROID["build.gradle.kts"] = """plugins {
    id("com.android.application") version "8.7.2" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.21" apply false
}
"""

ANDROID["gradle.properties"] = """org.gradle.jvmargs=-Xmx2g
android.useAndroidX=true
kotlin.code.style=official
"""

ANDROID["app/build.gradle.kts"] = """plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "dev.venice.radiabridge"
    compileSdk = 35
    defaultConfig {
        applicationId = "dev.venice.radiabridge"
        minSdk = 29
        targetSdk = 35
        versionCode = 1
        versionName = "0.1"
    }
    buildFeatures { compose = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.compose.material3:material3")
}
"""

ANDROID["app/src/main/AndroidManifest.xml"] = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">

    <uses-permission android:name="android.permission.BLUETOOTH_SCAN"
        android:usesPermissionFlags="neverForLocation" />
    <uses-permission android:name="android.permission.BLUETOOTH_CONNECT" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_CONNECTED_DEVICE" />
    <uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED" />

    <uses-feature android:name="android.hardware.bluetooth_le" android:required="true" />

    <application
        android:name=".RadiaBridgeApp"
        android:label="RadiaBridge"
        android:icon="@android:drawable/sym_def_app_icon"
        android:theme="@android:style/Theme.Material.NoActionBar">

        <activity android:name=".ui.MainActivity" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>

        <service
            android:name=".data.RadiaNotificationListener"
            android:exported="false"
            android:permission="android.permission.BIND_NOTIFICATION_LISTENER_SERVICE">
            <intent-filter>
                <action android:name="android.service.notification.NotificationListenerService" />
            </intent-filter>
        </service>

        <service
            android:name=".service.BridgeService"
            android:exported="false"
            android:foregroundServiceType="connectedDevice" />

        <receiver android:name=".service.BootReceiver" android:exported="false">
            <intent-filter>
                <action android:name="android.intent.action.BOOT_COMPLETED" />
            </intent-filter>
        </receiver>
    </application>
</manifest>
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/RadiaBridgeApp.kt"] = """package dev.venice.radiabridge

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager

class RadiaBridgeApp : Application() {
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "RadiaBridge", NotificationManager.IMPORTANCE_LOW)
        )
    }

    companion object { const val CHANNEL = "bridge" }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/data/RadiaReading.kt"] = """package dev.venice.radiabridge.data

import android.os.SystemClock

/** Normalised sample. `at` is elapsedRealtime - monotonic. */
data class RadiaReading(
    val doseUsvH: Double,
    val cpm: Double,
    val at: Long = SystemClock.elapsedRealtime(),
)
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/data/ReadingParser.kt"] = """package dev.venice.radiabridge.data

object ReadingParser {
    private val DOSE = Regex(
        \"\"\"([\\d]+(?:[.,]\\d+)?)\\s*(nSv|uSv|\\u00b5Sv|mSv|Sv|nR|uR|\\u00b5R|mR|R)\\s*/\\s*h\"\"\",
        RegexOption.IGNORE_CASE,
    )
    private val RATE = Regex(\"\"\"([\\d]+(?:[.,]\\d+)?)\\s*(CPM|CPS)\\b\"\"\", RegexOption.IGNORE_CASE)

    /** uSv/h per unit. 1 uR/h = 0.01 uSv/h. */
    private val DOSE_FACTOR = mapOf(
        "nsv" to 0.001, "usv" to 1.0, "\\u00b5sv" to 1.0, "msv" to 1_000.0, "sv" to 1_000_000.0,
        "nr" to 0.00001, "ur" to 0.01, "\\u00b5r" to 0.01, "mr" to 10.0, "r" to 10_000.0,
    )

    private fun num(s: String) = s.replace(",", ".").toDouble()

    fun parse(text: String): RadiaReading? {
        val d = DOSE.find(text) ?: return null
        val factor = DOSE_FACTOR[d.groupValues[2].lowercase()] ?: return null
        val cpm = RATE.find(text)?.let {
            val v = num(it.groupValues[1])
            if (it.groupValues[2].equals("CPS", true)) v * 60 else v
        } ?: 0.0
        return RadiaReading(num(d.groupValues[1]) * factor, cpm)
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/data/ReadingBus.kt"] = """package dev.venice.radiabridge.data

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Single shared sample. null = no valid reading. */
object ReadingBus {
    private val _latest = MutableStateFlow<RadiaReading?>(null)
    val latest = _latest.asStateFlow()

    fun publish(r: RadiaReading) { _latest.value = r }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/data/RadiaNotificationListener.kt"] = """package dev.venice.radiabridge.data

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification

/**
 * The RadiaCode app publishes live dose rate and CPM in its ongoing
 * notification. Read that text and nothing else.
 */
class RadiaNotificationListener : NotificationListenerService() {

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName != TARGET_PKG) return
        val text = extract(sbn.notification) ?: return
        ReadingParser.parse(text)?.let(ReadingBus::publish)
    }

    private fun extract(n: Notification): String? {
        val e = n.extras
        return listOfNotNull(
            e.getCharSequence(Notification.EXTRA_TITLE),
            e.getCharSequence(Notification.EXTRA_TEXT),
            e.getCharSequence(Notification.EXTRA_BIG_TEXT),
            e.getCharSequence(Notification.EXTRA_SUB_TEXT),
        ).joinToString(" ").takeIf { it.isNotBlank() }
    }

    companion object { const val TARGET_PKG = "com.almacode.radiacode" }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/dose/DoseIntegrator.kt"] = """package dev.venice.radiabridge.dose

import dev.venice.radiabridge.data.RadiaReading
import kotlin.math.max
import kotlin.math.min

/**
 * Trapezoidal integration of dose rate over time.
 * Never rate * elapsed: dose rate is a point estimate, the trapezoid averages
 * the segment. That difference is the whole error over a long night.
 */
class DoseIntegrator(private val maxGapMs: Long = 90_000) {

    private var prev: RadiaReading? = null

    @Volatile var sessionUsv: Double = 0.0
        private set
    @Volatile var eventUsv: Double = 0.0
        private set

    fun add(r: RadiaReading): Double {
        val p = prev
        prev = r
        if (p == null) return 0.0
        val dtMs = max(0L, min(r.at - p.at, maxGapMs))
        val inc = (p.doseUsvH + r.doseUsvH) / 2.0 * (dtMs / 3_600_000.0)
        sessionUsv += inc
        eventUsv += inc
        return inc
    }

    fun startEvent() { eventUsv = 0.0 }

    /** Break the integral after a NO DATA gap: no dose is added across it. */
    fun pause() { prev = null }

    /** Restore a persisted session total after a service restart. */
    fun restore(session: Double) {
        sessionUsv = session
        prev = null
    }

    fun resetSession() {
        sessionUsv = 0.0
        eventUsv = 0.0
        prev = null
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/alarm/AlarmSettings.kt"] = """package dev.venice.radiabridge.alarm

data class AlarmSettings(
    val rateUsvH: Double = 0.50,
    val doseUsv: Double = 20.0,
    val dwellMs: Long = 3_000,
    val clearMs: Long = 20_000,
    val hysteresis: Double = 0.15,
    val latching: Boolean = true,
    val idleMs: Long = 30_000,
    val activeMs: Long = 2_000,
    val alarmMs: Long = 1_000,
)
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/alarm/AlarmEngine.kt"] = """package dev.venice.radiabridge.alarm

import dev.venice.radiabridge.data.RadiaReading

enum class AlarmState { NORMAL, ALARM }

class AlarmEngine(var cfg: AlarmSettings) {

    @Volatile var state = AlarmState.NORMAL
        private set
    @Volatile var startedAt = 0L
        private set

    private var aboveSince = 0L
    private var belowSince = 0L

    sealed interface Event {
        data object Trigger : Event
        data object Clear : Event
    }

    fun update(r: RadiaReading, sessionUsv: Double): Event? {
        val over = r.doseUsvH >= cfg.rateUsvH || sessionUsv >= cfg.doseUsv
        return when (state) {
            AlarmState.NORMAL ->
                if (!over) { aboveSince = 0L; null }
                else {
                    if (aboveSince == 0L) aboveSince = r.at
                    if (r.at - aboveSince >= cfg.dwellMs) {
                        state = AlarmState.ALARM
                        startedAt = r.at
                        Event.Trigger
                    } else null
                }

            AlarmState.ALARM -> {
                val clear = r.doseUsvH < cfg.rateUsvH * (1 - cfg.hysteresis)
                if (!clear) { belowSince = 0L; null }
                else {
                    if (belowSince == 0L) belowSince = r.at
                    if (r.at - belowSince >= cfg.clearMs && !cfg.latching) {
                        state = AlarmState.NORMAL
                        Event.Clear
                    } else null
                }
            }
        }
    }

    fun acknowledge() {
        state = AlarmState.NORMAL
        aboveSince = 0L
        belowSince = 0L
    }

    /** Drop dwell/clear timers so they never span a NO DATA gap. */
    fun pause() {
        aboveSince = 0L
        belowSince = 0L
    }

    fun elapsedText(now: Long): String {
        val s = ((now - startedAt) / 1000).coerceAtLeast(0)
        return \"%02d:%02d\".format(s / 60, s % 60)
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/cmf/CmfOps.kt"] = """package dev.venice.radiabridge.cmf

/** (cmd1, cmd2) pairs from the community Watch Pro 2 spec. */
data class Op(val a: Int, val b: Int) {
    val key: Int get() = (a shl 16) or b
}

object CmfOps {
    val TIME = Op(0xFFFF, 0x8004)
    val AUTH_PAIR_REQ = Op(0xFFFF, 0x8047)
    val AUTH_PAIR_REPLY = Op(0xFFFF, 0x0048)
    val AUTH_PHONE_NAME = Op(0xFFFF, 0x8049)
    val AUTH_WATCH_MAC = Op(0xFFFF, 0x0049)
    val AUTH_NONCE_REQ = Op(0xFFFF, 0x804B)
    val AUTH_NONCE_REPLY = Op(0xFFFF, 0x004C)
    val AUTH_CONFIRM_REQ = Op(0xFFFF, 0x804D)
    val AUTH_CONFIRM_REPLY = Op(0xFFFF, 0x0004)
    val AUTH_FAILED = Op(0xFFFF, 0xA061)
    val NOTIFY = Op(0x0065, 0x0001)
    val FIND_WATCH = Op(0x005D, 0x0001)
    val MUSIC_SET = Op(0xFFFF, 0x905C)
    val MUSIC_BUTTON = Op(0xFFFF, 0xA05D)
    val CONTACTS_SET = Op(0x00D5, 0x0001)
    val WEATHER_SET = Op(0xFFFF, 0x906B)
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/cmf/CmfFrame.kt"] = """package dev.venice.radiabridge.cmf

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.zip.CRC32
import javax.crypto.Cipher
import javax.crypto.spec.IvParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * F5 | chunkLen u16 | cmd1 u16 | count u16 | index u16 | cmd2 u16 | chunk
 * chunk = AES-128-CBC/PKCS7( piece || CRC32_LE(piece) ), fixed IV.
 */
object CmfFrame {
    private const val MAGIC = 0xF5
    private const val HEADER = 11
    private val IV = byteArrayOf(
        0x50, 0x51, 0x52, 0x53, 0x54, 0x55, 0x56, 0x57,
        0x60, 0x61, 0x62, 0x63, 0x64, 0x65, 0x66, 0x5A,
    )

    private fun crc(piece: ByteArray): ByteArray {
        val c = CRC32().apply { update(piece) }
        return ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(c.value.toInt()).array()
    }

    private fun crypt(piece: ByteArray, key: ByteArray, encrypt: Boolean): ByteArray {
        val cipher = Cipher.getInstance("AES/CBC/PKCS5Padding")
        cipher.init(
            if (encrypt) Cipher.ENCRYPT_MODE else Cipher.DECRYPT_MODE,
            SecretKeySpec(key, "AES"),
            IvParameterSpec(IV),
        )
        return cipher.doFinal(piece)
    }

    private fun capacity(mtu: Int, encrypted: Boolean): Int {
        val maxWrite = mtu - 3
        return if (encrypted) ((maxWrite - HEADER) / 16) * 16 - 5 else maxWrite - HEADER - 6
    }

    fun encode(op: Op, payload: ByteArray, key: ByteArray?, mtu: Int = 247): List<ByteArray> {
        val encrypted = key != null
        val cap = capacity(mtu, encrypted).coerceAtLeast(1)
        val pieces = if (payload.isEmpty()) listOf(ByteArray(0))
        else payload.toList().chunked(cap).map { it.toByteArray() }

        return pieces.mapIndexed { i, piece ->
            val body = piece + crc(piece)
            val wire = if (encrypted) crypt(body, key!!, true) else body
            ByteBuffer.allocate(HEADER + wire.size).order(ByteOrder.BIG_ENDIAN)
                .put(MAGIC.toByte())
                .putShort(wire.size.toShort())
                .putShort(op.a.toShort())
                .putShort(pieces.size.toShort())
                .putShort((i + 1).toShort())
                .putShort(op.b.toShort())
                .put(wire)
                .array()
        }
    }

    fun decode(body: ByteArray, key: ByteArray?): ByteArray {
        val plain = if (key != null) crypt(body, key, false) else body
        return plain.copyOfRange(0, plain.size - 4)
    }

    fun sha256(vararg parts: ByteArray): ByteArray {
        val md = MessageDigest.getInstance("SHA-256")
        parts.forEach(md::update)
        return md.digest()
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/cmf/CmfCrypto.kt"] = """package dev.venice.radiabridge.cmf

object CmfCrypto {
    fun sign(rnd: ByteArray, secret: ByteArray) = CmfFrame.sha256(rnd, secret)
    fun authKey(rnd1: ByteArray, rnd2: ByteArray, secret: ByteArray) =
        CmfFrame.sha256(rnd1, rnd2, secret).copyOf(16)
    fun sessionKey(nonce: ByteArray, authKey: ByteArray) =
        CmfFrame.sha256(nonce, authKey).copyOf(16)
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/cmf/CmfPayloads.kt"] = """package dev.venice.radiabridge.cmf

import java.nio.ByteBuffer
import java.nio.ByteOrder

object CmfPayloads {
    val POLL = byteArrayOf(0xA5.toByte())
    const val MUSIC_PLAYING = 2

    private fun fixed(text: String, size: Int): ByteArray {
        val raw = text.toByteArray(Charsets.UTF_8)
        val out = ByteArray(size)
        raw.copyInto(out, 0, 0, minOf(raw.size, size))
        return out
    }

    fun timeSync(epochSec: Long, offsetSec: Int): ByteArray =
        ByteBuffer.allocate(8).order(ByteOrder.BIG_ENDIAN)
            .putInt(epochSec.toInt()).putInt(offsetSec * 1000).array()

    fun notification(
        title: String,
        body: String,
        icon: Int = 0xFF,
        whenSec: Long = System.currentTimeMillis() / 1000,
    ): ByteArray {
        val t = title.toByteArray().take(20).toByteArray()
        val b = body.toByteArray().take(128).toByteArray()
        return ByteBuffer.allocate(2 + 4 + 1 + t.size + b.size).order(ByteOrder.BIG_ENDIAN)
            .put(icon.toByte()).put(0).putInt(whenSec.toInt()).put(t.size.toByte())
            .put(t).put(b).array()
    }

    fun music(track: String, artist: String, state: Int = MUSIC_PLAYING): ByteArray =
        byteArrayOf(state.toByte(), 8, 16) + fixed(track, 64) + fixed(artist, 64)

    /** 199-byte weather record; the city slot carries our text. */
    fun weather(city: String, tempC: Int = 20): ByteArray {
        fun t(c: Int) = ((c + 100) and 0xFF).toByte()
        val day = byteArrayOf(1, t(tempC), t(tempC - 3), t(tempC + 3)) + ByteArray(5)
        val out = ByteArray(199)
        for (d in 0 until 7) day.copyInto(out, d * 9)
        for (h in 0 until 24) { out[63 + h * 2] = 1; out[64 + h * 2] = t(tempC) }
        fixed(city, 32).copyInto(out, 111)
        return out
    }

    fun contacts(entries: List<Pair<String, String>>): ByteArray {
        val out = ByteArray(entries.take(20).size * 57)
        entries.take(20).forEachIndexed { i, (name, detail) ->
            fixed(name, 32).copyInto(out, i * 57)
            fixed(detail, 25).copyInto(out, i * 57 + 32)
        }
        return out
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/cmf/CmfLink.kt"] = """package dev.venice.radiabridge.cmf

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.content.Context
import android.os.Build
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

/**
 * Authenticated BLE session with one watch.
 * Nothing X must be disconnected: the watch serves a single phone session.
 */
@SuppressLint("MissingPermission")
class CmfLink(private val ctx: Context, private val scope: CoroutineScope) {

    var onButton: ((Int) -> Unit)? = null
    var onState: ((String) -> Unit)? = null

    private var gatt: BluetoothGatt? = null
    private var mtu = 247
    private var key: ByteArray? = null
    private val waiters = ConcurrentHashMap<Int, CompletableDeferred<ByteArray>>()
    private val buf = ByteArrayOutputStream()
    private val partial = mutableMapOf<Int, MutableList<ByteArray>>()
    private val prefs = ctx.getSharedPreferences("cmf", Context.MODE_PRIVATE)
    private var shellWaiter: CompletableDeferred<String>? = null
    private val shellBuf = StringBuilder()
    private val writeLock = Mutex()
    private var connectWaiter: CompletableDeferred<Boolean>? = null
    private var servicesWaiter: CompletableDeferred<Unit>? = null
    private var writeWaiter: CompletableDeferred<Unit>? = null

    private val service get() = gatt?.getService(CMD_SVC)

    suspend fun connect(): Boolean = withTimeoutOrNull(45_000) {
        val adapter = ctx.getSystemService(BluetoothManager::class.java).adapter
            ?: return@withTimeoutOrNull false
        val found = CompletableDeferred<BluetoothDevice?>()
        val scanner = adapter.bluetoothLeScanner
        val cb = object : ScanCallback() {
            override fun onScanResult(type: Int, result: ScanResult) {
                val name = result.scanRecord?.deviceName ?: result.device.name
                if (name?.startsWith("CMF Watch") == true) {
                    scanner.stopScan(this)
                    found.complete(result.device)
                }
            }
        }
        try {
            scanner.startScan(cb)
        } catch (_: SecurityException) {
            return@withTimeoutOrNull false
        }
        val device = (try {
            found.await()
        } finally {
            scanner.stopScan(cb)
        }) ?: return@withTimeoutOrNull false

        connectWaiter = CompletableDeferred()
        servicesWaiter = CompletableDeferred()
        val g = device.connectGatt(ctx, false, callback, BluetoothDevice.TRANSPORT_LE)
        gatt = g
        if (!(connectWaiter?.await() ?: false)) {
            g?.close(); gatt = null
            return@withTimeoutOrNull false
        }

        g?.requestMtu(247)
        delay(400)
        g?.discoverServices()
        withTimeoutOrNull(6_000) { servicesWaiter?.await() }

        g?.getService(SHELL_SVC)?.getCharacteristic(SHELL_NOTIFY)
            ?.let { g?.setCharacteristicNotification(it, true) }
        service?.getCharacteristic(CMD_NOTIFY)
            ?.let { g?.setCharacteristicNotification(it, true) }

        val stored = prefs.getString("authkey", null)?.hexToBytes()
        if (stored == null) {
            pair()
        } else {
            try {
                authenticate(stored)
            } catch (_: TimeoutCancellationException) {
                // Stored key rejected (watch reset?): forget it and pair again.
                prefs.edit().remove("authkey").apply()
                pair()
            }
        }
        true
    } ?: false

    suspend fun disconnect() = withContext(NonCancellable) {
        gatt?.close(); gatt = null; key = null
    }

    private suspend fun shell(cmd: String): String = withTimeout(6_000) {
        val d = CompletableDeferred<String>()
        shellWaiter = d
        write(SHELL_WRITE, \"AT $cmd\\r\\n\".toByteArray())
        d.await()
    }

    private suspend fun pair() {
        onState?.invoke("pairing")
        val secret = Regex("GETSECRET:([0-9A-Fa-f]{32})")
            .find(shell("GETSECRET"))?.groupValues?.get(1)?.hexToBytes()
            ?: throw IllegalStateException("GETSECRET failed")

        val rnd1 = ByteArray(16).also { java.security.SecureRandom().nextBytes(it) }
        val reply = request(
            CmfOps.AUTH_PAIR_REQ, rnd1 + CmfCrypto.sign(rnd1, secret),
            CmfOps.AUTH_PAIR_REPLY, CmfOps.AUTH_FAILED, plain = true, timeout = 10_000,
        )
        val rnd2 = reply.copyOfRange(0, 16)
        require(reply.copyOfRange(16, 48).contentEquals(CmfCrypto.sign(rnd2, secret))) {
            "bad watch signature"
        }
        val ak = CmfCrypto.authKey(rnd1, rnd2, secret)
        prefs.edit().putString("authkey", ak.toHex()).apply()
        onState?.invoke("accept on watch")
        authenticate(ak, helloTimeout = 60_000)
    }

    private suspend fun authenticate(ak: ByteArray, helloTimeout: Long = 8_000) {
        key = ak
        request(
            CmfOps.AUTH_PHONE_NAME, byteArrayOf(0xA5.toByte()) + "CMF Watch 3 Pro".toByteArray(),
            CmfOps.AUTH_WATCH_MAC, CmfOps.AUTH_FAILED, timeout = helloTimeout,
        )
        val nonce = request(
            CmfOps.AUTH_NONCE_REQ, CmfPayloads.POLL,
            CmfOps.AUTH_NONCE_REPLY, CmfOps.AUTH_FAILED,
        )
        key = CmfCrypto.sessionKey(nonce, ak)
        request(
            CmfOps.AUTH_CONFIRM_REQ, CmfPayloads.POLL,
            CmfOps.AUTH_CONFIRM_REPLY, CmfOps.AUTH_FAILED,
        )
        val offset = java.util.TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 1000
        send(CmfOps.TIME, CmfPayloads.timeSync(System.currentTimeMillis() / 1000, offset))
        onState?.invoke("connected")
    }

    /** Serialised GATT write: waits for onCharacteristicWrite before the next frame. */
    private suspend fun write(char: UUID, data: ByteArray) = writeLock.withLock {
        val g = gatt ?: return@withLock
        val c = (if (char == SHELL_WRITE) g.getService(SHELL_SVC) else g.getService(CMD_SVC))
            ?.getCharacteristic(char) ?: return@withLock
        val done = CompletableDeferred<Unit>()
        writeWaiter = done
        val ok = if (Build.VERSION.SDK_INT >= 33) {
            g.writeCharacteristic(c, data, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) ==
                BluetoothStatusCodes.SUCCESS
        } else {
            @Suppress("DEPRECATION")
            run {
                c.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                c.value = data
                g.writeCharacteristic(c)
            }
        }
        if (!ok) {
            writeWaiter = null
            return@withLock
        }
        withTimeoutOrNull(2_000) { done.await() }
        writeWaiter = null
        delay(12)
    }

    private suspend fun send(op: Op, payload: ByteArray) {
        for (frame in CmfFrame.encode(op, payload, key, mtu)) write(CMD_WRITE, frame)
    }

    private suspend fun request(
        op: Op, payload: ByteArray, vararg replies: Op,
        plain: Boolean = false, timeout: Long = 8_000,
    ): ByteArray {
        val keys = replies.map { it.key }
        val d = CompletableDeferred<ByteArray>()
        keys.forEach { waiters[it] = d }
        val saved = key
        if (plain) key = null
        for (frame in CmfFrame.encode(op, payload, key, mtu)) write(CMD_WRITE, frame)
        key = saved
        try {
            return withTimeout(timeout) { d.await() }
        } finally {
            keys.forEach { waiters.remove(it) }
        }
    }

    suspend fun showStatus(track: String, artist: String) =
        send(CmfOps.MUSIC_SET, CmfPayloads.music(track, artist))

    suspend fun alarmCard(title: String, body: String) {
        send(CmfOps.NOTIFY, CmfPayloads.notification(title, body))
        send(CmfOps.FIND_WATCH, byteArrayOf(1))
    }

    suspend fun buzz() = send(CmfOps.FIND_WATCH, byteArrayOf(1))

    suspend fun setWeather(city: String) = send(CmfOps.WEATHER_SET, CmfPayloads.weather(city))

    suspend fun setLog(rows: List<Pair<String, String>>) =
        send(CmfOps.CONTACTS_SET, CmfPayloads.contacts(rows))

    private val callback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                connectWaiter?.complete(true)
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                connectWaiter?.complete(false)
                servicesWaiter?.complete(Unit)
                val wasCurrent = gatt === g
                if (wasCurrent) { gatt = null; key = null }
                g.close()
                if (wasCurrent) onState?.invoke("disconnected")
            }
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            servicesWaiter?.complete(Unit)
        }

        override fun onMtuChanged(g: BluetoothGatt, mtuValue: Int, status: Int) { mtu = mtuValue }

        override fun onCharacteristicWrite(
            g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int,
        ) {
            writeWaiter?.complete(Unit); writeWaiter = null
        }

        override fun onCharacteristicChanged(
            g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray,
        ) = onNotify(c.uuid, value)

        @Deprecated("pre-33")
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
            c.value?.let { onNotify(c.uuid, it) }
        }
    }

    private fun onNotify(char: UUID, data: ByteArray) {
        if (char == SHELL_NOTIFY) {
            shellBuf.append(String(data))
            val s = shellBuf.toString()
            if (s.trimEnd().endsWith("OK") || s.contains("ERROR")) {
                shellWaiter?.complete(s.trim()); shellWaiter = null; shellBuf.clear()
            }
            return
        }
        if (char != CMD_NOTIFY) return
        buf.write(data)
        drain()
    }

    private fun drain() {
        var bytes = buf.toByteArray()
        while (bytes.size >= 11) {
            if (bytes[0] != 0xF5.toByte()) {
                bytes = bytes.copyOfRange(1, bytes.size); continue
            }
            val h = ByteBuffer.wrap(bytes).order(ByteOrder.BIG_ENDIAN)
            val len = h.getShort(1).toInt() and 0xFFFF
            if (bytes.size < 11 + len) break
            val op = Op(h.getShort(3).toInt() and 0xFFFF, h.getShort(9).toInt() and 0xFFFF)
            val count = h.getShort(5).toInt() and 0xFFFF
            val idx = h.getShort(7).toInt() and 0xFFFF
            val body = bytes.copyOfRange(11, 11 + len)
            bytes = bytes.copyOfRange(11 + len, bytes.size)
            val piece = try {
                CmfFrame.decode(body, if (op == CmfOps.AUTH_PAIR_REPLY) null else key)
            } catch (_: Exception) { continue }

            if (count <= 1) { deliver(op, piece); continue }
            val list = partial.getOrPut(op.key) { mutableListOf() }
            if (idx == 1) list.clear()
            list += piece
            if (idx == count) {
                deliver(op, list.reduce { x, y -> x + y }); partial.remove(op.key)
            }
        }
        buf.reset(); buf.write(bytes)
    }

    private fun deliver(op: Op, payload: ByteArray) {
        waiters[op.key]?.complete(payload)
        if (op == CmfOps.MUSIC_BUTTON && payload.isNotEmpty()) onButton?.invoke(payload[0].toInt())
    }

    companion object {
        private val CMD_SVC: UUID = UUID.fromString("0000fff0-0000-1000-8000-00805f9b34fb")
        private val CMD_WRITE: UUID = UUID.fromString("0000fff2-0000-1000-8000-00805f9b34fb")
        private val CMD_NOTIFY: UUID = UUID.fromString("0000fff1-0000-1000-8000-00805f9b34fb")
        private val SHELL_SVC: UUID = UUID.fromString("77d4e67c-2fe2-2334-0d35-9ccd078f529c")
        private val SHELL_WRITE: UUID = UUID.fromString("77d4ff01-2fe2-2334-0d35-9ccd078f529c")
        private val SHELL_NOTIFY: UUID = UUID.fromString("77d4ff02-2fe2-2334-0d35-9ccd078f529c")

        fun ByteArray.toHex() = joinToString("") { \"%02x\".format(it) }
        fun String.hexToBytes() = chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/service/BridgeService.kt"] = """package dev.venice.radiabridge.service

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.os.IBinder
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import dev.venice.radiabridge.RadiaBridgeApp
import dev.venice.radiabridge.alarm.AlarmEngine
import dev.venice.radiabridge.alarm.AlarmSettings
import dev.venice.radiabridge.alarm.AlarmState
import dev.venice.radiabridge.cmf.CmfLink
import dev.venice.radiabridge.data.ReadingBus
import dev.venice.radiabridge.dose.DoseIntegrator
import dev.venice.radiabridge.ui.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class BridgeService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private lateinit var link: CmfLink
    private val integ = DoseIntegrator()
    private val alarm = AlarmEngine(AlarmSettings())
    private val prefs by lazy { getSharedPreferences("bridge", MODE_PRIVATE) }
    private var active = false
    private var lastPushed: Pair<String, String>? = null

    override fun onCreate() {
        super.onCreate()
        integ.restore(Double.fromBits(prefs.getLong(KEY_SESSION, 0.0.toRawBits())))
        startForeground(1, buildNotification("idle"))
        link = CmfLink(this, scope).apply {
            onButton = ::onButton
            onState = { s ->
                updateNotification(s)
                if (s == "disconnected") reconnect()
            }
        }
        scope.launch { connectLoop() }
        scope.launch { sampleLoop() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_ACK -> onButton(2)
            ACTION_RESET -> resetDose()
        }
        return START_STICKY
    }

    private fun resetDose() = scope.launch {
        integ.resetSession()
        persist()
        lastPushed = null
        updateNotification(if (alarm.state == AlarmState.ALARM) "ALARM" else "idle")
    }

    private fun persist() {
        prefs.edit().putLong(KEY_SESSION, integ.sessionUsv.toRawBits()).apply()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private suspend fun connectLoop() {
        while (currentCoroutineContext().isActive) {
            if (link.connect()) return
            updateNotification("watch not found")
            delay(15_000)
        }
    }

    private fun reconnect() = scope.launch {
        delay(5_000)
        if (link.connect()) updateNotification("connected")
    }

    /** Watch media buttons: 1 = toggle fast mode, 2 = acknowledge. */
    private fun onButton(code: Int) = scope.launch {
        when (code) {
            1 -> {
                active = !active
                updateNotification(if (active) "monitoring" else "idle")
            }
            2 -> if (alarm.state == AlarmState.ALARM) {
                alarm.acknowledge()
                lastPushed = null
                link.showStatus("Radiation", "acknowledged")
            }
        }
    }

    private suspend fun sampleLoop() {
        while (currentCoroutineContext().isActive) {
            val r = ReadingBus.latest.value
            val now = SystemClock.elapsedRealtime()

            if (r == null || now - r.at > 90_000) {
                integ.pause()
                alarm.pause()
                push("NO DATA", "waiting for RadiaCode")
            } else {
                if (integ.add(r) > 0.0) persist()
                when (alarm.update(r, integ.sessionUsv)) {
                    AlarmEngine.Event.Trigger -> {
                        integ.startEvent()
                        link.alarmCard(
                            "RADIATION ALARM",
                            \"%.2f uSv/h over %.2f\".format(r.doseUsvH, alarm.cfg.rateUsvH),
                        )
                    }
                    AlarmEngine.Event.Clear -> link.alarmCard(
                        "Radiation normal", \"%.2f uSv in event\".format(integ.eventUsv),
                    )
                    null -> Unit
                }
                if (alarm.state == AlarmState.ALARM) {
                    push(
                        \"%.2f uSv/h\".format(r.doseUsvH),
                        \"%s +%.2f uSv\".format(alarm.elapsedText(now), integ.eventUsv),
                    )
                } else {
                    push(
                        \"%.2f uSv/h\".format(r.doseUsvH),
                        \"%.0f CPM  D %.3f uSv\".format(r.cpm, integ.sessionUsv),
                    )
                }
            }
            delay(
                when {
                    alarm.state == AlarmState.ALARM -> alarm.cfg.alarmMs
                    active -> alarm.cfg.activeMs
                    else -> alarm.cfg.idleMs
                }
            )
        }
    }

    private suspend fun push(track: String, artist: String) {
        if (lastPushed == track to artist) return
        lastPushed = track to artist
        link.showStatus(track, artist)
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        val ack = PendingIntent.getService(
            this, 1,
            Intent(this, BridgeService::class.java).setAction(ACTION_ACK),
            PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(this, RadiaBridgeApp.CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("RadiaBridge")
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(0, "Acknowledge", ack)
            .build()
    }

    private fun updateNotification(text: String) =
        getSystemService(NotificationManager::class.java).notify(1, buildNotification(text))

    companion object {
        const val ACTION_ACK = "dev.venice.radiabridge.ACK"
        const val ACTION_RESET = "dev.venice.radiabridge.RESET"
        private const val KEY_SESSION = "sessionUsvBits"
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/service/BootReceiver.kt"] = """package dev.venice.radiabridge.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.content.ContextCompat

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        ContextCompat.startForegroundService(ctx, Intent(ctx, BridgeService::class.java))
    }
}
"""

ANDROID["app/src/main/java/dev/venice/radiabridge/ui/MainActivity.kt"] = """package dev.venice.radiabridge.ui

import android.Manifest
import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import dev.venice.radiabridge.data.ReadingBus
import dev.venice.radiabridge.service.BridgeService

class MainActivity : ComponentActivity() {

    private val perms =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {}

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        perms.launch(
            arrayOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT,
                Manifest.permission.POST_NOTIFICATIONS,
            )
        )
        setContent {
            MaterialTheme {
                Surface(Modifier.fillMaxSize()) {
                    val latest by ReadingBus.latest.collectAsState()
                    Column(
                        Modifier.fillMaxSize().padding(24.dp),
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text("RadiaBridge", style = MaterialTheme.typography.headlineSmall)
                        Spacer(Modifier.height(16.dp))
                        Text(
                            latest?.let { \"%.2f uSv/h   %.0f CPM\".format(it.doseUsvH, it.cpm) }
                                ?: "no reading",
                            style = MaterialTheme.typography.titleLarge,
                        )
                        Spacer(Modifier.height(24.dp))
                        Button(onClick = {
                            startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                        }) { Text("Grant notification access") }
                        Spacer(Modifier.height(8.dp))
                        Button(onClick = {
                            ContextCompat.startForegroundService(
                                this@MainActivity,
                                Intent(this@MainActivity, BridgeService::class.java),
                            )
                        }) { Text("Start bridge") }
                        Spacer(Modifier.height(8.dp))
                        Button(onClick = {
                            stopService(Intent(this@MainActivity, BridgeService::class.java))
                        }) { Text("Stop bridge") }
                        Spacer(Modifier.height(8.dp))
                        Button(onClick = {
                            startService(
                                Intent(this@MainActivity, BridgeService::class.java)
                                    .setAction(BridgeService.ACTION_RESET),
                            )
                        }) { Text("Reset dose") }
                        Spacer(Modifier.height(24.dp))
                        Text(
                            "Disconnect Nothing X first. The watch serves one phone.",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }
    }
}
"""

README = """# RadiaBridge

RadiaCode RC-10x -> RadiaCode app (BLE owner, ongoing notification)
-> NotificationListenerService -> parser -> dose integral -> alarm
-> BLE -> CMF Watch Pro 3.

Everything computes on the phone. The watch gets finished strings and a buzz.

## Build

    cd android && gradle wrapper && ./gradlew assembleDebug

Grant notification access, Bluetooth permissions, notification posting.
Disconnect Nothing X before starting the service.

## Notes

- Watch is not Wear OS. Surfaces: music card (silent, in place), notification
  card (vibrates), weather city slot, contacts list. No custom live apps.
- Watch -> phone input is media buttons only. Button 1 = fast mode, 2 = ack.
- Dose integrates by trapezoid over monotonic time; gaps clamp at 90 s.
"""


def cmd_scaffold(target: str) -> int:
    if os.path.exists(target):
        print(f"refusing to overwrite {target}")
        return 1
    root = os.path.join(target, "android")
    for rel, text in ANDROID.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    with open(os.path.join(target, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(README)
    print(f"wrote {len(ANDROID)} files under {root}")
    print(f"next: cd {root} && gradle wrapper && ./gradlew assembleDebug")
    return 0


# ---------------------------------------------------------------- cli
async def cmd_run(args) -> int:
    watch = SimWatch() if args.transport == "sim" else BleTransport()
    clock = VirtualClock() if args.transport == "sim" else RealClock()
    cfg = Cfg(active_button=getattr(args, "active_button", 1),
              ack_button=getattr(args, "ack_button", 2))
    bridge = Bridge(cfg, clock, watch, verbose=args.transport == "sim")
    watch.on_button = bridge.on_button
    if getattr(args, "dump", False):
        def on_button(code: int) -> None:
            print(f"button {code}", flush=True)
            bridge.on_button(code)
        watch.on_button = on_button
    watch.on_state = lambda s: print(f"[state] {s}", flush=True)

    if not await watch.connect():
        print("watch not found")
        return 1
    await watch.pair()

    source = ScriptSource(DEMO, clock) if args.script == "demo" else AdbSource()
    print("running, ctrl-c to stop")
    try:
        if args.transport == "sim":
            await bridge.run(source)
            print(f"\n{len(watch.events)} watch events, {watch.frames} frames")
            for event in watch.events:
                print("  ", event)
        else:
            while True:
                await bridge.tick(await source.poll())
                await clock.sleep(bridge.interval())
    finally:
        await watch.disconnect()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="RadiaCode -> CMF Watch Pro 3 bridge")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("test")
    sub.add_parser("scan")
    sub.add_parser("dump")
    scaffold = sub.add_parser("scaffold")
    scaffold.add_argument("target")

    sim = sub.add_parser("sim")
    sim.add_argument("--script", choices=["demo"], default="demo")
    sim.add_argument("--transport", choices=["ble", "sim"], default="sim")

    run = sub.add_parser("run")
    run.add_argument("--transport", choices=["ble", "sim"], default="ble")
    run.add_argument("--script", choices=["demo"], default=None)
    run.add_argument("--active-button", type=int, default=1,
                     help="media-button code that toggles active mode (learn codes with dump)")
    run.add_argument("--ack-button", type=int, default=2,
                     help="media-button code that acknowledges an alarm")

    args = ap.parse_args()
    if args.cmd == "test":
        return cmd_test()
    if args.cmd == "scaffold":
        return cmd_scaffold(args.target)
    if args.cmd == "scan":
        lines = asyncio.run(AdbSource().lines())
        if not lines:
            print("no RadiaCode reading found (is adb connected and the app running?)")
        for line in lines:
            print(line)
        return 0
    if args.cmd == "dump":
        print("press watch media buttons; codes print below")
        return asyncio.run(cmd_run(argparse.Namespace(transport="ble", script=None, dump=True,
                                                       active_button=1, ack_button=2)))
    if args.cmd in ("sim", "run"):
        try:
            return asyncio.run(cmd_run(args))
        except KeyboardInterrupt:
            return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
