#!/usr/bin/env python3
"""Print Bridge desktop application (single-file / PyInstaller entry point).

Combines the IPP + mDNS AirPrint bridge (airprint.py) and the raw TCP 9100
relay (relay.py) inside ONE executable, with a Windows system tray icon and a
small status window.  No Python installation is needed on the target PC.

Startup:
    PrintBridge.exe              show status window
    PrintBridge.exe --minimized  start minimized to the system tray (used by
                                 the Windows logon auto-start entry)
"""
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
import io

APP_VERSION = "1.2.1"
APP_NAME = "Print Bridge"
BASE_DIR = r"C:\ProgramData\PrintRelay"

# Ensure the embedded modules write logs/config to the shared directory and
# do so BEFORE importing them (they read PRINTBRIDGE_DIR at import time).
os.environ["PRINTBRIDGE_DIR"] = BASE_DIR

sys.path.insert(0, os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))))

VIRTUAL_HINTS = ("microsoft print to pdf", "xps", "onenote", "fax", "printrelay",
                 "adobe pdf", "pdf creator", "bulk", "rootprint")


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    p = os.path.join(base, rel)
    return p if os.path.exists(p) else None


def _desktop_path():
    try:
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x0010 (handles OneDrive-redirected desktops)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def detect_printer():
    """Pick a likely physical printer queue from Windows' local printers."""
    try:
        import win32print
        flags = win32print.PRINTER_ENUM_LOCAL
        printers = [p["pPrinterName"] for p in win32print.EnumPrinters(flags, None, 2)]
    except Exception:
        return "HP Smart Tank 520_540 series"
    non_virtual = [p for p in printers if not any(h in p.lower() for h in VIRTUAL_HINTS)]
    if not non_virtual:
        non_virtual = printers
    for p in non_virtual:
        if "smart tank" in p.lower():
            return p
    for p in non_virtual:
        if "hp" in p.lower():
            return p
    return non_virtual[0] if non_virtual else "HP Smart Tank 520_540 series"


def ensure_config():
    os.makedirs(BASE_DIR, exist_ok=True)
    cfg_path = os.path.join(BASE_DIR, "config.json")
    cfg = {}
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f) or {}
    except Exception:
        pass

    changed = False
    if not cfg.get("printer_name"):
        cfg["printer_name"] = detect_printer()
        changed = True
    if not cfg.get("service_name"):
        clean = cfg["printer_name"].replace("_", " ")
        cfg["service_name"] = clean[:40]
        changed = True
    if not cfg.get("host_name"):
        import socket as _s
        slug = "".join(c if c.isalnum() or c == "-" else "-" for c in _s.gethostname().lower()).strip("-")
        cfg["host_name"] = "%s-print.local." % (slug or "printbridge")
        changed = True
    if not cfg.get("uuid"):
        cfg["uuid"] = str(uuid.uuid4())
        changed = True
    cfg.setdefault("print_dpi", 300)
    cfg.setdefault("raw_printer", "PrintRelay (Raw)")
    cfg.setdefault("raw_port", 9100)
    if changed or not os.path.exists(cfg_path):
        tmp = cfg_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, cfg_path)
    return cfg


def ensure_duplex_helper():
    """Extract the bundled Duplex Helper to BASE_DIR and put a desktop shortcut."""
    src = resource_path(os.path.join("tools", "duplex-helper.html"))
    if not src:
        return None
    dest = os.path.join(BASE_DIR, "Duplex Helper.html")
    try:
        with open(src, "rb") as fsrc:
            data = fsrc.read()
        need_write = True
        if os.path.exists(dest):
            with open(dest, "rb") as fdst:
                need_write = fdst.read() != data
        if need_write:
            with open(dest, "wb") as f:
                f.write(data)
        # Desktop .url shortcut (opens in default browser, works offline)
        try:
            desktop = _desktop_path()
            os.makedirs(desktop, exist_ok=True)
            url_path = os.path.join(desktop, "Duplex Helper.url")
            target = "file:///" + dest.replace("\\", "/").replace(" ", "%20")
            with open(url_path, "w", encoding="utf-8") as f:
                f.write("[InternetShortcut]\r\nURL=%s\r\n" % target)
        except Exception:
            pass
        return dest
    except Exception:
        return None


