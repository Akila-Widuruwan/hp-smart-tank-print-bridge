#!/usr/bin/env python3
"""
AirPrint / IPP bridge for a USB-only printer attached to a Windows PC.

What it does
------------
* Runs an IPP print server on TCP 631 (AirPrint / IPP Everywhere compatible)
  that accepts print jobs from iOS / iPadOS and Android devices.
* Advertises itself on the LAN with a hand-rolled mDNS / DNS-SD responder
  (``_ipp._tcp`` plus the ``_universal._sub._ipp._tcp`` AirPrint subtype).
* Renders received PDF pages with PyMuPDF and prints them through the local
  Windows print queue with GDI, which works with HP V4 drivers that reject
  raw print data.

Configuration
-------------
Settings are read from ``<install dir>\\config.json`` (optional) and can be
overridden with environment variables:

    PRINTBRIDGE_DIR      working directory        (default: C:\\ProgramData\\PrintRelay)
    PRINTBRIDGE_PRINTER  Windows print queue name (default: HP Smart Tank 520_540 series)
    PRINTBRIDGE_NAME     Bonjour service name     (default: HP Smart Tank 520 (AKIZZZ))
    PRINTBRIDGE_HOST     mDNS host name           (default: akizzz-airprint.local.)
    PRINTBRIDGE_DPI      PDF rasterisation DPI    (default: 300)

Log file: <install dir>\\airprint.log
"""

import base64
import os
import re
import sys
import json
import time
import queue
import socket
import struct
import subprocess
import threading
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _load_config():
    base = os.environ.get("PRINTBRIDGE_DIR", r"C:\ProgramData\PrintRelay")
    cfg = {}
    try:
        with open(os.path.join(base, "config.json"), "r", encoding="utf-8") as f:
            cfg = json.load(f) or {}
    except Exception:
        cfg = {}

    def pick(env, key, default):
        return os.environ.get(env) or cfg.get(key) or default

    return {
        "base": base,
        "printer_name": pick("PRINTBRIDGE_PRINTER", "printer_name", "HP Smart Tank 520_540 series"),
        "service_name": pick("PRINTBRIDGE_NAME", "service_name", "HP Smart Tank 520 (AKIZZZ)"),
        "host_name": pick("PRINTBRIDGE_HOST", "host_name", "akizzz-airprint.local."),
        "uuid": pick("PRINTBRIDGE_UUID", "uuid", "6c1f7a52-3f0e-4d0e-9d0b-2f5a7c9e1a10"),
        "dpi": int(pick("PRINTBRIDGE_DPI", "print_dpi", 300)),
    }


_CFG = _load_config()
BASE = _CFG["base"]
LOG_PATH = os.path.join(BASE, "airprint.log")
JOBS_DIR = os.path.join(BASE, "jobs")

BRIDGE_VERSION = "1.2.1"
_IPP_READY = False
PRINTER_NAME = _CFG["printer_name"]
SERVICE_NAME = _CFG["service_name"]
HOST_NAME = _CFG["host_name"]
IPP_PORT = 631
SERVICE_UUID = _CFG["uuid"]
PRINT_DPI = _CFG["dpi"]

# Small printer glyph served at /icon-48.png and /icon-128.png and advertised in
# the IPP ``printer-icons`` attribute (embedded so deployment stays single-file).
ICON_PNG_48 = base64.b64decode(
    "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"
)
ICON_PNG_128 = base64.b64decode(
    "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"
)

_log_lock = threading.Lock()


def log(msg):
    try:
        os.makedirs(BASE, exist_ok=True)
        with _log_lock:
            try:
                if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 2 * 1024 * 1024:
                    os.replace(LOG_PATH, LOG_PATH + ".old")
            except Exception:
                pass
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# IPP constants
# ---------------------------------------------------------------------------

# delimiter tags
TAG_OPERATION = 0x01
TAG_JOB = 0x02
TAG_END = 0x03
TAG_PRINTER = 0x04

# value tags
V_UNSUPPORTED = 0x10
V_UNKNOWN = 0x12
V_NOVALUE = 0x13
V_INTEGER = 0x21
V_BOOLEAN = 0x22
V_ENUM = 0x23
V_DATETIME = 0x31
V_RESOLUTION = 0x32
V_RANGE = 0x33
V_TEXT = 0x41
V_NAME = 0x42
V_KEYWORD = 0x44
V_URI = 0x45
V_CHARSET = 0x47
V_NATURAL_LANG = 0x48
V_MIME = 0x49

# operations
OP_PRINT_JOB = 0x0002
OP_VALIDATE_JOB = 0x0004
OP_CREATE_JOB = 0x0005
OP_SEND_DOCUMENT = 0x0006
OP_CANCEL_JOB = 0x0008
OP_GET_JOB_ATTRIBUTES = 0x0009
OP_GET_JOBS = 0x000A
OP_GET_PRINTER_ATTRIBUTES = 0x000B
OP_CLOSE_JOB = 0x003B
OP_IDENTIFY_PRINTER = 0x003C

# job states
JOB_PENDING = 3
JOB_PROCESSING = 5
JOB_CANCELED = 7
JOB_ABORTED = 8
JOB_COMPLETED = 9

# status codes
OK = 0x0000
ERR_BAD_REQUEST = 0x0400
ERR_NOT_FOUND = 0x0406
ERR_DOC_FORMAT = 0x0409
ERR_OPERATION_NOT_SUPPORTED = 0x0501
ERR_INTERNAL = 0x0500


def _local_ipv4_addrs():
    """All IPv4 addresses currently assigned on this Windows PC via GetIpAddrTable.

    Pure ctypes (no netsh subprocess, locale-independent, instant).
    """
    import ctypes
    addrs = []
    try:
        iphlpapi = ctypes.windll.iphlpapi
        size = ctypes.c_ulong(0)
        iphlpapi.GetIpAddrTable(None, ctypes.byref(size), False)
        if not size.value:
            return []
        buf = (ctypes.c_byte * size.value)()
        if iphlpapi.GetIpAddrTable(ctypes.byref(buf), ctypes.byref(size), False) != 0:
            return []
        raw = ctypes.string_at(ctypes.byref(buf), size.value)
        count = int.from_bytes(raw[0:4], "little")
        # MIB_IPADDRROW: dwAddr (DWORD network byte order) is the first field;
        # row size is fixed at 20 bytes for 32-bit DWORDs and pointers in union.
        # MIB_IPADDRROW = 5 x DWORD + 2 x USHORT = 24 bytes on x86 and x64
        row_size = 24
        pos = 4
        for _ in range(count):
            if pos + 4 > len(raw):
                break
            addr = socket.inet_ntoa(raw[pos:pos + 4])
            if addr and not addr.startswith("127.") and not addr.startswith("169.254."):
                addrs.append(addr)
            pos += row_size
    except Exception:
        pass
    return addrs


_LAST_LAN_IP = [None]


