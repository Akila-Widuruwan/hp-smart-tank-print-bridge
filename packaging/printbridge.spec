# -*- mode: python ; coding: utf-8 -*-
# PyInstaller build recipe for the Print Bridge desktop app (onedir bundle).
import os
from PyInstaller.utils.hooks import collect_all

spec_dir = os.path.abspath(SPECPATH)
root_dir = os.path.dirname(spec_dir)
src_dir = os.path.join(root_dir, "src")

pymupdf_datas, pymupdf_binaries, pymupdf_hidden = collect_all("pymupdf")
pil_datas, pil_binaries, pil_hidden = collect_all("PIL")

datas = [(os.path.join(root_dir, "tools", "duplex-helper.html"), "tools")] + pymupdf_datas + pil_datas
binaries = pymupdf_binaries + pil_binaries
hiddenimports = (
    ["airprint", "relay", "pystray._win32", "win32ui", "win32con", "win32print", "win32api",
     "win32event", "win32process", "win32security", "win32profile"]
    + pymupdf_hidden
    + pil_hidden
)

a = Analysis(
    [os.path.join(root_dir, "app", "printbridge_app.py")],
    pathex=[src_dir],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "scipy", "numpy.tests"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PrintBridge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(spec_dir, "printbridge.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PrintBridge",
)
