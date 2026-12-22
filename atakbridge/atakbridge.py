#!/usr/bin/env python3
"""AtakBridge - ATAK tactical companion for the CMF Watch Pro 3.

    python3 atakbridge.py test                       logic + protocol tests, no hardware
    python3 atakbridge.py sim --out map.png          full pipeline, simulated watch + rendered map
    python3 atakbridge.py render fixtures/demo_cot.xml --out map.png
    python3 atakbridge.py listen                     print CoT events + cards from UDP (no watch)
    python3 atakbridge.py run                        real watch over BLE (bleak), CoT from UDP
    python3 atakbridge.py run --script demo          real watch over BLE, scripted demo
    python3 atakbridge.py dump                       print raw watch media-button codes
    python3 atakbridge.py scaffold DIR               copy the Android app tree to DIR/android

ATAK stays the tactical system of record. This bridge only listens: it reads Cursor on
Target (CoT) XML events (UDP, usually ATAK's Mesh SA multicast 239.2.3.1:6969), keeps a
simplified picture of self, contacts and waypoints, renders a 466x466 tactical map on
the phone side, and pushes a compact text picture to the watch's music card, contacts
roster and notification card. The watch never parses CoT and never renders a map.

Stdlib only. `bleak` is required for --transport ble / run / dump.
"""
from __future__ import annotations

import argparse
import asyncio
import math
import os
import re
import shutil
import socket
import struct
import sys
import time
import unittest
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

MTU = 247
MUSIC_PLAYING = 2
MAP_SIZE = 466

# ---------------------------------------------------------------- CoT events
EVENT_RE = re.compile(r"<event\b[^>]*>.*?</event>", re.S)
CONTACT_KINDS = ("friendly", "hostile", "neutral", "unknown", "pending")
WAYPOINT_KINDS = ("waypoint", "marker")


def classify(cot_type: str) -> str:
    """Map a CoT type string to a display kind."""
    t = (cot_type or "").lower()
    if t.startswith("a-f"):
        return "friendly"
    if t.startswith("a-h"):
        return "hostile"
    if t.startswith("a-n"):
        return "neutral"
    if t.startswith("a-u"):
        return "unknown"
    if t.startswith("a-p"):
        return "pending"
    if t.startswith("b-m-p-w"):
        return "waypoint"
    if t.startswith("b"):
        return "marker"
    return "other"


def is_contact(kind: str) -> bool:
    return kind in CONTACT_KINDS


def _iso_epoch(text: str) -> float | None:
    if not text:
        return None
    try:
        s = text.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _opt_float(v: str | None) -> float | None:
    try:
        return float(v) if v is not None and v != "" else None
    except ValueError:
        return None


def _opt_int(v: str | None) -> int | None:
    try:
        return int(float(v)) if v is not None and v != "" else None
    except ValueError:
        return None


@dataclass
class CotEvent:
    uid: str
    type: str
    lat: float
    lon: float
    callsign: str = ""
    course: float | None = None
    speed: float | None = None
    battery: int | None = None
    group: str = ""
    role: str = ""
    remarks: str = ""
    ttl_s: float = 300.0
    received: float = 0.0
    expires: float = 0.0

    @property
    def label(self) -> str:
        return self.callsign or self.uid

    @property
    def kind(self) -> str:
        return classify(self.type)


def parse_cot(text: str, default_ttl: float = 300.0) -> list[CotEvent]:
    """Parse one or more CoT <event> elements. Bad chunks are skipped, never raised."""
    out: list[CotEvent] = []
    for chunk in EVENT_RE.findall(text or ""):
        try:
            root = ET.fromstring(chunk)
        except ET.ParseError:
            continue
        uid, typ = root.get("uid"), root.get("type")
        pt = root.find("point")
        if not uid or not typ or pt is None:
            continue
        lat, lon = _opt_float(pt.get("lat")), _opt_float(pt.get("lon"))
        if lat is None or lon is None:
            continue
        callsign, course, speed, battery, group, role, remarks = "", None, None, None, "", "", ""
        detail = root.find("detail")
        if detail is not None:
            c = detail.find("contact")
            if c is not None:
                callsign = (c.get("callsign") or "").strip()
            tr = detail.find("track")
            if tr is not None:
                course, speed = _opt_float(tr.get("course")), _opt_float(tr.get("speed"))
            st = detail.find("status")
            if st is not None:
                battery = _opt_int(st.get("battery"))
            g = detail.find("__group")
            if g is not None:
                group, role = (g.get("name") or "").strip(), (g.get("role") or "").strip()
            rm = detail.find("remarks")
            if rm is not None and rm.text:
                remarks = rm.text.strip()
        ttl = default_ttl
        t0, t1 = _iso_epoch(root.get("time") or ""), _iso_epoch(root.get("stale") or "")
        if t0 is not None and t1 is not None and t1 > t0:
            ttl = min(max(t1 - t0, 1.0), 24 * 3600.0)
        out.append(CotEvent(
            uid=uid, type=typ, lat=lat, lon=lon, callsign=callsign, course=course,
            speed=speed, battery=battery, group=group, role=role, remarks=remarks,
            ttl_s=ttl,
        ))
    return out


def ev(uid: str, typ: str, lat: float, lon: float, callsign: str = "", course: float | None = None,
       speed: float | None = None, battery: int | None = None, ttl_s: float = 300.0,
       role: str = "", group: str = "Cyan") -> CotEvent:
    """Terse constructor for demos and tests."""
    return CotEvent(uid=uid, type=typ, lat=lat, lon=lon, callsign=callsign, course=course,
                    speed=speed, battery=battery, ttl_s=ttl_s, role=role, group=group)