def _pick_local_ip(candidates, preferred=None):
    """Choose a stable LAN IP from local addresses.

    Keeps the previously chosen IP while it still exists (so connecting a VPN
    never hijacks mDNS / advertised IPs), then prefers 192.168.x.x Wi-Fi nets.
    """
    cands = sorted(set(candidates))
    if not cands:
        return None
    if preferred in cands:
        return preferred
    for prefix in ("192.168.", "10.", "172."):
        for c in cands:
            if c.startswith(prefix):
                return c
    return cands[0]


def _usable_lan_ip(ip):
    return bool(ip) and not ip.startswith("127.") and not ip.startswith("169.254.")


def local_ip():
    """This PC's stable LAN IPv4 address, or None if Wi-Fi/LAN is not up yet.

    Never returns 127.0.0.1: announcing loopback over mDNS poisons phone caches
    (phones cache `host A 127.0.0.1` with TTL=120 and stop connecting to the PC).
    """
    cands = _local_ipv4_addrs()
    ip = _pick_local_ip(cands, _LAST_LAN_IP[0] if _usable_lan_ip(_LAST_LAN_IP[0]) else None)
    if _usable_lan_ip(ip):
        _LAST_LAN_IP[0] = ip
        return ip
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if _usable_lan_ip(ip):
                return ip
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# IPP request parsing
# ---------------------------------------------------------------------------

def parse_ipp(data):
    if len(data) < 8:
        raise ValueError("IPP message too short")
    major, minor = data[0], data[1]
    op = int.from_bytes(data[2:4], "big")
    reqid = int.from_bytes(data[4:8], "big")
    pos = 8
    groups = {}
    cur = None
    last_name = None
    n = len(data)
    while pos < n:
        tag = data[pos]
        pos += 1
        if tag == TAG_END:
            break
        if tag < 0x10:  # delimiter tag
            cur = tag
            groups.setdefault(cur, {})
            last_name = None
            continue
        if cur is None:
            raise ValueError("attribute before group tag")
        if pos + 2 > n:
            break
        nlen = int.from_bytes(data[pos:pos + 2], "big")
        pos += 2
        name = data[pos:pos + nlen].decode("utf-8", "replace")
        pos += nlen
        if pos + 2 > n:
            break
        vlen = int.from_bytes(data[pos:pos + 2], "big")
        pos += 2
        val = data[pos:pos + vlen]
        pos += vlen
        if nlen:
            last_name = name
            groups[cur].setdefault(name, []).append((tag, val))
        elif last_name:
            groups[cur].setdefault(last_name, []).append((tag, val))
    return {
        "major": major,
        "minor": minor,
        "op": op,
        "reqid": reqid,
        "groups": groups,
        "document": data[pos:],
    }


def g_str(groups, group, name, default=None):
    try:
        tag, val = groups[group][name][0]
        if tag in (V_NOVALUE, V_UNKNOWN, V_UNSUPPORTED):
            return default
        return val.decode("utf-8", "replace")
    except Exception:
        return default


def g_int(groups, group, name, default=None):
    try:
        tag, val = groups[group][name][0]
        if len(val) == 4:
            return int.from_bytes(val, "big", signed=True)
        return default
    except Exception:
        return default


def g_bool(groups, group, name, default=False):
    try:
        tag, val = groups[group][name][0]
        return val[:1] == b"\x01"
    except Exception:
        return default


# ---------------------------------------------------------------------------
# IPP response building
# ---------------------------------------------------------------------------

class IPPResponse:
    def __init__(self, reqid, status=OK, major=1, minor=1, allow=None):
        self._last_name = None
        self._group = None
        # ``allow``: optional set of lower-case attribute names to include in
        # the printer group (requested-attributes filtering); None = all.
        self._allow = allow
        self.buf = bytearray()
        self.buf += bytes([major, minor])
        self.buf += status.to_bytes(2, "big")
        self.buf += reqid.to_bytes(4, "big")
        self.group(TAG_OPERATION)
        self.attr(V_CHARSET, "attributes-charset", b"utf-8")
        self.attr(V_NATURAL_LANG, "attributes-natural-language", b"en")

    def group(self, tag):
        self.buf.append(tag)
        self._group = tag
        self._last_name = None

    def _skip(self, name):
        return (self._allow is not None and self._group == TAG_PRINTER
                and name not in self._allow)

    def attr(self, tag, name, value):
        if self._skip(name):
            return
        # IPP 1setOf encoding: subsequent values of the same attribute carry no name
        nb = b"" if name == self._last_name else name.encode("utf-8")
        self._last_name = name
        vb = value if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8")
        self.buf += bytes([tag])
        self.buf += len(nb).to_bytes(2, "big")
        self.buf += nb
        self.buf += len(vb).to_bytes(2, "big")
        self.buf += vb

    def int_attr(self, name, value, tag=V_INTEGER):
        self.attr(tag, name, int(value).to_bytes(4, "big", signed=True))

    def bool_attr(self, name, value):
        self.attr(V_BOOLEAN, name, b"\x01" if value else b"\x00")

    def range_attr(self, name, lo, hi):
        self.attr(V_RANGE, name, int(lo).to_bytes(4, "big") + int(hi).to_bytes(4, "big"))

    def res_attr(self, name, x, y):
        self.attr(V_RESOLUTION, name, int(x).to_bytes(4, "big") + int(y).to_bytes(4, "big") + b"\x03")

    def datetime_attr(self, name, ts=None):
        t = time.localtime(ts)
        val = (int(t.tm_year).to_bytes(2, "big") + bytes([t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec])
               + b"\x00" + b"+" + b"\x00" + b"\x00")
        self.attr(V_DATETIME, name, val)

    def _member_name(self, mname):
        mb = mname.encode("utf-8")
        self.buf += bytes([0x4A]) + (0).to_bytes(2, "big") + len(mb).to_bytes(2, "big") + mb

    def collection_attr(self, name, members):
        """members: list of (member_name, tag, value). value may be a list for a nested collection."""
        if name and self._skip(name):
            return
        nb = name.encode("utf-8")
        self.buf += bytes([0x34]) + len(nb).to_bytes(2, "big") + nb + (0).to_bytes(2, "big")
        for mname, tag, mval in members:
            self._member_name(mname)
            if isinstance(mval, list):
                self.collection_attr("", mval)
            else:
                if isinstance(mval, (bytes, bytearray)):
                    vb = bytes(mval)
                elif isinstance(mval, str):
                    vb = mval.encode("utf-8")
                else:
                    vb = int(mval).to_bytes(4, "big", signed=True)
                self.buf += bytes([tag]) + (0).to_bytes(2, "big") + len(vb).to_bytes(2, "big") + vb
        self.buf += bytes([0x37]) + (0).to_bytes(2, "big") + (0).to_bytes(2, "big")
        self._last_name = None

    def finish(self):
        self.buf.append(TAG_END)
        return bytes(self.buf)