class BridgeRuntime:
    """Runs airprint.main() and relay's TCP server on daemon threads."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.started_at = time.time()
        self.relay_thread = None
        self.air_thread = None
        self.relay_srv = None

    def start(self):
        os.environ["PRINTBRIDGE_PRINTER"] = self.cfg["printer_name"]
        os.environ["PRINTBRIDGE_NAME"] = self.cfg["service_name"]
        os.environ["PRINTBRIDGE_HOST"] = self.cfg["host_name"]
        os.environ["PRINTBRIDGE_UUID"] = self.cfg["uuid"]

        import airprint
        import relay

        self.airprint = airprint
        self.relay = relay
        self.air_thread = threading.Thread(target=self._run_air, name="airprint-main", daemon=True)
        self.air_thread.start()

        self.relay_thread = threading.Thread(target=self._run_relay, name="raw-relay", daemon=True)
        self.relay_thread.start()

    def _run_air(self):
        try:
            self.airprint.main()
        except Exception as exc:
            try:
                self.airprint.log("airprint.main exited with error: %r" % exc)
            except Exception:
                pass

    def _run_relay(self):
        try:
            self.relay.log("relay (bundled app) starting on port %d" % self.relay.PORT)
            self.relay_srv = self.relay.Server(("0.0.0.0", self.relay.PORT), self.relay.Handler)
            self.relay_srv.serve_forever()
        except Exception as exc:
            try:
                self.relay.log("relay server error: %r" % exc)
            except Exception:
                pass


def single_instance_guard():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, True, "Local\\PrintBridgeSingleInstance")
    if ctypes.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return mutex


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def restart_self():
    exe = sys.executable
    args = [exe, "--minimized"] if getattr(sys, "frozen", False) else [exe, os.path.abspath(__file__), "--minimized"]
    cmd_line = " ".join('"%s"' % a for a in args)
    cmd = 'cmd.exe /c timeout /t 2 /nobreak >nul & start "" %s' % cmd_line
    subprocess.Popen(cmd, creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def main():
    minimized = "--minimized" in sys.argv
    guard = single_instance_guard()
    if guard is None:
        return 0  # Already running; don't start a second copy fighting over ports

    import PIL.Image
    import pystray
    import tkinter as tk

    cfg = ensure_config()
    helper_path = ensure_duplex_helper()
    runtime = BridgeRuntime(cfg)
    runtime.start()

    icon_png = io.BytesIO(__import__("airprint").ICON_PNG_128)
    icon_image = PIL.Image.open(icon_png).convert("RGBA")

    ui_queue = queue.Queue()
    root = tk.Tk()
    root.title("%s %s" % (APP_NAME, APP_VERSION))
    root.geometry("500x330")
    root.minsize(480, 320)
    root.configure(bg="#f7f8fa")
    try:
        # Window icon from PIL image
        root.iconphoto(True, tk.PhotoImage(data=icon_png.getvalue()))
    except Exception:
        pass

    fg_main = "#1f2937"
    fg_muted = "#4b5563"
    font_title = ("Segoe UI", 16, "bold")
    font_normal = ("Segoe UI", 10)
    font_bold = ("Segoe UI", 10, "bold")

    tk.Label(root, text="Print Bridge", font=font_title, bg="#f7f8fa", fg=fg_main).pack(anchor="w", padx=22, pady=(16, 0))
    status_var = tk.StringVar(value="Starting services...")
    tk.Label(root, textvariable=status_var, font=font_bold, bg="#f7f8fa", fg="#15803d").pack(anchor="w", padx=22)

    info = tk.Frame(root, bg="#ffffff", bd=0, highlightthickness=1, highlightbackground="#e5e7eb")
    info.pack(fill="both", padx=22, pady=12, expand=False)

    ip = "0.0.0.0"
    try:
        import airprint
        ip = airprint.local_ip()
    except Exception:
        pass

    rows = [
        ("Physical printer", cfg["printer_name"]),
        ("Shown to phones as", cfg["service_name"]),
        ("IPP / AirPrint address", "http://%s:631/ipp/print" % ip),
        ("Raw relay (TCP 9100)", "%s:9100" % ip),
    ]
    for r, (k, v) in enumerate(rows):
        tk.Label(info, text=k, font=font_normal, bg="#ffffff", fg=fg_muted).grid(row=r, column=0, sticky="w", padx=12, pady=5)
        tk.Label(info, text=v, font=font_bold, bg="#ffffff", fg=fg_main, wraplength=275, justify="left").grid(
            row=r, column=1, sticky="w", padx=8, pady=5)

    def open_duplex():
        p = ensure_duplex_helper() or helper_path
        if p and os.path.exists(p):
            os.startfile(p)

    def open_logs():
        os.makedirs(BASE_DIR, exist_ok=True)
        os.startfile(BASE_DIR)

    def restart_action():
        restart_self()
        do_quit()

    btn_bar = tk.Frame(root, bg="#f7f8fa")
    btn_bar.pack(fill="x", padx=22, pady=6)
    for text, cmd in (("Open Duplex Helper", open_duplex), ("Logs folder", open_logs), ("Restart", restart_action)):
        b = tk.Button(btn_bar, text=text, command=cmd, font=font_normal, padx=12, pady=5,
                      bg="#ffffff", fg=fg_main, relief="solid", bd=1, cursor="hand2")
        b.pack(side="left", padx=(0, 8))

    tk.Label(root, text="Keep this running in the background. Close button minimizes to tray.",
             font=("Segoe UI", 9), bg="#f7f8fa", fg=fg_muted).pack(anchor="w", padx=22, pady=(4, 0))

    quitting = {"flag": False}

    def do_quit():
        if quitting["flag"]:
            return
        quitting["flag"] = True
        try:
            icon.stop()
        except Exception:
            pass
        root.destroy()
        os._exit(0)

    def hide_to_tray():
        root.withdraw()

    def show_window():
        root.deiconify()
        root.lift()
        root.focus_force()

    def refresh_status():
        if quitting["flag"]:
            return
        try:
            s = socket_ok()
            status_var.set("Running  -  IPP + AirPrint %s" % ("listening on port 631" if s else "starting..."))
        except Exception:
            status_var.set("Running")
        root.after(3000, refresh_status)

    def socket_ok():
        # Check the in-process bridge thread state instead of opening a TCP
        # socket every 3 s (which spams airprint.log with localhost connects).
        return bool(runtime.air_thread and runtime.air_thread.is_alive()
                    and getattr(runtime.airprint, "_IPP_READY", False))

    menu = pystray.Menu(
        pystray.MenuItem("Open Print Bridge", lambda: ui_queue.put("show"), default=True),
        pystray.MenuItem("Open Duplex Helper", lambda: ui_queue.put("duplex")),
        pystray.MenuItem("Open Logs Folder", lambda: ui_queue.put("logs")),
        pystray.MenuItem("Restart Bridge", lambda: ui_queue.put("restart")),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", lambda: ui_queue.put("quit")),
    )
    icon = pystray.Icon("PrintBridge", icon_image, "Print Bridge (starting...)", menu)
    threading.Thread(target=icon.run, name="tray-icon", daemon=True).start()

    def pump_ui():
        try:
            while True:
                action = ui_queue.get_nowait()
                if action == "show":
                    show_window()
                elif action == "duplex":
                    open_duplex()
                elif action == "logs":
                    open_logs()
                elif action == "restart":
                    restart_action()
                elif action == "quit":
                    do_quit()
                    return
        except queue.Empty:
            pass
        try:
            tip = "Print Bridge - Running (%s)" % cfg["service_name"]
            if icon.title != tip:
                icon.title = tip
        except Exception:
            pass
        root.after(200, pump_ui)

    root.protocol("WM_DELETE_WINDOW", hide_to_tray)
    root.after(200, pump_ui)
    root.after(500, refresh_status)
    if minimized:
        root.withdraw()
    root.mainloop()
    return 0


def selftest():
    """Verify frozen runtime imports and PDF rasterisation without printing."""
    import pymupdf
    from PIL import Image, ImageOps, ImageWin
    import win32ui, win32con, pystray  # noqa: F401
    import airprint, relay  # noqa: F401

    pdf = (
        b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>endobj\n"
        b"trailer<< /Root 1 0 R >>\n%%EOF"
    )
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pix = doc[0].get_pixmap(dpi=72, alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    ImageOps.grayscale(img)
    doc.close()
    print("SELFTEST OK: pymupdf", pymupdf.__version__, "pixmap", (pix.width, pix.height))
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback
        try:
            os.makedirs(BASE_DIR, exist_ok=True)
            with open(os.path.join(BASE_DIR, "app-error.log"), "a", encoding="utf-8") as f:
                f.write("%s\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), traceback.format_exc()))
        except Exception:
            pass
        raise