# ---------------------------------------------------------------- geo math
EARTH_R = 6371008.8
COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def compass(deg: float) -> str:
    return COMPASS[int(((deg % 360) + 11.25) // 22.5) % 16]


def relative_deg(bearing: float, heading: float) -> float:
    """Signed angle from heading to bearing: negative = left, positive = right."""
    return (bearing - heading + 540.0) % 360.0 - 180.0


def fmt_dist(m: float) -> str:
    return f"{int(round(m))}m" if m < 1000 else f"{m / 1000:.1f}km"


def fmt_bearing(deg: float) -> str:
    return f"{int(round(deg)) % 360:03d}°{compass(deg)}"


def fmt_rel(rel: float) -> str:
    return f"{'L' if rel < 0 else 'R'}{abs(int(round(rel))):03d}°"


def project(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    """Local equirectangular projection in metres: (east, north) from (lat0, lon0)."""
    x = math.radians(lon - lon0) * math.cos(math.radians(lat0)) * EARTH_R
    y = math.radians(lat - lat0) * EARTH_R
    return x, y


def clip(text: str, limit: int) -> str:
    """Truncate to a UTF-8 byte budget without splitting a code point."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    return raw[:limit].decode("utf-8", "ignore")


def short(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


# ---------------------------------------------------------------- picture
class Picture:
    """Simplified tactical picture built from CoT events."""

    def __init__(self, self_uid: str | None = None, self_callsign: str | None = None,
                 stale_s: float = 300.0):
        self.self_uid_cfg = self_uid
        self.self_callsign_cfg = self_callsign
        self.default_ttl = stale_s
        self.events: dict[str, CotEvent] = {}
        self.self_id: str | None = None

    # -- ingest / expire ----------------------------------------------------
    def ingest(self, e: CotEvent, now: float) -> None:
        e.received = now
        e.expires = now + (e.ttl_s if e.ttl_s else self.default_ttl)
        self.events[e.uid] = e
        self._resolve_self()

    def _resolve_self(self) -> None:
        if self.self_uid_cfg and self.self_uid_cfg in self.events:
            self.self_id = self.self_uid_cfg
            return
        if self.self_callsign_cfg:
            want = self.self_callsign_cfg.lower()
            for e in self.events.values():
                if e.callsign.lower() == want:
                    self.self_id = e.uid
                    return
        if self.self_id in self.events:
            return
        for e in self.events.values():
            if e.kind == "friendly" and e.type.lower().startswith("a-f-g"):
                self.self_id = e.uid
                return
        self.self_id = None

    def prune(self, now: float) -> list[CotEvent]:
        """Remove expired events; returns them so the bridge can raise alerts."""
        lost = [e for e in self.events.values() if e.expires <= now]
        for e in lost:
            self.events.pop(e.uid, None)
        if self.self_id not in self.events:
            self.self_id = None
        self._resolve_self()
        return lost

    # -- queries ------------------------------------------------------------
    def self_event(self) -> CotEvent | None:
        return self.events.get(self.self_id) if self.self_id else None

    def heading(self) -> float | None:
        s = self.self_event()
        return s.course if s is not None and s.course is not None else None

    def _sort_key(self, e: CotEvent, s: CotEvent | None):
        if s is not None:
            return (haversine_m(s.lat, s.lon, e.lat, e.lon), e.label.lower())
        return (0.0, e.label.lower())

    def contacts(self, now: float) -> list[CotEvent]:
        s = self.self_event()
        items = [e for e in self.events.values()
                 if e.uid != self.self_id and is_contact(e.kind) and e.expires > now]
        items.sort(key=lambda e: self._sort_key(e, s))
        return items

    def waypoints(self, now: float) -> list[CotEvent]:
        s = self.self_event()
        items = [e for e in self.events.values()
                 if e.uid != self.self_id and e.kind in WAYPOINT_KINDS and e.expires > now]
        items.sort(key=lambda e: self._sort_key(e, s))
        return items

    def selectable(self, now: float) -> list[CotEvent]:
        return self.contacts(now) + self.waypoints(now)

    def dist_bearing(self, e: CotEvent | None, now: float = 0.0) -> tuple[float | None, float | None]:
        s = self.self_event()
        if e is None or s is None or e.uid == self.self_id:
            return None, None
        return (haversine_m(s.lat, s.lon, e.lat, e.lon),
                bearing_deg(s.lat, s.lon, e.lat, e.lon))

    def summary(self, now: float) -> list[tuple[str, str, str, str, str]]:
        """Rows of (kind, label, distance, bearing, relative) for printing."""
        rows = []
        for e in self.contacts(now) + self.waypoints(now):
            d, b = self.dist_bearing(e, now)
            h = self.heading()
            rel = fmt_rel(relative_deg(b, h)) if (b is not None and h is not None) else "--"
            rows.append((e.kind, e.label, fmt_dist(d) if d is not None else "--",
                         fmt_bearing(b) if b is not None else "--", rel))
        return rows


# ---------------------------------------------------------------- watch text
def card_overview(pic: Picture, cfg, now: float) -> tuple[str, str]:
    s = pic.self_event()
    contacts, wps = pic.contacts(now), pic.waypoints(now)
    if s is None and not contacts and not wps:
        return "NO ATAK DATA", "listening for CoT"
    hdg = "--"
    if s is not None and s.course is not None:
        hdg = f"{int(round(s.course)) % 360:03d}°{compass(s.course)}"
    line1 = f"HDG {hdg}  {len(contacts)} CTS {len(wps)} WP"
    if contacts:
        c = contacts[0]
        d, b = pic.dist_bearing(c, now)
        line2 = (f"NEAR {short(c.label, 10)} {fmt_dist(d)} {fmt_bearing(b)}"
                 if d is not None else f"NEAR {short(c.label, 16)}")
    elif wps:
        w = wps[0]
        d, b = pic.dist_bearing(w, now)
        line2 = (f"NEAR {short(w.label, 10)} {fmt_dist(d)} {fmt_bearing(b)}"
                 if d is not None else f"NEAR {short(w.label, 16)}")
    else:
        line2 = f"NO CONTACTS  {s.lat:.4f} {s.lon:.4f}" if s is not None else "NO CONTACTS"
    return clip(line1, 64), clip(line2, 64)


def card_nav(pic: Picture, cfg, now: float, selected_uid: str | None) -> tuple[str, str]:
    e = pic.events.get(selected_uid) if selected_uid else None
    if e is None:
        return card_overview(pic, cfg, now)
    s = pic.self_event()
    d, b = pic.dist_bearing(e, now)
    prefix = "WP " if e.kind == "waypoint" else ("MK " if e.kind == "marker" else ("! " if e.kind == "hostile" else ""))
    line1 = f"{prefix}{short(e.label, 12)} {fmt_dist(d) if d is not None else '--'} {fmt_bearing(b) if b is not None else '--'}"
    if d is None:
        return clip(line1, 64), clip("NO SELF POSITION", 64)
    parts: list[str] = []
    if s is not None and s.course is not None and b is not None:
        parts.append(f"REL {fmt_rel(relative_deg(b, s.course))}")
    if e.kind in WAYPOINT_KINDS:
        parts.append(f"ARR {fmt_dist(cfg.arrive_m)}")
    elif e.battery is not None:
        parts.append(f"BAT {e.battery}%")
    if e.speed is not None:
        parts.append(f"{e.speed:.1f}m/s")
    if e.role:
        parts.append(short(e.role, 10))
    if not parts:
        parts.append(e.kind.upper())
    return clip(line1, 64), clip("  ".join(parts), 64)


def card_lines(pic: Picture, cfg, now: float, screen: str, selected_uid: str | None) -> tuple[str, str]:
    if screen == "nav" and selected_uid:
        return card_nav(pic, cfg, now, selected_uid)
    return card_overview(pic, cfg, now)


def roster_rows(pic: Picture, now: float, limit: int = 20) -> list[tuple[str, str]]:
    """Contacts screen payload: name (32 B) + detail (25 B), nearest first."""
    rows: list[tuple[str, str]] = []
    for e in pic.contacts(now) + pic.waypoints(now):
        d, b = pic.dist_bearing(e, now)
        if e.kind == "waypoint":
            name = f"WP {e.label}"
        elif e.kind == "marker":
            name = f"MK {e.label}"
        elif e.kind == "hostile":
            name = f"! {e.label}"
        else:
            name = e.label
        detail = f"{fmt_dist(d)} {fmt_bearing(b)}" if d is not None else e.kind[:3].upper()
        rows.append((clip(name, 32), clip(detail, 25)))
        if len(rows) >= limit:
            break
    return rows


# ---------------------------------------------------------------- map renderer
COL_BG = (10, 14, 18)
COL_BAR = (16, 22, 28)
COL_GRID = (30, 46, 56)
COL_TEXT = (226, 238, 242)
COL_DIM = (128, 150, 162)
COL_SELF = (90, 225, 255)
COL_SELECTED = (255, 255, 255)
KIND_COLORS = {
    "friendly": (90, 220, 120),
    "hostile": (255, 90, 90),
    "neutral": (180, 190, 200),
    "unknown": (255, 200, 70),
    "pending": (255, 200, 70),
    "waypoint": (255, 160, 60),
    "marker": (190, 130, 255),
}

# Classic 5x7 column-bitmap font (bit 0 = top row, 5 columns per glyph).
FONT: dict[str, tuple[int, ...]] = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00), "!": (0x00, 0x00, 0x5F, 0x00, 0x00),
    "%": (0x23, 0x13, 0x08, 0x64, 0x62), "(": (0x00, 0x1C, 0x22, 0x41, 0x00),
    ")": (0x00, 0x41, 0x22, 0x1C, 0x00), "+": (0x08, 0x08, 0x3E, 0x08, 0x08),
    ",": (0x00, 0x50, 0x30, 0x00, 0x00), "-": (0x08, 0x08, 0x08, 0x08, 0x08),
    ".": (0x00, 0x60, 0x60, 0x00, 0x00), "/": (0x20, 0x10, 0x08, 0x04, 0x02),
    ":": (0x00, 0x36, 0x36, 0x00, 0x00), "<": (0x08, 0x14, 0x22, 0x41, 0x00),
    ">": (0x00, 0x41, 0x22, 0x14, 0x08), "?": (0x02, 0x01, 0x51, 0x09, 0x06),
    "0": (0x3E, 0x51, 0x49, 0x45, 0x3E), "1": (0x00, 0x42, 0x7F, 0x40, 0x00),
    "2": (0x42, 0x61, 0x51, 0x49, 0x46), "3": (0x21, 0x41, 0x45, 0x4B, 0x31),
    "4": (0x18, 0x14, 0x12, 0x7F, 0x10), "5": (0x27, 0x45, 0x45, 0x45, 0x39),
    "6": (0x3C, 0x4A, 0x49, 0x49, 0x30), "7": (0x01, 0x71, 0x09, 0x05, 0x03),
    "8": (0x36, 0x49, 0x49, 0x49, 0x36), "9": (0x06, 0x49, 0x49, 0x29, 0x1E),
    "A": (0x7E, 0x11, 0x11, 0x11, 0x7E), "B": (0x7F, 0x49, 0x49, 0x49, 0x36),
    "C": (0x3E, 0x41, 0x41, 0x41, 0x22), "D": (0x7F, 0x41, 0x41, 0x22, 0x1C),
    "E": (0x7F, 0x49, 0x49, 0x49, 0x41), "F": (0x7F, 0x09, 0x09, 0x09, 0x01),
    "G": (0x3E, 0x41, 0x49, 0x49, 0x7A), "H": (0x7F, 0x08, 0x08, 0x08, 0x7F),
    "I": (0x00, 0x41, 0x7F, 0x41, 0x00), "J": (0x20, 0x40, 0x41, 0x3F, 0x01),
    "K": (0x7F, 0x08, 0x14, 0x22, 0x41), "L": (0x7F, 0x40, 0x40, 0x40, 0x40),
    "M": (0x7F, 0x02, 0x0C, 0x02, 0x7F), "N": (0x7F, 0x04, 0x08, 0x10, 0x7F),
    "O": (0x3E, 0x41, 0x41, 0x41, 0x3E), "P": (0x7F, 0x09, 0x09, 0x09, 0x06),
    "Q": (0x3E, 0x41, 0x51, 0x21, 0x5E), "R": (0x7F, 0x09, 0x19, 0x29, 0x46),
    "S": (0x46, 0x49, 0x49, 0x49, 0x31), "T": (0x01, 0x01, 0x7F, 0x01, 0x01),
    "U": (0x3F, 0x40, 0x40, 0x40, 0x3F), "V": (0x1F, 0x20, 0x40, 0x20, 0x1F),
    "W": (0x3F, 0x40, 0x38, 0x40, 0x3F), "X": (0x63, 0x14, 0x08, 0x14, 0x63),
    "Y": (0x07, 0x08, 0x70, 0x08, 0x07), "Z": (0x61, 0x51, 0x49, 0x45, 0x43),
    "°": (0x00, 0x06, 0x09, 0x09, 0x06), "_": (0x40, 0x40, 0x40, 0x40, 0x40),
    "#": (0x14, 0x7F, 0x14, 0x7F, 0x14), "=": (0x14, 0x14, 0x14, 0x14, 0x14),
    "@": (0x3E, 0x41, 0x5D, 0x59, 0x4E), "*": (0x14, 0x08, 0x3E, 0x08, 0x14),
}


class Canvas:
    def __init__(self, size: int, bg: tuple[int, int, int]):
        self.n = size
        self.buf = bytearray(bytes(bg) * (size * size))

    def set(self, x: int, y: int, c: tuple[int, int, int]) -> None:
        if 0 <= x < self.n and 0 <= y < self.n:
            i = (y * self.n + x) * 3
            self.buf[i:i + 3] = bytes(c)

    def rect(self, x0: int, y0: int, x1: int, y1: int, c: tuple[int, int, int]) -> None:
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(self.n, x1), min(self.n, y1)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(c) * (x1 - x0)
        for y in range(y0, y1):
            i = (y * self.n + x0) * 3
            self.buf[i:i + len(row)] = row

    def disc(self, cx: int, cy: int, r: int, c: tuple[int, int, int]) -> None:
        for dy in range(-r, r + 1):
            dx = int(math.isqrt(max(0, r * r - dy * dy)))
            self.rect(cx - dx, cy + dy, cx + dx + 1, cy + dy + 1, c)

    def square(self, cx: int, cy: int, r: int, c: tuple[int, int, int]) -> None:
        self.rect(cx - r, cy - r, cx + r + 1, cy + r + 1, c)

    def diamond(self, cx: int, cy: int, r: int, c: tuple[int, int, int]) -> None:
        for dy in range(-r, r + 1):
            dx = r - abs(dy)
            self.rect(cx - dx, cy + dy, cx + dx + 1, cy + dy + 1, c)

    def line(self, x0: int, y0: int, x1: int, y1: int, c: tuple[int, int, int], width: int = 1) -> None:
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            if width <= 1:
                self.set(x0, y0, c)
            else:
                self.disc(x0, y0, width // 2, c)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def ring(self, cx: int, cy: int, r: int, c: tuple[int, int, int], width: int = 1) -> None:
        if r <= 0:
            return
        for y in range(max(0, cy - r - 1), min(self.n, cy + r + 2)):
            dy = y - cy
            outer_sq = r * r - dy * dy
            if outer_sq < 0:
                continue
            outer = int(math.isqrt(outer_sq))
            inner_sq = (r - width) ** 2 - dy * dy
            inner = int(math.isqrt(inner_sq)) if inner_sq > 0 else -1
            self.rect(cx + inner + 1, y, cx + outer + 1, y + 1, c)
            self.rect(cx - outer, y, cx - inner, y + 1, c)

    def png(self) -> bytes:
        n = self.n
        raw = bytearray()
        for y in range(n):
            raw.append(0)
            raw += self.buf[y * n * 3:(y + 1) * n * 3]

        def chunk(tag: bytes, data: bytes) -> bytes:
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
                + chunk(b"IEND", b""))


def text_width(text: str, scale: int = 1) -> int:
    return len(text) * 6 * scale - scale if text else 0


def draw_text(cv: Canvas, x: int, y: int, text: str, color: tuple[int, int, int],
              scale: int = 1, bg: tuple[int, int, int] | None = None) -> None:
    if bg is not None:
        cv.rect(x - 2, y - 2, x + text_width(text, scale) + 2, y + 7 * scale + 2, bg)
    cx = x
    for ch in text.upper():
        glyph = FONT.get(ch, FONT["?"])
        for col_i, bits in enumerate(glyph):
            for row_i in range(7):
                if bits & (1 << row_i):
                    if scale == 1:
                        cv.set(cx + col_i, y + row_i, color)
                    else:
                        cv.rect(cx + col_i * scale, y + row_i * scale,
                                cx + (col_i + 1) * scale, y + (row_i + 1) * scale, color)
        cx += 6 * scale


def _triangle(cv: Canvas, cx: int, cy: int, heading_deg: float, size: float,
              color: tuple[int, int, int]) -> None:
    th = math.radians(heading_deg)

    def pt(r: float, a: float) -> tuple[float, float]:
        return cx + r * math.sin(a), cy - r * math.cos(a)

    p1 = pt(size, th)
    p2 = pt(size * 0.72, th + math.radians(140))
    p3 = pt(size * 0.72, th + math.radians(220))
    minx = int(min(p1[0], p2[0], p3[0]))
    maxx = int(max(p1[0], p2[0], p3[0])) + 1
    miny = int(min(p1[1], p2[1], p3[1]))
    maxy = int(max(p1[1], p2[1], p3[1])) + 1

    def sign(ax, ay, bx, by, px, py):
        return (px - bx) * (ay - by) - (ax - bx) * (py - by)

    for y in range(miny, maxy + 1):
        for x in range(minx, maxx + 1):
            d1 = sign(p1[0], p1[1], p2[0], p2[1], x, y)
            d2 = sign(p2[0], p2[1], p3[0], p3[1], x, y)
            d3 = sign(p3[0], p3[1], p1[0], p1[1], x, y)
            if not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0)):
                cv.set(x, y, color)


def _nice_step(v: float) -> float:
    for step in (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000,
                 20000, 25000, 50000, 100000, 200000, 500000):
        if step >= v:
            return float(step)
    return 1_000_000.0


def render_map(pic: Picture, cfg, now: float, selected_uid: str | None = None,
               active: bool = False, size: int = MAP_SIZE) -> bytes:
    """Render the simplified tactical map to a size x size PNG (phone-side only)."""
    cv = Canvas(size, COL_BG)
    cx = cy = size // 2
    s = pic.self_event()
    contacts, wps = pic.contacts(now), pic.waypoints(now)
    items = contacts + wps
    if s is not None:
        lat0, lon0 = s.lat, s.lon
    elif items:
        lat0, lon0 = items[0].lat, items[0].lon
    else:
        lat0, lon0 = 0.0, 0.0

    pts = [(e, *project(e.lat, e.lon, lat0, lon0)) for e in items]
    extent = max([math.hypot(x, y) for _, x, y in pts] + [100.0])
    view_m = max(150.0, extent * 1.18)
    scale = (size / 2 - 16) / view_m

    step = _nice_step(view_m / 2.4)
    r = step
    while r <= view_m * 1.02:
        cv.ring(cx, cy, int(round(r * scale)), COL_GRID, 1)
        r += step

    sel = next((p for p in pts if p[0].uid == selected_uid), None)
    if sel is not None:
        ex, ey = int(round(cx + sel[1] * scale)), int(round(cy - sel[2] * scale))
        cv.line(cx, cy, max(0, min(size - 1, ex)), max(0, min(size - 1, ey)), COL_DIM, 1)

    for e, x, y in pts:
        px = max(14, min(size - 15, int(round(cx + x * scale))))
        py = max(36, min(size - 40, int(round(cy - y * scale))))
        col = KIND_COLORS.get(e.kind, COL_DIM)
        if e.kind == "waypoint":
            cv.diamond(px, py, 7, col)
            cv.diamond(px, py, 3, COL_BG)
        elif e.kind == "marker":
            cv.square(px, py, 5, col)
            cv.square(px, py, 2, COL_BG)
        elif e.kind == "hostile":
            cv.diamond(px, py, 7, col)
            cv.line(px - 4, py - 4, px + 4, py + 4, COL_BG, 1)
            cv.line(px - 4, py + 4, px + 4, py - 4, COL_BG, 1)
        else:
            cv.disc(px, py, 6, col)
            cv.disc(px, py, 2, COL_BG)
        if e.uid == selected_uid:
            cv.ring(px, py, 11, COL_SELECTED, 2)
        label = short(e.label, 10)
        lx = px + 11 if px < size - 100 else px - 11 - text_width(label)
        ly = max(28, min(size - 40, py - 4))
        draw_text(cv, lx, ly, label, col, 1, bg=COL_BG)

    hdg = s.course if (s is not None and s.course is not None) else 0.0
    _triangle(cv, cx, cy, hdg, 13, COL_SELF)
    draw_text(cv, cx + 10, cy + 10, "YOU", COL_SELF, 1, bg=COL_BG)

    draw_text(cv, cx - 3, 30, "N", COL_DIM, 1, bg=COL_BG)
    cv.line(cx, 41, cx, 49, COL_DIM, 1)
    cv.line(cx, 41, cx - 3, 45, COL_DIM, 1)
    cv.line(cx, 41, cx + 3, 45, COL_DIM, 1)

    cv.rect(0, 0, size, 22, COL_BAR)
    left = (f"HDG {int(round(hdg)) % 360:03d}°{compass(hdg)}"
            if (s is not None and s.course is not None) else "HDG --")
    right = f"{len(contacts)} CTS {len(wps)} WP" + ("  ACT" if active else "")
    draw_text(cv, 8, 8, left, COL_TEXT, 1)
    draw_text(cv, size - 8 - text_width(right), 8, right, COL_TEXT if active else COL_DIM, 1)

    cv.rect(0, size - 22, size, size, COL_BAR)
    if sel is not None:
        e = sel[0]
        d, b = pic.dist_bearing(e, now)
        if d is not None:
            rel = ""
            if b is not None and s is not None and s.course is not None:
                rel = f" REL {fmt_rel(relative_deg(b, s.course))}"
            bottom = f"{short(e.label, 12)} {fmt_dist(d)} {fmt_bearing(b)}{rel}"
        else:
            bottom = f"{short(e.label, 12)} (NO SELF POSITION)"
    elif contacts:
        c = contacts[0]
        d, b = pic.dist_bearing(c, now)
        bottom = (f"NEAR {short(c.label, 12)} {fmt_dist(d)} {fmt_bearing(b)}"
                  if d is not None else f"{len(contacts)} CONTACTS")
    elif s is not None:
        bottom = f"NO CONTACTS  {s.lat:.4f} {s.lon:.4f}"
    else:
        bottom = "NO ATAK DATA"
    draw_text(cv, 8, size - 15, bottom, COL_TEXT, 1)
    rings = f"R {fmt_dist(step)}"
    draw_text(cv, size - 8 - text_width(rings), size - 15, rings, COL_DIM, 1)
    return cv.png()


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


def parse_contacts(body: bytes) -> list[tuple[str, str]]:
    rows = []
    for i in range(len(body) // 57):
        chunk = body[i * 57:(i + 1) * 57]
        rows.append((chunk[:32].rstrip(b"\x00").decode(), chunk[32:57].rstrip(b"\x00").decode()))
    return rows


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
        elif op == Op.CONTACTS:
            self.events.append(("roster", parse_contacts(payload)))
        elif op == Op.WEATHER:
            self.events.append(("weather", payload[111:143].rstrip(b"\x00").decode()))

    async def press(self, code: int) -> None:
        if self.on_button:
            self.on_button(code)

    def music(self) -> list[tuple]:
        return [e for e in self.events if e[0] == "music"]

    def buzzes(self) -> int:
        return sum(1 for e in self.events if e[0] == "buzz")

    def rosters(self) -> list[list[tuple[str, str]]]:
        return [e[1] for e in self.events if e[0] == "roster"]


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


class PrintWatch:
    """Stand-in watch that prints what would be sent (for `listen`, no hardware)."""

    def __init__(self) -> None:
        self.events: list[tuple] = []

    async def send(self, op, payload: bytes) -> None:
        if op == Op.MUSIC:
            t, a = parse_music(payload)
            self.events.append(("music", t, a))
            print(f"  [music]   {t}  |  {a}")
        elif op == Op.NOTIFY:
            t, b = parse_notification(payload)
            self.events.append(("notify", t, b))
            print(f"  [NOTIFY]  {t}: {b}")
        elif op == Op.FIND:
            self.events.append(("buzz",))
            print("  [buzz]")
        elif op == Op.CONTACTS:
            rows = parse_contacts(payload)
            self.events.append(("roster", rows))
            print(f"  [roster]  {len(rows)} rows")


# ---------------------------------------------------------------- bridge
@dataclass
class Cfg:
    idle_s: float = 30.0
    active_s: float = 2.0
    stale_s: float = 300.0
    arrive_m: float = 25.0
    alert_m: float = 300.0
    alert_cooldown_s: float = 300.0
    select_button: int = 1
    screen_button: int = 2
    active_button: int = 3
    back_button: int = 4
    max_roster: int = 20


class ScriptSource:
    """Yields scripted CoT batches. Delays ride the clock (virtual in tests)."""

    def __init__(self, steps: list[tuple[float, list[CotEvent]]], clock):
        self.steps = list(steps)
        self.clock = clock
        self.i = 0
        self.done = False

    async def next_batch(self, timeout: float) -> list[CotEvent]:
        if self.i >= len(self.steps):
            self.done = True
            return []
        delay, events = self.steps[self.i]
        self.i += 1
        if delay:
            await self.clock.sleep(delay)
        return list(events)


class _QueueProtocol(asyncio.DatagramProtocol):
    def __init__(self, queue: asyncio.Queue):
        self.queue = queue

    def datagram_received(self, data: bytes, addr) -> None:
        self.queue.put_nowait(data.decode("utf-8", "ignore"))


class CotUdpSource:
    """Listens for CoT XML datagrams (unicast or multicast)."""

    done = False

    def __init__(self, host: str = "0.0.0.0", port: int = 6969, multicast: str | None = None,
                 default_ttl: float = 300.0):
        self.host, self.port = host, port
        self.multicast = None if multicast is None or str(multicast).strip().lower() in ("", "off", "none", "0") else multicast
        self.default_ttl = default_ttl
        self.queue: asyncio.Queue | None = None
        self.transport = None

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue()
        if self.multicast:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", self.port))
            mreq = struct.pack("4sl", socket.inet_aton(self.multicast), socket.INADDR_ANY)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            sock.setblocking(False)
            self.transport, _ = await loop.create_datagram_endpoint(
                lambda: _QueueProtocol(self.queue), sock=sock)
        else:
            self.transport, _ = await loop.create_datagram_endpoint(
                lambda: _QueueProtocol(self.queue), local_addr=(self.host, self.port))

    async def next_batch(self, timeout: float) -> list[CotEvent]:
        events: list[CotEvent] = []
        assert self.queue is not None
        try:
            data = await asyncio.wait_for(self.queue.get(), timeout)
            events.extend(parse_cot(data, self.default_ttl))
            while True:
                try:
                    data = self.queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                events.extend(parse_cot(data, self.default_ttl))
        except asyncio.TimeoutError:
            pass
        return events

    async def close(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None


class Bridge:
    """Turns CoT events into watch frames + a phone-side map."""

    def __init__(self, cfg: Cfg, clock, watch, picture: Picture | None = None,
                 verbose: bool = True):
        self.cfg, self.clock, self.watch = cfg, clock, watch
        self.picture = picture or Picture(stale_s=cfg.stale_s)
        self.verbose = verbose
        self.screen = "overview"
        self.selected_uid: str | None = None
        self.active = False
        self.last_push: tuple[str, str] | None = None
        self.last_roster: tuple | None = None
        self.last_map: bytes | None = None
        self.map_bytes: bytes | None = None
        self.map_path: str | None = None
        self._primed = False
        self._arrived: set[str] = set()
        self._alert_at: dict[str, float] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    # -- interaction --------------------------------------------------------
    def on_button(self, code: int) -> None:
        changed = True
        if code == self.cfg.select_button:
            items = self.picture.selectable(self.clock.now())
            if items:
                ids = [e.uid for e in items]
                cur = ids.index(self.selected_uid) if self.selected_uid in ids else -1
                self.selected_uid = ids[(cur + 1) % len(ids)]
            self.screen = "nav"
            self.say(f"select {self.selected_uid}")
        elif code == self.cfg.screen_button:
            self.screen = "nav" if self.screen == "overview" else "overview"
            self.say(f"screen {self.screen}")
        elif code == self.cfg.active_button:
            self.active = not self.active
            self.say(f"active mode {'on' if self.active else 'off'}")
        elif code == self.cfg.back_button:
            self.screen, self.selected_uid = "overview", None
            self.say("back")
        else:
            changed = False
        if changed:
            self.last_push = None
            if self._loop is not None and self._loop.is_running():
                asyncio.run_coroutine_threadsafe(self.tick([]), self._loop)

    def say(self, msg: str) -> None:
        if self.verbose:
            print(f"[{self.clock.now():9.1f}] {msg}", flush=True)

    # -- output -------------------------------------------------------------
    async def push(self, track: str, artist: str) -> None:
        if self.last_push == (track, artist):
            return
        self.last_push = (track, artist)
        await self.watch.send(Op.MUSIC, p_music(track, artist))
        self.say(f"music: {track} | {artist}")

    async def notify(self, title: str, body: str, buzz: bool) -> None:
        await self.watch.send(Op.NOTIFY, p_notification(title, body))
        if buzz:
            await self.watch.send(Op.FIND, b"\x01")
        self.say(f"{title}: {body}" + (" [buzz]" if buzz else ""))

    async def alerts(self, now: float, lost: list[CotEvent]) -> None:
        for c in self.picture.contacts(now):
            if c.kind != "hostile":
                continue
            d, b = self.picture.dist_bearing(c, now)
            if d is None or d > self.cfg.alert_m:
                continue
            last = self._alert_at.get(c.uid)
            if last is not None and now - last < self.cfg.alert_cooldown_s:
                continue
            self._alert_at[c.uid] = now
            await self.notify("HOSTILE NEAR",
                              f"{short(c.label, 14)} {fmt_dist(d)} {fmt_bearing(b)}", buzz=True)
        for w in self.picture.waypoints(now):
            if w.kind != "waypoint" or w.uid in self._arrived:
                continue
            d, b = self.picture.dist_bearing(w, now)
            if d is not None and d <= self.cfg.arrive_m:
                self._arrived.add(w.uid)
                await self.notify("ARRIVED",
                                  f"{short(w.label, 14)} {fmt_dist(d)} {fmt_bearing(b)}", buzz=True)
        s = self.picture.self_event()
        for e in lost:
            if not is_contact(e.kind) or e.uid == self.picture.self_id:
                continue
            if s is not None:
                d = haversine_m(s.lat, s.lon, e.lat, e.lon)
                b = bearing_deg(s.lat, s.lon, e.lat, e.lon)
                body = f"{short(e.label, 12)} last {fmt_dist(d)} {fmt_bearing(b)}"
            else:
                body = short(e.label, 24)
            await self.notify("CONTACT LOST", body, buzz=False)

    def interval(self) -> float:
        return self.cfg.active_s if self.active else self.cfg.idle_s

    async def tick(self, events: list[CotEvent]) -> None:
        now = self.clock.now()
        for e in events:
            self.picture.ingest(e, now)
        lost = self.picture.prune(now)

        ids = [e.uid for e in self.picture.selectable(now)]
        if self.selected_uid not in ids:
            self.selected_uid = ids[0] if ids else None

        if self._primed:
            await self.alerts(now, lost)
        if events or self.picture.events:
            self._primed = True

        track, artist = card_lines(self.picture, self.cfg, now, self.screen, self.selected_uid)
        await self.push(track, artist)

        rows = roster_rows(self.picture, now, self.cfg.max_roster)
        if rows and tuple(rows) != self.last_roster:
            self.last_roster = tuple(rows)
            await self.watch.send(Op.CONTACTS, p_contacts(rows))
            self.say(f"roster: {len(rows)} rows")

        png = render_map(self.picture, self.cfg, now, self.selected_uid, self.active)
        if png != self.last_map:
            self.last_map = png
            self.map_bytes = png
            if self.map_path:
                Path(self.map_path).parent.mkdir(parents=True, exist_ok=True)
                Path(self.map_path).write_bytes(png)
                self.say(f"map: {self.map_path}")

    async def run(self, source) -> None:
        while True:
            events = await source.next_batch(self.interval())
            if getattr(source, "done", False) and not events:
                return
            await self.tick(events)


# ---------------------------------------------------------------- demo data
def base_events() -> list[CotEvent]:
    return [
        ev("SELF-1", "a-f-G-U-C", 34.0500, -118.2400, "ALPHA-1", course=45, speed=1.2, battery=87, role="Team Lead"),
        ev("VIPER-1", "a-f-G-U-C", 34.0525, -118.2360, "VIPER", course=220, speed=1.0, battery=76, role="Team Member"),
        ev("BRAVO-1", "a-f-G-U-C", 34.0470, -118.2440, "BRAVO", course=30, speed=0.4, battery=64, role="Team Member"),
        ev("RAVEN-1", "a-h-G", 34.0560, -118.2500, "RAVEN", course=120, speed=3.0),
        ev("LZ-1", "b-m-p-w", 34.0530, -118.2385, "LZ-1"),
        ev("OBJ-7", "b-m-p-s-p-i", 34.0480, -118.2350, "OBJ-7"),
    ]


DEMO_STEPS: list[tuple[float, list[CotEvent]]] = [
    (0.0, base_events()),
    (30.0, [
        ev("SELF-1", "a-f-G-U-C", 34.05285, -118.23855, "ALPHA-1", course=40, speed=0.9, battery=86, role="Team Lead"),
        ev("RAVEN-1", "a-h-G", 34.0522, -118.2405, "RAVEN", course=250, speed=2.5),
        ev("VIPER-1", "a-f-G-U-C", 34.0508, -118.2392, "VIPER", course=210, speed=1.0, battery=75, role="Team Member"),
    ]),
    (30.0, [
        ev("VIPER-1", "a-f-G-U-C", 34.0535, -118.2375, "VIPER", course=200, speed=0.8, battery=74, role="Team Member", ttl_s=100),
    ]),
    (90.0, [
        ev("BRAVO-1", "a-f-G-U-C", 34.0470, -118.2440, "BRAVO", course=35, speed=0.4, battery=63, role="Team Member"),
    ]),
    (20.0, []),
]


# ---------------------------------------------------------------- tests
class TestCot(unittest.TestCase):
    SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<event version="2.0" uid="VIPER-1" type="a-f-G-U-C" time="2026-12-21T22:00:00Z" start="2026-12-21T22:00:00Z" stale="2026-12-21T22:05:00Z" how="m-g">
  <point lat="34.0525" lon="-118.2360" hae="100.0" ce="10.0" le="5.0"/>
  <detail>
    <contact callsign="VIPER"/>
    <__group name="Cyan" role="Team Member"/>
    <track course="220.5" speed="1.4"/>
    <status battery="76"/>
    <remarks>holding north ridge</remarks>
  </detail>
</event>"""

    def test_parse_single(self):
        events = parse_cot(self.SAMPLE)
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual((e.uid, e.type, e.callsign), ("VIPER-1", "a-f-G-U-C", "VIPER"))
        self.assertAlmostEqual(e.lat, 34.0525)
        self.assertAlmostEqual(e.lon, -118.2360)
        self.assertAlmostEqual(e.course, 220.5)
        self.assertAlmostEqual(e.speed, 1.4)
        self.assertEqual(e.battery, 76)
        self.assertEqual((e.group, e.role), ("Cyan", "Team Member"))
        self.assertEqual(e.remarks, "holding north ridge")
        self.assertEqual(e.ttl_s, 300.0)
        self.assertEqual(e.kind, "friendly")

    def test_parse_multiple(self):
        text = self.SAMPLE + "\n" + self.SAMPLE.replace("VIPER-1", "BRAVO-1").replace("VIPER", "BRAVO")
        events = parse_cot(text)
        self.assertEqual([e.uid for e in events], ["VIPER-1", "BRAVO-1"])

    def test_bad_xml_skipped(self):
        broken = "<event uid='x' type='a-f'><point lat='1' lon='2'></event>"
        events = parse_cot(broken + self.SAMPLE)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].uid, "VIPER-1")

    def test_missing_detail_defaults(self):
        e = parse_cot("<event uid='w1' type='b-m-p-w'><point lat='34.0' lon='-118.0'/></event>")[0]
        self.assertEqual((e.callsign, e.course, e.battery, e.role), ("", None, None, ""))
        self.assertEqual(e.kind, "waypoint")
        self.assertEqual(e.label, "w1")

    def test_ttl_from_stale(self):
        xml = self.SAMPLE.replace("2026-12-21T22:05:00Z", "2026-12-21T22:02:00Z")
        self.assertEqual(parse_cot(xml)[0].ttl_s, 120.0)

    def test_classify(self):
        self.assertEqual(classify("a-f-G-U-C"), "friendly")
        self.assertEqual(classify("a-h-G"), "hostile")
        self.assertEqual(classify("a-n-G"), "neutral")
        self.assertEqual(classify("a-u-G"), "unknown")
        self.assertEqual(classify("b-m-p-w"), "waypoint")
        self.assertEqual(classify("b-m-p-w-GOTO"), "waypoint")
        self.assertEqual(classify("b-m-p-s-p-i"), "marker")
        self.assertEqual(classify("b-i-v"), "marker")
        self.assertEqual(classify("t-x-d-d"), "other")
        self.assertEqual(classify(""), "other")

    def test_notifications_and_garbage_ignored(self):
        self.assertEqual(parse_cot("not xml at all"), [])
        self.assertEqual(parse_cot(""), [])
        self.assertEqual(parse_cot("<event uid='x' type='a-f'></event>"), [])


class TestGeo(unittest.TestCase):
    def test_haversine_known(self):
        self.assertAlmostEqual(haversine_m(0, 0, 1, 0), 111194.9, delta=50)
        self.assertAlmostEqual(haversine_m(0, 0, 0, 1), 111194.9, delta=50)
        self.assertAlmostEqual(haversine_m(0, 0, 0, 1) * math.cos(math.radians(34.05)), 92190, delta=100)
        self.assertEqual(haversine_m(34.05, -118.24, 34.05, -118.24), 0.0)

    def test_bearing_cardinals(self):
        self.assertAlmostEqual(bearing_deg(0, 0, 1, 0), 0.0, places=3)
        self.assertAlmostEqual(bearing_deg(0, 0, 0, 1), 90.0, places=3)
        self.assertAlmostEqual(bearing_deg(0, 0, -1, 0), 180.0, places=3)
        self.assertAlmostEqual(bearing_deg(0, 0, 0, -1), 270.0, places=3)

    def test_compass(self):
        self.assertEqual(compass(0), "N")
        self.assertEqual(compass(45), "NE")
        self.assertEqual(compass(180), "S")
        self.assertEqual(compass(313), "NW")
        self.assertEqual(compass(359), "N")

    def test_relative(self):
        self.assertEqual(relative_deg(90, 90), 0.0)
        self.assertAlmostEqual(relative_deg(10, 350), 20.0)
        self.assertAlmostEqual(relative_deg(350, 10), -20.0)
        self.assertAlmostEqual(relative_deg(270, 0), -90.0)

    def test_formatting(self):
        self.assertEqual(fmt_dist(142.4), "142m")
        self.assertEqual(fmt_dist(999.6), "1000m")
        self.assertEqual(fmt_dist(1234), "1.2km")
        self.assertEqual(fmt_bearing(52.9), "053°NE")
        self.assertEqual(fmt_rel(-171.2), "L171°")
        self.assertEqual(fmt_rel(12.4), "R012°")

    def test_project(self):
        x, y = project(34.0510, -118.2390, 34.0500, -118.2400)
        self.assertAlmostEqual(y, 111.19, delta=0.2)
        self.assertAlmostEqual(x, 92.2, delta=0.2)

    def test_clip_utf8(self):
        self.assertEqual(clip("abcdef", 4), "abcd")
        self.assertEqual(clip("12°34", 4), "12°")  # never splits the degree sign


class TestPicture(unittest.TestCase):
    def make(self, **kw):
        return Picture(**kw)

    def test_self_by_uid_and_callsign(self):
        p = self.make(self_uid="SELF-1")
        for e in base_events():
            p.ingest(e, 100.0)
        self.assertEqual(p.self_event().label, "ALPHA-1")
        p2 = self.make(self_callsign="bravo")
        for e in base_events():
            p2.ingest(e, 100.0)
        self.assertEqual(p2.self_event().uid, "BRAVO-1")
        p3 = self.make()
        for e in base_events():
            p3.ingest(e, 100.0)
        self.assertEqual(p3.self_event().uid, "SELF-1")

    def test_contacts_sorted_and_excludes_self(self):
        p = self.make(self_uid="SELF-1")
        for e in base_events():
            p.ingest(e, 100.0)
        cs = p.contacts(100.0)
        self.assertEqual([c.uid for c in cs], ["VIPER-1", "BRAVO-1", "RAVEN-1"])
        self.assertEqual([w.uid for w in p.waypoints(100.0)], ["LZ-1", "OBJ-7"])

    def test_dist_bearing(self):
        p = self.make(self_uid="SELF-1")
        for e in base_events():
            p.ingest(e, 100.0)
        viper = p.events["VIPER-1"]
        d, b = p.dist_bearing(viper)
        self.assertAlmostEqual(d, 462, delta=2)
        self.assertAlmostEqual(b, 53, delta=1)

    def test_prune_returns_lost(self):
        p = self.make(self_uid="SELF-1")
        for e in base_events():
            p.ingest(e, 100.0)
        p.ingest(ev("VIPER-1", "a-f-G-U-C", 34.0508, -118.2392, "VIPER", ttl_s=10), 100.0)
        self.assertEqual(p.prune(105.0), [])
        lost = p.prune(111.0)
        self.assertEqual([e.uid for e in lost], ["VIPER-1"])
        self.assertNotIn("VIPER-1", p.events)
        self.assertEqual([c.uid for c in p.contacts(111.0)], ["BRAVO-1", "RAVEN-1"])

    def test_summary_rows(self):
        p = self.make(self_uid="SELF-1")
        for e in base_events():
            p.ingest(e, 100.0)
        rows = p.summary(100.0)
        self.assertEqual(rows[0][:2], ("friendly", "VIPER"))
        self.assertEqual(rows[0][2], "462m")
        self.assertEqual(rows[0][3], "053°NE")
        self.assertEqual(rows[0][4], "R008°")


class TestCards(unittest.TestCase):
    def setUp(self):
        self.cfg = Cfg()
        self.pic = Picture(self_uid="SELF-1")
        for e in base_events():
            self.pic.ingest(e, 100.0)

    def test_no_data(self):
        p = Picture()
        self.assertEqual(card_overview(p, self.cfg, 100.0), ("NO ATAK DATA", "listening for CoT"))

    def test_overview(self):
        t, a = card_overview(self.pic, self.cfg, 100.0)
        self.assertEqual(t, "HDG 045°NE  3 CTS 2 WP")
        self.assertEqual(a, "NEAR VIPER 462m 053°NE")

    def test_nav_contact(self):
        t, a = card_nav(self.pic, self.cfg, 100.0, "VIPER-1")
        self.assertEqual(t, "VIPER 462m 053°NE")
        self.assertIn("REL R008°", a)
        self.assertIn("BAT 76%", a)

    def test_nav_hostile(self):
        t, a = card_nav(self.pic, self.cfg, 100.0, "RAVEN-1")
        self.assertTrue(t.startswith("! RAVEN 1.1km 306°NW"))
        self.assertNotIn("BAT", a)

    def test_nav_waypoint(self):
        t, a = card_nav(self.pic, self.cfg, 100.0, "LZ-1")
        self.assertEqual(t, "WP LZ-1 361m 023°NNE")
        self.assertIn("ARR 25m", a)

    def test_nav_falls_back_to_overview(self):
        self.assertEqual(card_nav(self.pic, self.cfg, 100.0, None), card_overview(self.pic, self.cfg, 100.0))

    def test_roster(self):
        rows = roster_rows(self.pic, 100.0)
        self.assertEqual([r[0] for r in rows], ["VIPER", "BRAVO", "! RAVEN", "WP LZ-1", "MK OBJ-7"])
        self.assertEqual(rows[0][1], "462m 053°NE")

    def test_no_self_position(self):
        p = Picture()
        p.ingest(ev("W1", "b-m-p-w", 34.05, -118.24, "LZ"), 100.0)
        t, a = card_overview(p, self.cfg, 100.0)
        self.assertEqual(t, "HDG --  0 CTS 1 WP")
        self.assertEqual(a, "NEAR LZ")
        self.assertEqual(card_nav(p, self.cfg, 100.0, "W1")[1], "NO SELF POSITION")


class TestMap(unittest.TestCase):
    def test_png_header_and_size(self):
        pic = Picture(self_uid="SELF-1")
        for e in base_events():
            pic.ingest(e, 100.0)
        png = render_map(pic, Cfg(), 100.0, "VIPER-1")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        w, h = struct.unpack(">II", png[16:24])
        self.assertEqual((w, h), (MAP_SIZE, MAP_SIZE))

    def test_empty_and_single(self):
        png = render_map(Picture(), Cfg(), 100.0)
        self.assertEqual(struct.unpack(">II", png[16:24]), (MAP_SIZE, MAP_SIZE))
        pic = Picture(self_uid="SELF-1")
        pic.ingest(ev("SELF-1", "a-f-G-U-C", 34.05, -118.24, "ALPHA-1", course=45), 100.0)
        png2 = render_map(pic, Cfg(), 100.0)
        self.assertEqual(struct.unpack(">II", png2[16:24]), (MAP_SIZE, MAP_SIZE))

    def test_deterministic_and_changes(self):
        pic = Picture(self_uid="SELF-1")
        for e in base_events():
            pic.ingest(e, 100.0)
        a = render_map(pic, Cfg(), 100.0, "VIPER-1")
        b = render_map(pic, Cfg(), 100.0, "VIPER-1")
        c = render_map(pic, Cfg(), 100.0, "BRAVO-1")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_has_colored_pixels(self):
        pic = Picture(self_uid="SELF-1")
        for e in base_events():
            pic.ingest(e, 100.0)
        png = render_map(pic, Cfg(), 100.0, "VIPER-1")
        # decompress IDAT and confirm hostile red + self cyan are present
        idat = b""
        pos = 8
        while pos < len(png):
            ln = struct.unpack(">I", png[pos:pos + 4])[0]
            tag = png[pos + 4:pos + 8]
            if tag == b"IDAT":
                idat += png[pos + 8:pos + 8 + ln]
            pos += 12 + ln
        raw = zlib.decompress(idat)
        self.assertIn(bytes(KIND_COLORS["hostile"]), raw)
        self.assertIn(bytes(COL_SELF), raw)
        self.assertIn(bytes(KIND_COLORS["waypoint"]), raw)


class TestProtocol(unittest.TestCase):
    KEY = bytes(range(16))

    def test_aes_fips197(self):
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        pt = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(_enc_block(pt, _expand(key)).hex(), "69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual(_dec_block(bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a"), _expand(key)), pt)

    def test_frame_roundtrip_and_crc(self):
        frames = encode(Op.MUSIC, p_music("HDG 045°NE", "NEAR VIPER 462m"), self.KEY)
        self.assertEqual(len(frames), 1)
        self.assertEqual(decode(frames[0][HEADER:], self.KEY), p_music("HDG 045°NE", "NEAR VIPER 462m"))
        bad = bytearray(frames[0])
        bad[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            decode(bytes(bad[HEADER:]), self.KEY)

    def test_chunking_contacts(self):
        rows = [(f"CONTACT-{i}", f"{100 + i}m 0{i}0°NE") for i in range(20)]
        payload = p_contacts(rows)
        frames = encode(Op.CONTACTS, payload, self.KEY, mtu=23)
        self.assertGreater(len(frames), 5)
        joined = b"".join(decode(f[HEADER:], self.KEY) for f in frames)
        self.assertEqual(joined, payload)
        self.assertEqual(parse_contacts(joined), rows)

    def test_payloads(self):
        body = p_notification("HOSTILE NEAR", "RAVEN 249m 248°WSW", when=7)
        self.assertEqual(parse_notification(body), ("HOSTILE NEAR", "RAVEN 249m 248°WSW"))
        self.assertEqual(parse_music(p_music("0.12", "14 CPM")), ("0.12", "14 CPM"))
        self.assertEqual(len(p_contacts([("a", "b")] * 30)), 57 * 20)
        self.assertEqual(len(p_weather("x")), 199)


class TestSimWatch(unittest.IsolatedAsyncioTestCase):
    async def test_handshake_and_push(self):
        watch = SimWatch()
        await watch.pair()
        self.assertIsNotNone(watch.ak)
        await watch.send(Op.MUSIC, p_music("t", "a"))
        await watch.send(Op.CONTACTS, p_contacts([("VIPER", "462m 053°NE")]))
        self.assertEqual(watch.music()[0][1], "t")
        self.assertEqual(watch.rosters()[0][0][0], "VIPER")


class TestPipeline(unittest.IsolatedAsyncioTestCase):
    async def make(self, cfg: Cfg | None = None):
        watch, clock = SimWatch(), VirtualClock()
        await watch.pair()
        cfg = cfg or Cfg()
        pic = Picture(self_uid="SELF-1", stale_s=cfg.stale_s)
        bridge = Bridge(cfg, clock, watch, pic, verbose=False)
        watch.on_button = bridge.on_button
        return watch, clock, bridge

    async def test_no_data(self):
        watch, _, bridge = await self.make()
        await bridge.tick([])
        self.assertEqual(watch.music()[-1], ("music", "NO ATAK DATA", "listening for CoT"))

    async def test_initial_push_and_roster(self):
        watch, _, bridge = await self.make()
        await bridge.tick(base_events())
        self.assertEqual(watch.music()[-1], ("music", "HDG 045°NE  3 CTS 2 WP", "NEAR VIPER 462m 053°NE"))
        roster = watch.rosters()[-1]
        self.assertEqual([r[0] for r in roster], ["VIPER", "BRAVO", "! RAVEN", "WP LZ-1", "MK OBJ-7"])
        self.assertEqual(roster[0][1], "462m 053°NE")

    async def test_dedupe(self):
        watch, _, bridge = await self.make()
        await bridge.tick(base_events())
        n = len(watch.music())
        await bridge.tick([])
        await bridge.tick([])
        self.assertEqual(len(watch.music()), n)

    async def test_select_button_cycles_and_switches_to_nav(self):
        watch, _, bridge = await self.make()
        await bridge.tick(base_events())
        self.assertEqual(bridge.selected_uid, "VIPER-1")
        await watch.press(1)  # next item: BRAVO
        await bridge.tick([])
        self.assertEqual((bridge.screen, bridge.selected_uid), ("nav", "BRAVO-1"))
        self.assertTrue(watch.music()[-1][1].startswith("BRAVO 497m 228°SW"))
        seen = []
        for _ in range(4):
            await watch.press(1)
            await bridge.tick([])
            seen.append(bridge.selected_uid)
        self.assertEqual(seen, ["RAVEN-1", "LZ-1", "OBJ-7", "VIPER-1"])
        self.assertTrue(watch.music()[-1][1].startswith("VIPER 462m 053°NE"))

    async def test_screen_button_toggles(self):
        watch, _, bridge = await self.make()
        await bridge.tick(base_events())
        await watch.press(2)
        await bridge.tick([])
        self.assertEqual(bridge.screen, "nav")
        self.assertEqual(watch.music()[-1][1], "VIPER 462m 053°NE")
        await watch.press(2)
        await bridge.tick([])
        self.assertEqual(bridge.screen, "overview")
        self.assertEqual(watch.music()[-1][1], "HDG 045°NE  3 CTS 2 WP")

    async def test_active_button_changes_interval(self):
        _, _, bridge = await self.make()
        self.assertEqual(bridge.interval(), 30.0)
        await bridge.watch.press(3)
        self.assertTrue(bridge.active)
        self.assertEqual(bridge.interval(), 2.0)
        await bridge.watch.press(3)
        self.assertFalse(bridge.active)
        self.assertEqual(bridge.interval(), 30.0)

    async def test_back_button(self):
        _, _, bridge = await self.make()
        await bridge.tick(base_events())
        await bridge.watch.press(1)
        await bridge.tick([])
        await bridge.watch.press(4)
        await bridge.tick([])
        self.assertEqual((bridge.screen, bridge.selected_uid), ("overview", "VIPER-1"))

    async def test_unknown_button_ignored(self):
        watch, _, bridge = await self.make()
        await bridge.tick(base_events())
        n = len(watch.music())
        await watch.press(99)
        self.assertEqual((bridge.screen, bridge.selected_uid), ("overview", "VIPER-1"))
        self.assertEqual(len(watch.music()), n)

    async def test_initial_burst_suppresses_alerts(self):
        watch, _, bridge = await self.make()
        near_hostile = ev("RAVEN-1", "a-h-G", 34.0510, -118.2410, "RAVEN")
        await bridge.tick(base_events() + [near_hostile])
        self.assertEqual(watch.buzzes(), 0)
        self.assertFalse(any(e[0] == "notify" for e in watch.events))

    async def test_hostile_near_alert_and_cooldown(self):
        watch, clock, bridge = await self.make(Cfg(alert_cooldown_s=60.0))
        await bridge.tick(base_events())
        clock.advance(30)
        await bridge.tick([ev("RAVEN-1", "a-h-G", 34.0522, -118.2405, "RAVEN")])
        notes = [e for e in watch.events if e[0] == "notify"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0][1], "HOSTILE NEAR")
        self.assertTrue(notes[0][2].startswith("RAVEN 249m 349°"), notes[0][2])
        self.assertGreaterEqual(watch.buzzes(), 1)
        # cooldown: still near, no new alert
        clock.advance(30)
        await bridge.tick([ev("RAVEN-1", "a-h-G", 34.05225, -118.2405, "RAVEN")])
        self.assertEqual(len([e for e in watch.events if e[0] == "notify"]), 1)
        # after cooldown: alert again
        clock.advance(61)
        await bridge.tick([ev("RAVEN-1", "a-h-G", 34.0522, -118.2405, "RAVEN")])
        self.assertEqual([e[1] for e in watch.events if e[0] == "notify"], ["HOSTILE NEAR", "HOSTILE NEAR"])

    async def test_arrival_alert_once(self):
        watch, clock, bridge = await self.make()
        await bridge.tick(base_events())
        clock.advance(30)
        moved = ev("SELF-1", "a-f-G-U-C", 34.05285, -118.23855, "ALPHA-1", course=40)
        await bridge.tick([moved])
        notes = [e for e in watch.events if e[0] == "notify"]
        self.assertEqual([n[1] for n in notes], ["ARRIVED"])
        self.assertTrue(notes[0][2].startswith("LZ-1 17m 015°"))
        self.assertGreaterEqual(watch.buzzes(), 1)
        clock.advance(30)
        await bridge.tick([ev("SELF-1", "a-f-G-U-C", 34.05286, -118.23855, "ALPHA-1", course=40)])
        self.assertEqual(len([e for e in watch.events if e[0] == "notify"]), 1)

    async def test_contact_lost_notification(self):
        watch, clock, bridge = await self.make()
        await bridge.tick(base_events())
        clock.advance(30)
        await bridge.tick([ev("VIPER-1", "a-f-G-U-C", 34.0535, -118.2375, "VIPER", ttl_s=10)])
        buzzes = watch.buzzes()
        clock.advance(20)
        await bridge.tick([])
        notes = [e for e in watch.events if e[0] == "notify"]
        self.assertEqual([n[1] for n in notes], ["CONTACT LOST"])
        self.assertTrue(notes[0][2].startswith("VIPER last"))
        self.assertEqual(watch.buzzes(), buzzes)
        self.assertNotIn("VIPER-1", bridge.picture.events)
        roster = watch.rosters()[-1]
        self.assertNotIn("VIPER", [r[0] for r in roster])

    async def test_map_written(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "map.png")
            watch, _, bridge = await self.make()
            bridge.map_path = path
            await bridge.tick(base_events())
            self.assertTrue(os.path.exists(path))
            data = Path(path).read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", data[16:24]), (MAP_SIZE, MAP_SIZE))

    async def test_demo_script_end_to_end(self):
        watch, clock = SimWatch(), VirtualClock()
        await watch.pair()
        cfg = Cfg()
        bridge = Bridge(cfg, clock, watch, Picture(self_uid="SELF-1"), verbose=False)
        watch.on_button = bridge.on_button
        await bridge.run(ScriptSource(DEMO_STEPS, clock))
        notes = [e[1] for e in watch.events if e[0] == "notify"]
        self.assertEqual(notes, ["HOSTILE NEAR", "ARRIVED", "CONTACT LOST"])
        self.assertEqual(watch.buzzes(), 2)
        self.assertGreaterEqual(len(watch.music()), 4)
        self.assertGreaterEqual(len(watch.rosters()), 3)
        self.assertTrue(any("HDG 040°NE" in m[1] for m in watch.music()))