def _media_col_members():
    return [
        ("media-size", None, [("x-dimension", V_INTEGER, 21000), ("y-dimension", V_INTEGER, 29700)]),
        ("media-bottom-margin", V_INTEGER, 0),
        ("media-left-margin", V_INTEGER, 0),
        ("media-right-margin", V_INTEGER, 0),
        ("media-top-margin", V_INTEGER, 0),
        ("media-source", V_KEYWORD, "main"),
        ("media-type", V_KEYWORD, "stationery"),
    ]


def build_printer_attributes(reqid, host, status=OK, major=1, minor=1, allow=None):
    r = IPPResponse(reqid, status, major, minor, allow)
    r.group(TAG_PRINTER)
    r.attr(V_URI, "printer-uri-supported", "ipp://%s/ipp/print" % host)
    r.attr(V_KEYWORD, "uri-security-supported", "none")
    r.attr(V_KEYWORD, "uri-authentication-supported", "none")
    r.attr(V_NAME, "printer-name", SERVICE_NAME)
    r.attr(V_TEXT, "printer-location", "")
    r.attr(V_TEXT, "printer-info", "HP Smart Tank 520 via AKIZZZ")
    r.attr(V_TEXT, "printer-make-and-model", "HP Smart Tank 520_540 series")
    # IPP spec: printer-dns-sd-name is nameWithoutLanguage (0x42), not text.
    # Android's Default Print Service looks it up with IPP_TAG_NAME.
    r.attr(V_NAME, "printer-dns-sd-name", SERVICE_NAME)
    r.attr(V_URI, "printer-uuid", "urn:uuid:%s" % SERVICE_UUID)
    r.attr(V_TEXT, "printer-device-id", "MFG:HP;MDL:Smart Tank 520 series;CMD:PDF,URF;")
    r.attr(V_URI, "printer-more-info", "http://%s/" % host)
    # printer-icons is a 1setOf URI; Android / Mopria style clients request it.
    for icon in ("icon-128.png", "icon-48.png"):
        r.attr(V_URI, "printer-icons", "http://%s/%s" % (host, icon))
    r.int_attr("printer-state", 3, tag=V_ENUM)
    r.attr(V_KEYWORD, "printer-state-reasons", "none")
    r.attr(V_TEXT, "printer-state-message", "")
    now = int(time.time())
    r.datetime_attr("printer-current-time", now)
    r.int_attr("printer-config-change-time", 1000)
    r.int_attr("printer-state-change-time", 1000)
    r.datetime_attr("printer-config-change-date-time", now)
    r.datetime_attr("printer-state-change-date-time", now)
    for v in ("1.1", "2.0"):
        r.attr(V_KEYWORD, "ipp-versions-supported", v)
    for op in (OP_PRINT_JOB, OP_VALIDATE_JOB, OP_CREATE_JOB, OP_SEND_DOCUMENT,
               OP_CANCEL_JOB, OP_GET_JOB_ATTRIBUTES, OP_GET_JOBS,
               OP_GET_PRINTER_ATTRIBUTES, OP_CLOSE_JOB, OP_IDENTIFY_PRINTER):
        r.int_attr("operations-supported", op, tag=V_ENUM)
    r.bool_attr("multiple-document-jobs-supported", True)
    r.attr(V_CHARSET, "charset-configured", "utf-8")
    for v in ("utf-8", "us-ascii"):
        r.attr(V_CHARSET, "charset-supported", v)
    r.attr(V_NATURAL_LANG, "natural-language-configured", "en")
    for v in ("en", "en-us"):
        r.attr(V_NATURAL_LANG, "generated-natural-language-supported", v)
    r.attr(V_MIME, "document-format-default", "application/pdf")
    for v in ("application/pdf", "image/urf", "application/octet-stream"):
        r.attr(V_MIME, "document-format-supported", v)
    for v in ("document-format", "document-format-device-id", "document-format-version",
              "document-natural-language", "document-source-application-name",
              "document-source-application-version", "document-source-os-name",
              "document-source-os-version"):
        r.attr(V_KEYWORD, "document-format-details-supported", v)
    r.bool_attr("printer-is-accepting-jobs", True)
    r.int_attr("queued-job-count", 0)
    r.attr(V_KEYWORD, "pdl-override-supported", "attempted")
    r.bool_attr("color-supported", True)
    r.range_attr("copies-supported", 1, 99)
    r.int_attr("copies-default", 1)
    r.attr(V_KEYWORD, "sides-default", "one-sided")
    r.attr(V_KEYWORD, "sides-supported", "one-sided")
    for v in ("iso_a4_210x297mm", "na_letter_8.5x11in", "na_legal_8.5x14in"):
        r.attr(V_KEYWORD, "media-supported", v)
    r.attr(V_KEYWORD, "media-default", "iso_a4_210x297mm")
    r.attr(V_KEYWORD, "media-ready", "iso_a4_210x297mm")
    r.collection_attr("media-col-default", _media_col_members())
    r.collection_attr("media-col-ready", _media_col_members())
    r.collection_attr("media-col-database", _media_col_members())
    for m in ("media-bottom-margin", "media-left-margin", "media-right-margin", "media-top-margin",
              "media-size", "media-source", "media-type"):
        r.attr(V_KEYWORD, "media-col-supported", m)
    r.int_attr("media-bottom-margin-supported", 0)
    r.int_attr("media-left-margin-supported", 0)
    r.int_attr("media-right-margin-supported", 0)
    r.int_attr("media-top-margin-supported", 0)
    r.res_attr("printer-resolution-default", PRINT_DPI, PRINT_DPI)
    r.res_attr("printer-resolution-supported", PRINT_DPI, PRINT_DPI)
    r.res_attr("printer-resolution-supported", 600, 600)
    r.int_attr("print-quality-default", 4, tag=V_ENUM)
    for v in (3, 4, 5):
        r.int_attr("print-quality-supported", v, tag=V_ENUM)
    r.int_attr("orientation-requested-default", 3, tag=V_ENUM)
    for v in (3, 4, 5, 6):
        r.int_attr("orientation-requested-supported", v, tag=V_ENUM)
    for v in ("V1.4", "CP1", "IS1", "W8", "SRGB24", "RS300", "RS600", "DM1"):
        r.attr(V_KEYWORD, "urf-supported", v)
    r.res_attr("pwg-raster-document-resolution-supported", 300, 300)
    r.res_attr("pwg-raster-document-resolution-supported", 600, 600)
    for v in ("sgray8", "srgb24"):
        r.attr(V_KEYWORD, "pwg-raster-document-type-supported", v)
    r.attr(V_KEYWORD, "pwg-raster-document-sheet-back", "normal")
    r.int_attr("printer-uptime", 1000)
    r.attr(V_KEYWORD, "compression-supported", "none")
    for v in ("copies", "media", "media-col", "sides", "print-quality", "orientation-requested",
              "printer-resolution", "document-format", "output-bin", "multiple-document-handling"):
        r.attr(V_KEYWORD, "job-creation-attributes-supported", v)
    for v in ("completed", "not-completed", "all"):
        r.attr(V_KEYWORD, "which-jobs-supported", v)
    r.bool_attr("job-ids-supported", True)
    r.attr(V_KEYWORD, "identify-actions-default", "none")
    for v in ("display", "sound"):
        r.attr(V_KEYWORD, "identify-actions-supported", v)
    r.attr(V_KEYWORD, "printer-kind", "document")
    r.attr(V_KEYWORD, "printer-kind", "photo")
    # --- attributes iOS explicitly queries on the job-template fetch ---
    for v in ("attributes-charset", "attributes-natural-language", "printer-uri", "job-name", "document-format"):
        r.attr(V_KEYWORD, "printer-mandatory-job-attributes", v)
    for v in ("main", "auto"):
        r.attr(V_KEYWORD, "media-source-supported", v)
    for v in ("stationery", "photographic", "envelope"):
        r.attr(V_KEYWORD, "media-type-supported", v)
    r.attr(V_KEYWORD, "print-color-mode-default", "color")
    for v in ("color", "monochrome", "auto"):
        r.attr(V_KEYWORD, "print-color-mode-supported", v)
    r.attr(V_KEYWORD, "print-scaling-default", "auto")
    for v in ("auto", "fit", "fill", "none"):
        r.attr(V_KEYWORD, "print-scaling-supported", v)
    r.attr(V_KEYWORD, "output-bin-default", "face-down")
    r.attr(V_KEYWORD, "output-bin-supported", "face-down")
    r.int_attr("finishings-default", 3, tag=V_ENUM)
    r.int_attr("finishings-supported", 3, tag=V_ENUM)
    r.bool_attr("job-account-id-supported", False)
    r.int_attr("document-password-supported", 0)
    r.range_attr("pdf-k-octets-supported", 0, 1048576)
    r.attr(V_KEYWORD, "jpeg-features-supported", "none")
    r.range_attr("jpeg-k-octets-supported", 0, 0)
    r.range_attr("jpeg-x-dimension-supported", 0, 0)
    r.range_attr("jpeg-y-dimension-supported", 0, 0)
    # input tray (1setOf collection)
    r.collection_attr("printer-input-tray", [
        ("input-tray-component", V_KEYWORD, "main"),
        ("media-name", V_NAME, "iso_a4_210x297mm"),
        ("media-type", V_KEYWORD, "stationery"),
        ("media-color", V_KEYWORD, "white"),
        ("input-tray-level", V_INTEGER, 100),
        ("input-tray-level-percent", V_INTEGER, 100),
    ])
    # ink supplies (marker-* attributes iOS asks for)
    for v in ("Black", "Cyan", "Magenta", "Yellow"):
        r.attr(V_NAME, "marker-names", v)
    for v in ("ink", "ink", "ink", "ink"):
        r.attr(V_KEYWORD, "marker-types", v)
    for v in ("#000000", "#00FFFF", "#FF00FF", "#FFFF00"):
        # marker-colors is octetString in the PWG spec, but Android's bips parser
        # only accepts it as nameWithoutLanguage (IPP_TAG_NAME) and silently
        # drops the whole marker set otherwise.
        r.attr(V_NAME, "marker-colors", v)
    for v in (100, 100, 100, 100):
        r.int_attr("marker-levels", v)
    for v in (100, 100, 100, 100):
        r.int_attr("marker-high-levels", v)
    for v in (5, 5, 5, 5):
        r.int_attr("marker-low-levels", v)
    return r.finish()


