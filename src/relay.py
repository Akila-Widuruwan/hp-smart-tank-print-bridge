"""Raw print relay (TCP 9100) for the USB printer attached to this PC.

Listens on TCP 9100 (the standard "raw" / JetDirect port) and forwards every
incoming byte stream to a local pass-through print queue ("PrintRelay (Raw)",
Generic / Text Only driver, same USB port as the real printer).  This lets
Windows / Linux clients print to ``<pc-ip>:9100`` with no credentials and no
SMB sharing - useful when printer sharing is blocked (guest logons, cloned
Windows identities, ...).

No authentication is involved - intended for a trusted home LAN only.

Configuration (config.json next to this file, or environment variables):
    PRINTBRIDGE_DIR          working directory   (default C:\\ProgramData\\PrintRelay)
    PRINTBRIDGE_RAW_PRINTER  local queue name    (default "PrintRelay (Raw)")
    PRINTBRIDGE_RAW_PORT     listening port      (default 9100)
"""
import os
import json
import ctypes
import datetime
import socket
import socketserver
from ctypes import wintypes


def _load_config():
    base = os.environ.get("PRINTBRIDGE_DIR", r"C:\ProgramData\PrintRelay")
    cfg = {}
    try:
        with open(os.path.join(base, "config.json"), "r", encoding="utf-8") as f:
            cfg = json.load(f) or {}
    except Exception:
        cfg = {}
    return {
        "base": base,
        "printer": os.environ.get("PRINTBRIDGE_RAW_PRINTER") or cfg.get("raw_printer") or "PrintRelay (Raw)",
        "port": int(os.environ.get("PRINTBRIDGE_RAW_PORT") or cfg.get("raw_port") or 9100),
    }


_CFG = _load_config()
LOG = os.path.join(_CFG["base"], "relay.log")
PRINTER = _CFG["printer"]
PORT = _CFG["port"]


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)


class DOC_INFO_1(ctypes.Structure):
    _fields_ = [
        ("pDocName", wintypes.LPWSTR),
        ("pOutputFile", wintypes.LPWSTR),
        ("pDataType", wintypes.LPWSTR),
    ]


winspool.OpenPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.HANDLE), wintypes.LPVOID]
winspool.OpenPrinterW.restype = wintypes.BOOL
winspool.ClosePrinter.argtypes = [wintypes.HANDLE]
winspool.ClosePrinter.restype = wintypes.BOOL
winspool.StartDocPrinterW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(DOC_INFO_1)]
winspool.StartDocPrinterW.restype = wintypes.DWORD
winspool.EndDocPrinter.argtypes = [wintypes.HANDLE]
winspool.EndDocPrinter.restype = wintypes.BOOL
winspool.StartPagePrinter.argtypes = [wintypes.HANDLE]
winspool.StartPagePrinter.restype = wintypes.BOOL
winspool.EndPagePrinter.argtypes = [wintypes.HANDLE]
winspool.EndPagePrinter.restype = wintypes.BOOL
winspool.WritePrinter.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
winspool.WritePrinter.restype = wintypes.BOOL


def raw_print(data, job_name):
    h = wintypes.HANDLE()
    if not winspool.OpenPrinterW(PRINTER, ctypes.byref(h), None):
        raise OSError(ctypes.get_last_error(), "OpenPrinter failed")
    try:
        di = DOC_INFO_1(job_name, None, "RAW")
        if not winspool.StartDocPrinterW(h, 1, ctypes.byref(di)):
            raise OSError(ctypes.get_last_error(), "StartDocPrinter failed")
        try:
            if not winspool.StartPagePrinter(h):
                raise OSError(ctypes.get_last_error(), "StartPagePrinter failed")
            try:
                buf = ctypes.create_string_buffer(data, len(data))
                written = wintypes.DWORD(0)
                if not winspool.WritePrinter(h, buf, len(data), ctypes.byref(written)):
                    raise OSError(ctypes.get_last_error(), "WritePrinter failed")
                return written.value
            finally:
                winspool.EndPagePrinter(h)
        finally:
            winspool.EndDocPrinter(h)
    finally:
        winspool.ClosePrinter(h)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5.0)
        chunks = []
        while True:
            try:
                b = self.request.recv(65536)
            except socket.timeout:
                break
            except Exception:
                break
            if not b:
                break
            chunks.append(b)
        data = b"".join(chunks)
        peer = self.client_address[0]
        if not data:
            log("connection from %s with no data" % peer)
            return
        try:
            n = raw_print(data, "PrintRelay " + datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            log("job from %s: %d bytes received, %d bytes sent to printer" % (peer, len(data), n))
        except Exception as e:
            log("job from %s FAILED: %s" % (peer, e))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    log("relay starting on port %d" % PORT)
    try:
        with Server(("0.0.0.0", PORT), Handler) as srv:
            srv.serve_forever()
    except Exception as e:
        log("relay crashed: %s" % e)
        raise