class TestScaffold(unittest.TestCase):
    def test_scaffold_copies_android_tree(self):
        import tempfile
        src = Path(__file__).resolve().parent / "android"
        if not src.is_dir():
            self.skipTest("android/ tree not present")
        with tempfile.TemporaryDirectory() as td:
            target = os.path.join(td, "out")
            self.assertEqual(cmd_scaffold(target), 0)
            self.assertTrue((Path(target) / "android" / "app" / "build.gradle.kts").is_file())
            self.assertNotEqual(cmd_scaffold(target), 0)  # refuses to overwrite


def cmd_test() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    print(f"\n{result.testsRun} tests, {len(result.failures)} failures, "
          f"{len(result.errors)} errors")
    return 0 if result.wasSuccessful() else 1


# ---------------------------------------------------------------- scaffold
def cmd_scaffold(target: str) -> int:
    src = Path(__file__).resolve().parent / "android"
    if not src.is_dir():
        print("android/ tree not found next to atakbridge.py (run from a clone of the repo)")
        return 1
    dst = Path(target)
    if dst.exists():
        print(f"refusing to overwrite {target}")
        return 1
    shutil.copytree(src, dst / "android")
    files = sum(1 for p in (dst / "android").rglob("*") if p.is_file())
    print(f"wrote {files} files under {dst / 'android'}")
    print(f"next: cd {dst / 'android'} && gradle wrapper && ./gradlew assembleDebug")
    return 0