def job_attributes_into(r, job, host):
    r.attr(V_URI, "job-uri", "ipp://%s/jobs/%d" % (host, job["id"]))
    r.int_attr("job-id", job["id"])
    r.int_attr("job-state", job["state"], tag=V_ENUM)
    r.attr(V_KEYWORD, "job-state-reasons", job["reasons"])
    r.attr(V_NAME, "job-name", job["name"])
    r.attr(V_MIME, "document-format", job["format"])
    r.attr(V_URI, "job-printer-uri", "ipp://%s/ipp/print" % host)
    r.int_attr("job-priority", 50)
    r.int_attr("time-at-creation", job["created"], tag=V_INTEGER)
    r.int_attr("time-at-processing", job["created"], tag=V_INTEGER)
    r.int_attr("time-at-completed", job["completed"] or 0, tag=V_INTEGER)
    r.int_attr("job-k-octets", job["size"] // 1024)
    r.int_attr("number-of-documents", 1)
    r.int_attr("copies", job.get("copies", 1))
    r.attr(V_KEYWORD, "print-color-mode", job.get("color_mode", "color"))
    r.int_attr("orientation-requested", job.get("orientation", 3), tag=V_ENUM)
    r.attr(V_KEYWORD, "job-printer-state-message", "")


# ---------------------------------------------------------------------------
# Printing pipeline
# ---------------------------------------------------------------------------

def normalize_job_options(copies=1, color_mode="color", orientation=3):
    """Clamp and validate client-supplied job options into safe values."""
    try:
        copies = int(copies)
    except Exception:
        copies = 1
    copies = max(1, min(99, copies))
    if color_mode not in ("color", "monochrome"):
        color_mode = "color"
    try:
        orientation = int(orientation)
    except Exception:
        orientation = 3
    if orientation not in (3, 4, 5, 6):
        orientation = 3
    return {"copies": copies, "color_mode": color_mode, "orientation": orientation}


def job_options_from_groups(groups):
    """Extract copies / print-color-mode / orientation-requested from a TAG_JOB group."""
    kw = groups.get(TAG_JOB, {}) if groups else {}
    color_mode = g_str(groups, TAG_JOB, "print-color-mode", "color") if kw else "color"
    orientation = g_int(groups, TAG_JOB, "orientation-requested", 3) if kw else 3
    copies = g_int(groups, TAG_JOB, "copies", 1) if kw else 1
    return normalize_job_options(copies, color_mode, orientation)


def print_pdf_bytes(data, job_name, copies=1, color_mode="color", orientation=3):
    """Render a PDF and print each page through the HP queue using GDI.

    Honours copies, print-color-mode (monochrome) and orientation-requested
    (landscape rotates portrait pages by 90 degrees).
    """
    import pymupdf
    import win32ui
    import win32con
    from PIL import Image, ImageWin, ImageOps

    opts = normalize_job_options(copies, color_mode, orientation)
    copies, color_mode, orientation = opts["copies"], opts["color_mode"], opts["orientation"]
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        if doc.page_count == 0:
            raise RuntimeError("PDF has no pages")
        hdc = win32ui.CreateDC()
        hdc.CreatePrinterDC(PRINTER_NAME)
        try:
            horz = hdc.GetDeviceCaps(win32con.HORZRES)
            vert = hdc.GetDeviceCaps(win32con.VERTRES)
            log("GDI printable area: %dx%d px (copies=%d, color=%s, orientation=%d)" % (
                horz, vert, copies, color_mode, orientation))
            hdc.StartDoc("AirPrint: %s" % job_name)
            total = 0
            for copy_idx in range(copies):
                for idx, page in enumerate(doc):
                    pix = page.get_pixmap(dpi=PRINT_DPI, alpha=False)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    if color_mode == "monochrome":
                        img = ImageOps.grayscale(img).convert("RGB")
                    w, h = img.size
                    if orientation in (4, 5) and h > w:
                        img = img.transpose(Image.ROTATE_270)
                        w, h = img.size
                    scale = min(horz / float(w), vert / float(h))
                    dw, dh = max(1, int(w * scale)), max(1, int(h * scale))
                    x = (horz - dw) // 2
                    y = (vert - dh) // 2
                    hdc.StartPage()
                    ImageWin.Dib(img).draw(hdc.GetHandleOutput(), (x, y, x + dw, y + dh))
                    hdc.EndPage()
                    total += 1
                    log("  sheet %d (copy %d page %d) printed (%dx%d -> %dx%d)" % (
                        total, copy_idx + 1, idx + 1, w, h, dw, dh))
            hdc.EndDoc()
        finally:
            try:
                hdc.DeleteDC()
            except Exception:
                pass
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# Job store and worker
# ---------------------------------------------------------------------------

class JobStore:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}
        self.next_id = 1
        self.queue = queue.Queue()

    def create(self, name, fmt, host, options=None):
        opts = normalize_job_options(**(options or {}))
        with self.lock:
            jid = self.next_id
            self.next_id += 1
            job = {
                "id": jid,
                "name": name or ("AirPrint job %d" % jid),
                "format": fmt or "application/pdf",
                "state": JOB_PENDING,
                "reasons": "none",
                "created": int(time.time()),
                "completed": 0,
                "size": 0,
                "host": host,
                "copies": opts["copies"],
                "color_mode": opts["color_mode"],
                "orientation": opts["orientation"],
            }
            self.jobs[jid] = job
            return job

    def get(self, jid):
        with self.lock:
            return self.jobs.get(jid)

    def submit(self, jid, data):
        with self.lock:
            job = self.jobs.get(jid)
            if job is None:
                return False
            job["size"] = len(data)
        self.queue.put((jid, data))
        return True

    def update(self, jid, state, reasons):
        with self.lock:
            job = self.jobs.get(jid)
            if job is not None:
                job["state"] = state
                job["reasons"] = reasons
                if state in (JOB_COMPLETED, JOB_CANCELED, JOB_ABORTED):
                    job["completed"] = int(time.time())