# ---------------------------------------------------------------- cli
def cmd_render(args) -> int:
    text = ""
    for f in args.files:
        text += sys.stdin.read() if f == "-" else Path(f).read_text(encoding="utf-8")
    events = parse_cot(text, args.stale)
    if not events:
        print("no CoT events found")
        return 1
    cfg = Cfg(stale_s=args.stale, arrive_m=args.arrive, alert_m=args.alert)
    pic = Picture(self_uid=args.self, self_callsign=args.self, stale_s=args.stale)
    now = 1000.0
    for e in events:
        pic.ingest(e, now)
    sel = args.select or (pic.selectable(now)[0].uid if pic.selectable(now) else None)
    png = render_map(pic, cfg, now, sel, active=False)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_bytes(png)
    s = pic.self_event()
    print(f"self: {s.label if s else '--'}   events: {len(pic.events)}")
    print(f"{'KIND':<9} {'LABEL':<14} {'DIST':>7}  {'BRG':<9} REL")
    for kind, label, d, b, rel in pic.summary(now):
        print(f"{kind:<9} {label:<14} {d:>7}  {b:<9} {rel}")
    print("\nwatch cards:")
    print(f"  overview: {card_overview(pic, cfg, now)[0]}  |  {card_overview(pic, cfg, now)[1]}")
    nav = card_nav(pic, cfg, now, sel)
    print(f"  nav:      {nav[0]}  |  {nav[1]}")
    print(f"\nmap: {args.out}")
    return 0


async def _cmd_sim(args) -> int:
    watch, clock = SimWatch(), VirtualClock()
    cfg = Cfg(stale_s=args.stale, arrive_m=args.arrive, alert_m=args.alert)
    pic = Picture(self_uid=args.self, self_callsign=args.self, stale_s=args.stale)
    bridge = Bridge(cfg, clock, watch, pic, verbose=True)
    bridge.map_path = args.out
    watch.on_button = bridge.on_button
    await watch.pair()
    await bridge.run(ScriptSource(DEMO_STEPS, clock))
    print(f"\n{len(watch.events)} watch events, {watch.frames} frames")
    for event in watch.events:
        print("  ", event)
    return 0


async def _cmd_listen(args) -> int:
    cfg = Cfg(stale_s=args.stale, arrive_m=args.arrive, alert_m=args.alert)
    pic = Picture(self_uid=args.self, self_callsign=args.self, stale_s=args.stale)
    watch = PrintWatch()
    bridge = Bridge(cfg, RealClock(), watch, pic, verbose=True)
    bridge.map_path = args.out
    src = CotUdpSource(args.host, args.port, args.multicast, args.stale)
    await src.start()
    where = f" (multicast {src.multicast})" if src.multicast else " (unicast)"
    print(f"listening for CoT on udp {args.host}:{args.port}{where}", flush=True)
    print("ctrl-c to stop", flush=True)
    try:
        await bridge.run(src)
    finally:
        await src.close()
    return 0