STORE = JobStore()
_SEEN_REQATTRS = set()


def worker_loop():
    while True:
        jid, data = STORE.queue.get()
        job = STORE.get(jid)
        if job is None:
            continue
        with STORE.lock:
            if job["state"] == JOB_CANCELED:
                log("job %d was canceled, skipping" % jid)
                continue
            job["state"] = JOB_PROCESSING
            job["reasons"] = "job-printing"
        log("PRINT job %d '%s' %d bytes format=%s" % (jid, job["name"], len(data), job["format"]))
        try:
            os.makedirs(JOBS_DIR, exist_ok=True)
            with open(os.path.join(JOBS_DIR, "job-%d.bin" % jid), "wb") as f:
                f.write(data)
        except Exception:
            pass
        try:
            head = data[:8]
            if head.startswith(b"%PDF"):
                print_pdf_bytes(data, job["name"], job.get("copies", 1),
                                job.get("color_mode", "color"), job.get("orientation", 3))
            else:
                raise RuntimeError("unsupported document data (first bytes: %r)" % head)
            STORE.update(jid, JOB_COMPLETED, "job-completed-successfully")
            log("job %d COMPLETED" % jid)
        except Exception as exc:
            STORE.update(jid, JOB_ABORTED, "aborted-by-system")
            log("job %d FAILED: %s\n%s" % (jid, exc, traceback.format_exc()))


# ---------------------------------------------------------------------------
# IPP request handling
# ---------------------------------------------------------------------------

def resolve_job_id(groups, host):
    jid = g_int(groups, TAG_OPERATION, "job-id")
    if jid is None:
        jid = g_int(groups, TAG_JOB, "job-id")
    if jid is None:
        uri = g_str(groups, TAG_OPERATION, "job-uri")
        if uri:
            try:
                jid = int(uri.rstrip("/").rsplit("/", 1)[-1])
            except Exception:
                jid = None
    return jid


def classify_client(requested_attributes):
    """Best-effort name of the print client behind a Get-Printer-Attributes
    request.  Both Android print services are libcups based, so their
    ``requested-attributes`` list is the most reliable fingerprint:

    * HP Print Service Plugin asks for HP-proprietary extensions
      (``hp-color-working-spaces-supported``, ``printer-strings-uri``, ...).
    * Android's Default Print Service (bips) asks for ``printer-dns-sd-name``
      together with ``document-format-details-supported`` (34 attributes).
    """
    low = set(a.lower() for a in requested_attributes)
    if "hp-color-working-spaces-supported" in low or "printer-strings-uri" in low:
        return "HP Print Service Plugin"
    if "printer-dns-sd-name" in low and "document-format-details-supported" in low:
        return "Android Default Print Service (bips)"
    # Windows' inbox Microsoft IPP Class Driver asks for uri-authentication-supported
    # together with media-col-database / pwg-raster-document-type-supported.
    if "uri-authentication-supported" in low or "pwg-raster-document-type-supported" in low:
        return "Windows IPP Class Driver (Microsoft)"
    return None