async def _cmd_run(args, dump: bool = False) -> int:
    watch = SimWatch() if args.transport == "sim" else BleTransport()
    clock = VirtualClock() if args.transport == "sim" else RealClock()
    cfg = Cfg(stale_s=args.stale, arrive_m=args.arrive, alert_m=args.alert,
              idle_s=args.idle, active_s=args.active)
    pic = Picture(self_uid=args.self, self_callsign=args.self, stale_s=args.stale)
    bridge = Bridge(cfg, clock, watch, pic, verbose=args.transport == "sim" or dump)
    bridge.map_path = args.out
    if dump:
        def on_button(code: int) -> None:
            print(f"button {code}", flush=True)
            bridge.on_button(code)
        watch.on_button = on_button
    else:
        watch.on_button = bridge.on_button
    watch.on_state = lambda s: print(f"[state] {s}", flush=True)
    if not await watch.connect():
        print("watch not found")
        return 1
    await watch.pair()
    src = None
    if args.script == "demo":
        src = ScriptSource(DEMO_STEPS, clock)
    else:
        src = CotUdpSource(args.host, args.port, args.multicast, args.stale)
        await src.start()
        where = f" (multicast {src.multicast})" if src.multicast else " (unicast)"
        print(f"listening for CoT on udp {args.host}:{args.port}{where}", flush=True)
    bridge._loop = asyncio.get_running_loop()
    print("running, ctrl-c to stop", flush=True)
    try:
        await bridge.run(src)
        if args.transport == "sim":
            print(f"\n{len(watch.events)} watch events, {watch.frames} frames")
            for event in watch.events:
                print("  ", event)
    finally:
        if isinstance(src, CotUdpSource):
            await src.close()
        await watch.disconnect()
    return 0


def _add_source_args(p, host: str = "0.0.0.0", port: int = 6969,
                     multicast: str = "239.2.3.1") -> None:
    p.add_argument("--host", default=host, help="UDP bind address for unicast CoT")
    p.add_argument("--port", type=int, default=port, help="UDP port for CoT")
    p.add_argument("--multicast", default=multicast,
                   help='CoT multicast group; "off" for unicast only (default 239.2.3.1)')
    p.add_argument("--self", default=None, help="your ATAK callsign or CoT uid")
    p.add_argument("--out", default="map.png", help="where to write the rendered 466x466 map PNG")
    p.add_argument("--stale", type=float, default=300.0, help="seconds before a contact is lost")
    p.add_argument("--arrive", type=float, default=25.0, help="waypoint arrival radius, metres")
    p.add_argument("--alert", type=float, default=300.0, help="hostile-near alert radius, metres")


def main() -> int:
    ap = argparse.ArgumentParser(description="ATAK -> CMF Watch Pro 3 tactical companion")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("test")

    sim = sub.add_parser("sim", help="full pipeline against the simulated watch")
    sim.add_argument("--self", default="SELF-1")
    sim.add_argument("--out", default="map.png")
    sim.add_argument("--stale", type=float, default=300.0)
    sim.add_argument("--arrive", type=float, default=25.0)
    sim.add_argument("--alert", type=float, default=300.0)

    render = sub.add_parser("render", help="render a map PNG + watch cards from CoT file(s)")
    render.add_argument("files", nargs="+", help="CoT XML file(s), or - for stdin")
    render.add_argument("--self", default=None)
    render.add_argument("--select", default=None, help="uid of the item to highlight")
    render.add_argument("--out", default="map.png")
    render.add_argument("--stale", type=float, default=300.0)
    render.add_argument("--arrive", type=float, default=25.0)
    render.add_argument("--alert", type=float, default=300.0)

    listen = sub.add_parser("listen", help="print cards for CoT arriving over UDP (no watch)")
    _add_source_args(listen)

    run = sub.add_parser("run", help="real watch over BLE + CoT from UDP (or --script demo)")
    run.add_argument("--transport", choices=["ble", "sim"], default="ble")
    run.add_argument("--script", choices=["demo"], default=None)
    run.add_argument("--idle", type=float, default=30.0)
    run.add_argument("--active", type=float, default=2.0)
    _add_source_args(run)

    dump = sub.add_parser("dump", help="print raw watch media-button codes")
    _add_source_args(dump)

    scaffold = sub.add_parser("scaffold", help="copy the Android app tree to DIR/android")
    scaffold.add_argument("target")

    args = ap.parse_args()
    if args.cmd == "test":
        return cmd_test()
    if args.cmd == "scaffold":
        return cmd_scaffold(args.target)
    if args.cmd == "render":
        return cmd_render(args)
    if args.cmd == "sim":
        return asyncio.run(_cmd_sim(args))
    if args.cmd == "listen":
        try:
            return asyncio.run(_cmd_listen(args))
        except KeyboardInterrupt:
            return 0
    if args.cmd == "run":
        try:
            return asyncio.run(_cmd_run(args))
        except KeyboardInterrupt:
            return 0
    if args.cmd == "dump":
        print("press watch media buttons; codes print below", flush=True)
        ns = argparse.Namespace(transport="ble", script=None, host=args.host, port=args.port,
                                multicast=args.multicast, self=args.self, out=args.out,
                                stale=args.stale, arrive=args.arrive, alert=args.alert,
                                idle=30.0, active=2.0)
        try:
            return asyncio.run(_cmd_run(ns, dump=True))
        except KeyboardInterrupt:
            return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