def handle_ipp(data, host_header):
    try:
        req = parse_ipp(data)
    except Exception as exc:
        log("unparseable IPP request: %s" % exc)
        return IPPResponse(1, ERR_BAD_REQUEST).finish()

    op = req["op"]
    reqid = req["reqid"]
    groups = req["groups"]
    host = (host_header or "").strip() or ("%s:%d" % (local_ip(), IPP_PORT))
    major, minor = req["major"], req["minor"]
    log("IPP op=0x%04X reqid=%d from %s (v%d.%d)" % (op, reqid, host, major, minor))

    def resp(status=OK):
        return IPPResponse(reqid, status, major, minor)

    if op == OP_GET_PRINTER_ATTRIBUTES:
        try:
            ra = [v.decode("utf-8", "replace") for t, v in groups.get(TAG_OPERATION, {}).get("requested-attributes", [])]
        except Exception:
            ra = []
        key = tuple(sorted(ra))
        if key not in _SEEN_REQATTRS:
            _SEEN_REQATTRS.add(key)
            client = classify_client(ra)
            log("  requested-attributes (%d)%s: %s" % (
                len(ra), " [client: %s]" % client if client else "",
                ", ".join(ra) if ra else "(none)"))
        # Honour requested-attributes: return just the attributes asked for
        # ("all" / "printer-description" / empty list return everything).
        allow = None
        if ra:
            low = set(a.lower() for a in ra)
            if "all" not in low and "printer-description" not in low:
                allow = low
        return build_printer_attributes(reqid, host, OK, major, minor, allow)

    if op == OP_VALIDATE_JOB:
        fmt = g_str(groups, TAG_OPERATION, "document-format", "application/pdf")
        if fmt not in ("application/pdf", "application/octet-stream"):
            return resp(ERR_DOC_FORMAT).finish()
        return resp(OK).finish()

    if op == OP_PRINT_JOB:
        fmt = g_str(groups, TAG_OPERATION, "document-format", "application/pdf")
        name = g_str(groups, TAG_OPERATION, "job-name", "AirPrint")
        doc = req["document"]
        if not doc:
            return resp(ERR_BAD_REQUEST).finish()
        if not doc.startswith(b"%PDF"):
            log("Print-Job doc not PDF, format=%s first bytes=%r" % (fmt, doc[:8]))
            return resp(ERR_DOC_FORMAT).finish()
        job = STORE.create(name, "application/pdf", host, job_options_from_groups(groups))
        STORE.submit(job["id"], doc)
        r = resp(OK)
        r.group(TAG_JOB)
        job_attributes_into(r, job, host)
        return r.finish()

    if op == OP_CREATE_JOB:
        fmt = g_str(groups, TAG_OPERATION, "document-format", "application/pdf")
        name = g_str(groups, TAG_OPERATION, "job-name", "AirPrint")
        job = STORE.create(name, fmt, host, job_options_from_groups(groups))
        r = resp(OK)
        r.group(TAG_JOB)
        job_attributes_into(r, job, host)
        return r.finish()

    if op == OP_SEND_DOCUMENT:
        jid = resolve_job_id(groups, host)
        job = STORE.get(jid)
        if job is None:
            return resp(ERR_NOT_FOUND).finish()
        last = g_bool(groups, TAG_OPERATION, "last-document", True)
        if groups.get(TAG_JOB):
            job.update(job_options_from_groups(groups))
        doc = req["document"]
        log("Send-Document job=%s last=%s bytes=%d" % (jid, last, len(doc)))
        if doc and not doc.startswith(b"%PDF"):
            log("Send-Document doc not PDF, first bytes=%r" % doc[:8])
            STORE.update(jid, JOB_ABORTED, "aborted-by-system")
            return resp(ERR_DOC_FORMAT).finish()
        if doc:
            job["pending_data"] = doc
            job["format"] = "application/pdf"
        if last:
            STORE.submit(jid, job.get("pending_data", b""))
        r = resp(OK)
        r.group(TAG_JOB)
        job_attributes_into(r, STORE.get(jid), host)
        return r.finish()

    if op == OP_CLOSE_JOB:
        jid = resolve_job_id(groups, host)
        job = STORE.get(jid)
        if job is None:
            return resp(ERR_NOT_FOUND).finish()
        STORE.submit(jid, job.get("pending_data", b""))
        return resp(OK).finish()

    if op == OP_GET_JOB_ATTRIBUTES:
        jid = resolve_job_id(groups, host)
        job = STORE.get(jid)
        if job is None:
            return resp(ERR_NOT_FOUND).finish()
        r = resp(OK)
        r.group(TAG_JOB)
        job_attributes_into(r, job, host)
        return r.finish()

    if op == OP_GET_JOBS:
        r = resp(OK)
        with STORE.lock:
            jobs = list(STORE.jobs.values())
        for job in jobs:
            r.group(TAG_JOB)
            job_attributes_into(r, job, host)
        return r.finish()

    if op == OP_CANCEL_JOB:
        jid = resolve_job_id(groups, host)
        job = STORE.get(jid)
        if job is None:
            return resp(ERR_NOT_FOUND).finish()
        if job["state"] in (JOB_PENDING, JOB_PROCESSING):
            STORE.update(jid, JOB_CANCELED, "job-canceled-by-user")
        return resp(OK).finish()

    if op == OP_IDENTIFY_PRINTER:
        return resp(OK).finish()

    return resp(ERR_OPERATION_NOT_SUPPORTED).finish()


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

class IPPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AirPrintBridge/1.0"
    sys_version = ""

    def log_message(self, fmt, *args):
        log("HTTP %s %s" % (self.address_string(), fmt % args))

    def _read_body(self):
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            chunks = []
            while True:
                line = self.rfile.readline()
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    size = int(line.split(b";")[0], 16)
                except ValueError:
                    break
                if size == 0:
                    while True:
                        l = self.rfile.readline()
                        if l in (b"\r\n", b"\n", b""):
                            break
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.read(2)  # trailing CRLF
            return b"".join(chunks)
        length = self.headers.get("Content-Length")
        if length:
            try:
                return self.rfile.read(int(length))
            except ValueError:
                return b""
        return b""

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/icon-48.png", "/icon-128.png"):
            body = ICON_PNG_48 if path.endswith("48.png") else ICON_PNG_128
            self._send(200, "image/png", body)
            return
        if path == "/favicon.ico":
            self._send(200, "image/png", ICON_PNG_48)
            return
        ip_now = local_ip() or "0.0.0.0"
        body = (
            "AirPrint / IPP bridge v%s running on %s\n"
            "Printer: %s\n"
            "IPP URI: http://%s:%d/ipp/print\n"
            % (BRIDGE_VERSION, ip_now, SERVICE_NAME, ip_now, IPP_PORT)
        ).encode("utf-8")
        self._send(200, "text/plain; charset=utf-8", body)

    def do_POST(self):
        started = time.time()
        ua = self.headers.get("User-Agent") or "-"
        log("HTTP request from %s:%d: %s %s (len=%s, te=%s, ua=%s)" % (
            self.address_string(), self.client_address[1], self.command, self.path,
            self.headers.get("Content-Length"), self.headers.get("Transfer-Encoding"), ua))
        body = self._read_body()
        try:
            resp = handle_ipp(body, self.headers.get("Host"))
        except Exception:
            log("IPP handler crashed:\n" + traceback.format_exc())
            resp = IPPResponse(1, ERR_INTERNAL).finish()
        self._send(200, "application/ipp", resp)
        log("  -> %d bytes in %.0f ms (ua=%s)" % (len(resp), (time.time() - started) * 1000.0, ua))


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def get_request(self):
        sock, addr = super().get_request()
        log("TCP connect from %s:%d" % (addr[0], addr[1]))
        return sock, addr

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, ConnectionResetError):
            return
        log("HTTP connection error from %s:\n%s" % (client_address[0], traceback.format_exc()))


# ---------------------------------------------------------------------------
# Bonjour / mDNS responder (hand-rolled so the AirPrint subtype record is exact)
# ---------------------------------------------------------------------------

MDNS_GROUP = "224.0.0.251"
MDNS_PORT = 5353
DNS_A = 1
DNS_PTR = 12
DNS_TXT = 16
DNS_SRV = 33
DNS_AAAA = 28
DNS_NSEC = 47
DNS_ANY = 255
DNS_TTL = 120

INSTANCE_NAME = "%s._ipp._tcp.local" % SERVICE_NAME
HOST_FQDN = HOST_NAME.rstrip(".")


def enc_name(name):
    out = bytearray()
    for label in name.rstrip(".").split("."):
        b = label.encode("utf-8")
        out.append(len(b))
        out += b
    out.append(0)
    return bytes(out)


def dec_name(data, pos):
    labels = []
    end = pos
    jumped = False
    seen = 0
    while pos < len(data) and seen < 64:
        seen += 1
        l = data[pos]
        if l == 0:
            pos += 1
            break
        if (l & 0xC0) == 0xC0:
            if pos + 1 >= len(data):
                break
            if not jumped:
                end = pos + 2
                jumped = True
            pos = ((l & 0x3F) << 8) | data[pos + 1]
            continue
        labels.append(data[pos + 1:pos + 1 + l].decode("utf-8", "replace"))
        pos += 1 + l
    return ".".join(labels), (end if jumped else pos)


class MDNSResponder(threading.Thread):
    """Minimal mDNS responder for one AirPrint printer."""

    def __init__(self, ip):
        super().__init__(daemon=True, name="mdns")
        self.ip = ip
        self.running = True
        self.sock = None
        self._last_log = {}

    # ---- record builders ----
    # ``legacy`` = reply to a query from a non-5353 source port (RFC 6762 s6.7:
    # no cache-flush bit, question echoed, query ID copied). TTL stays at
    # DNS_TTL on purpose: caching clients like Android's print service remove
    # the printer from their list when a short (10 s) TTL expires before their
    # next browse query, which makes the entry flicker.
    def _ptr(self, name, target, ttl=DNS_TTL, legacy=False):
        t = enc_name(target)
        return enc_name(name) + struct.pack("!HHIH", DNS_PTR, 1, ttl, len(t)) + t

    def _srv(self, name, target, port, ttl=DNS_TTL, legacy=False):
        r = struct.pack("!HHH", 0, 0, port) + enc_name(target)
        return enc_name(name) + struct.pack("!HHIH", DNS_SRV, 1 if legacy else 0x8001, ttl, len(r)) + r

    def _txt(self, name, strings, ttl=DNS_TTL, legacy=False):
        r = b"".join(bytes([len(s)]) + s for s in strings)
        return enc_name(name) + struct.pack("!HHIH", DNS_TXT, 1 if legacy else 0x8001, ttl, len(r)) + r

    def _a(self, name, ip, ttl=DNS_TTL, legacy=False):
        r = socket.inet_aton(ip)
        return enc_name(name) + struct.pack("!HHIH", DNS_A, 1 if legacy else 0x8001, ttl, len(r)) + r

    def _nsec(self, name, types, ttl=DNS_TTL, legacy=False):
        """RFC 6762 s6.1 negative response: NSEC proving which types exist at name."""
        bitmap = bytearray()
        for t in types:
            byte_i, bit_i = divmod(t, 8)
            if byte_i >= len(bitmap):
                bitmap.extend(b"\x00" * (byte_i + 1 - len(bitmap)))
            bitmap[byte_i] |= 0x80 >> bit_i
        r = enc_name(name) + bytes([0, len(bitmap)]) + bytes(bitmap)
        return enc_name(name) + struct.pack("!HHIH", DNS_NSEC, 1 if legacy else 0x8001, ttl, len(r)) + r

    def _txt_strings(self):
        props = {
            "txtvers": "1",
            "qtotal": "1",
            "rp": "ipp/print",
            "ty": SERVICE_NAME,
            "adminurl": "http://%s:%d/" % (self.ip, IPP_PORT),
            "note": "HP Smart Tank 520 via AKIZZZ",
            "pdl": "application/pdf,image/urf",
            "product": "(HP Smart Tank 520)",
            "URF": "DM3",
            "Color": "T",
            "Duplex": "F",
            "Scan": "F",
            "Fax": "F",
            "Copies": "T",
            "PaperMax": "legal-A4",
            "kind": "document,envelope,photo",
            "UUID": SERVICE_UUID,
            "priority": "0",
        }
        return [("%s=%s" % (k, v)).encode("utf-8") for k, v in props.items()]

    def _records(self, ttl=None):
        """All records describing the printer: PTRs (answers) + unique records (additional)."""
        t = DNS_TTL if ttl is None else ttl
        ptrs = [
            self._ptr("_ipp._tcp.local", INSTANCE_NAME, ttl=t),
            self._ptr("_universal._sub._ipp._tcp.local", INSTANCE_NAME, ttl=t),
            self._ptr("_services._dns-sd._udp.local", "_ipp._tcp.local", ttl=t),
        ]
        unique = [
            self._srv(INSTANCE_NAME, HOST_FQDN, IPP_PORT, ttl=t),
            self._txt(INSTANCE_NAME, self._txt_strings(), ttl=t),
            self._a(HOST_FQDN, self.ip, ttl=t),
        ]
        return ptrs, unique

    # ---- socket ----
    def open(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except Exception:
            pass
        s.bind(("", MDNS_PORT))
        mreq = socket.inet_aton(MDNS_GROUP) + socket.inet_aton(self.ip)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        s.settimeout(1.0)
        self.sock = s
        log("mDNS responder bound %s:%d (group %s)" % (self.ip, MDNS_PORT, MDNS_GROUP))

    def close(self):
        if self.running:
            try:
                self.send_goodbye()
            except Exception:
                pass
        self.running = False
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass

    # ---- sending ----
    def _send(self, packet, addr=None):
        try:
            self.sock.sendto(packet, addr if addr else (MDNS_GROUP, MDNS_PORT))
        except Exception:
            log("mDNS send failed:\n" + traceback.format_exc())

    def announce(self, ttl=None):
        ptrs, unique = self._records(ttl=ttl)
        pkt = struct.pack("!HHHHHH", 0, 0x8400, 0, len(ptrs), 0, len(unique)) + b"".join(ptrs) + b"".join(unique)
        self._send(pkt)

    def send_goodbye(self):
        """RFC 6762 s10.1 goodbye (TTL=0) so clients immediately flush cached records."""
        for _ in range(3):
            self.announce(ttl=0)
            time.sleep(0.15)

    # ---- receiving ----
    def run(self):
        try:
            self.open()
        except Exception:
            log("mDNS socket setup failed:\n" + traceback.format_exc())
            return
        last_announce = 0
        while self.running:
            now = time.time()
            if now - last_announce > 45:
                self.announce()
                last_announce = now
            try:
                data, addr = self.sock.recvfrom(9000)
            except socket.timeout:
                continue
            except OSError:
                if not self.running:
                    break
                time.sleep(0.5)
                continue
            try:
                self._handle_packet(data, addr)
            except Exception:
                log("mDNS packet error:\n" + traceback.format_exc())

    def _log_query(self, addr, qname, qtype, qu=False):
        key = (addr[0], qname, qtype)
        now = time.time()
        if now - self._last_log.get(key, 0) > 20:
            self._last_log[key] = now
            log("mDNS query from %s:%d: %s type %d%s" % (addr[0], addr[1], qname, qtype, " QU" if qu else ""))

    def _handle_packet(self, data, addr):
        if len(data) < 12:
            return
        qid, flags, qd, an, ns, ar = struct.unpack("!HHHHHH", data[:12])
        if flags & 0x8000:
            return  # a response, not a query
        if qd == 0:
            return
        pos = 12
        questions = []
        for _ in range(qd):
            qname, pos = dec_name(data, pos)
            if pos + 4 > len(data):
                break
            qtype, qclass = struct.unpack("!HH", data[pos:pos + 4])
            pos += 4
            questions.append((qname, qtype, qclass & 0x7FFF, bool(qclass & 0x8000)))
        legacy = addr[1] != MDNS_PORT
        ttl = DNS_TTL
        # Records are keyed by (owner, type) so a record is never emitted twice
        # (an answer always wins over the same record staged as an additional),
        # and every owner name uses the canonical spelling below, not the case
        # the querier happened to use.
        records = {}

        def put(rec, key, is_answer):
            prev = records.get(key)
            if prev is None or (is_answer and not prev[0]):
                records[key] = (is_answer, rec)

        instance_l = INSTANCE_NAME.lower()
        host_l = HOST_FQDN.lower()
        want_unicast = False
        for qname, qtype, qclass, qu in questions:
            ql = qname.lower().rstrip(".")
            self._log_query(addr, ql, qtype, qu)
            if qu:
                want_unicast = True
            if ql in ("_ipp._tcp.local", "_universal._sub._ipp._tcp.local") and qtype in (DNS_PTR, DNS_ANY):
                # PTR target must be the standard _ipp._tcp instance name (AirPrint subtype rule)
                owner = "_universal._sub._ipp._tcp.local" if ql.startswith("_universal") else "_ipp._tcp.local"
                put(self._ptr(owner, INSTANCE_NAME, ttl, legacy), (owner, DNS_PTR), True)
                put(self._srv(INSTANCE_NAME, HOST_FQDN, IPP_PORT, ttl, legacy), (instance_l, DNS_SRV), False)
                put(self._txt(INSTANCE_NAME, self._txt_strings(), ttl, legacy), (instance_l, DNS_TXT), False)
                put(self._a(HOST_FQDN, self.ip, ttl, legacy), (host_l, DNS_A), False)
            elif ql == "_services._dns-sd._udp.local" and qtype in (DNS_PTR, DNS_ANY):
                put(self._ptr("_services._dns-sd._udp.local", "_ipp._tcp.local", ttl, legacy),
                    ("_services._dns-sd._udp.local", DNS_PTR), True)
            elif ql == instance_l:
                if qtype in (DNS_SRV, DNS_ANY):
                    put(self._srv(INSTANCE_NAME, HOST_FQDN, IPP_PORT, ttl, legacy), (instance_l, DNS_SRV), True)
                    put(self._txt(INSTANCE_NAME, self._txt_strings(), ttl, legacy), (instance_l, DNS_TXT), False)
                    put(self._a(HOST_FQDN, self.ip, ttl, legacy), (host_l, DNS_A), False)
                elif qtype == DNS_TXT:
                    put(self._txt(INSTANCE_NAME, self._txt_strings(), ttl, legacy), (instance_l, DNS_TXT), True)
                    put(self._a(HOST_FQDN, self.ip, ttl, legacy), (host_l, DNS_A), False)
            elif ql == host_l and qtype in (DNS_A, DNS_ANY):
                put(self._a(HOST_FQDN, self.ip, ttl, legacy), (host_l, DNS_A), True)
            elif ql == host_l and qtype == DNS_AAAA:
                # No IPv6 address here: answer NOERROR + NSEC listing A only, so
                # resolvers (Android's) stop waiting for AAAA and use the A record.
                put(self._nsec(HOST_FQDN, (DNS_A, DNS_NSEC), ttl, legacy), (host_l, DNS_NSEC), True)
        answers = [rec for is_ans, rec in records.values() if is_ans]
        additionals = [rec for is_ans, rec in records.values() if not is_ans]
        if not answers:
            return
        key = ("reply", addr[0], questions[0][0].lower())
        now = time.time()
        if now - self._last_log.get(key, 0) > 20:
            self._last_log[key] = now
            asked = ", ".join(q[0] for q in questions)
            log("mDNS reply to %s:%d for [%s] (%d answers, %d additional, %s)" % (
                addr[0], addr[1], asked, len(answers), len(additionals),
                "legacy unicast" if legacy else ("multicast+unicast" if want_unicast else "multicast")))
        if legacy:
            # RFC 6762 s6.7 legacy unicast response: copy query ID, echo questions
            qsec = b"".join(enc_name(q[0]) + struct.pack("!HH", q[1], q[2]) for q in questions)
            pkt = (struct.pack("!HHHHHH", qid, 0x8400, len(questions), len(answers), 0, len(additionals))
                   + qsec + b"".join(answers) + b"".join(additionals))
            self._send(pkt, addr)
        else:
            # Always multicast (every resolver sees it, incl. Android's), plus
            # a unicast copy when the querier asked for one (QU bit).
            pkt = (struct.pack("!HHHHHH", 0, 0x8400, 0, len(answers), 0, len(additionals))
                   + b"".join(answers) + b"".join(additionals))
            self._send(pkt)
            if want_unicast:
                self._send(pkt, addr)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    log("=== AirPrint bridge starting (pid %d) ===" % os.getpid())

    threading.Thread(target=worker_loop, name="print-worker", daemon=True).start()

    server = None
    for attempt in range(30):
        try:
            server = ReusableHTTPServer(("0.0.0.0", IPP_PORT), IPPHandler)
            break
        except OSError as exc:
            log("port %d bind failed (%s), retry %d" % (IPP_PORT, exc, attempt + 1))
            time.sleep(2)
    if server is None:
        log("FATAL: could not bind port %d" % IPP_PORT)
        return 1
    threading.Thread(target=server.serve_forever, name="ipp-http", daemon=True).start()
    log("IPP server listening on 0.0.0.0:%d" % IPP_PORT)
    global _IPP_READY
    _IPP_READY = True

    # Never start mDNS on loopback (e.g. when the PC just booted and Wi-Fi has not
    # connected yet): wait until a real LAN IPv4 address is available.
    ip = local_ip()
    while not _usable_lan_ip(ip):
        log("No LAN IPv4 address yet (Wi-Fi connecting?); delaying mDNS until ready...")
        time.sleep(3)
        ip = local_ip()
    log("LAN IP for mDNS: %s" % ip)

    mdns = MDNSResponder(ip)
    mdns.start()

    last_ip = ip
    try:
        while True:
            time.sleep(10)
            cur = local_ip()
            if _usable_lan_ip(cur) and cur != last_ip:
                log("IP changed %s -> %s, restarting mDNS (with goodbye for old)" % (last_ip, cur))
                mdns.close()
                time.sleep(1)
                mdns = MDNSResponder(cur)
                mdns.start()
                last_ip = cur
    except KeyboardInterrupt:
        pass
    finally:
        _IPP_READY = False
        mdns.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
