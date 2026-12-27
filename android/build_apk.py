#!/usr/bin/env python3
"""Build and sign Duplex Helper for Android WITHOUT Gradle.

Uses only Android SDK command-line build tools (aapt2, d8, zipalign, apksigner via their
jars/exes) and a standard JDK (javac, keytool). Works identically on Windows and Linux.

Usage:
    python android/build_apk.py [--keystore path.jks --ks-pass pass --key-pass pass --alias alias]
"""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parent
APP_SRC = ANDROID_DIR / "app" / "src" / "main"
BUILD_DIR = ANDROID_DIR / "build"
KS_DIR = ANDROID_DIR / "keystore"
LOCAL_KS = KS_DIR / "duplex-release.jks"
LOCAL_PROPS = KS_DIR / "keystore.properties"

VERSION_CODE = 1
VERSION_NAME = "1.0.0"


def run(cmd: list[str], desc: str) -> None:
    print(f"\n>>> {desc}")
    result = subprocess.run(cmd, cwd=str(ANDROID_DIR))
    if result.returncode != 0:
        raise SystemExit(f"FAILED: {desc} (exit code {result.returncode})")


def find_sdk() -> Path:
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(var)
        if val and Path(val).is_dir():
            return Path(val)
    local = os.environ.get("LOCALAPPDATA")
    if local and (Path(local) / "Android" / "Sdk").is_dir():
        return Path(local) / "Android" / "Sdk"
    for candidate in (Path.home() / "Android" / "Sdk", Path("/opt/android-sdk"), Path("/usr/lib/android-sdk")):
        if candidate.is_dir():
            return candidate
    raise SystemExit("Android SDK not found. Set ANDROID_HOME.")


def find_java_tools() -> dict[str, str]:
    jhome = os.environ.get("JAVA_HOME")
    candidates = []
    if jhome:
        candidates.append(Path(jhome))
    jdks = Path.home() / ".jdks"
    if jdks.is_dir():
        candidates.extend(sorted(jdks.iterdir(), reverse=True))
    for jdk in candidates:
        javac = jdk / "bin" / ("javac.exe" if os.name == "nt" else "javac")
        keytool = jdk / "bin" / ("keytool.exe" if os.name == "nt" else "keytool")
        java = jdk / "bin" / ("java.exe" if os.name == "nt" else "java")
        if javac.is_file() and java.is_file():
            os.environ["JAVA_HOME"] = str(jdk)
            return {"javac": str(javac), "java": str(java), "keytool": str(keytool) if keytool.is_file() else "keytool"}
    javac = shutil.which("javac")
    java = shutil.which("java")
    if not javac or not java:
        raise SystemExit("JDK not found. Set JAVA_HOME.")
    return {"javac": javac, "java": java, "keytool": shutil.which("keytool") or "keytool"}


def find_platform(sdk: Path, preferred: str = "android-35") -> Path:
    exact = sdk / "platforms" / preferred / "android.jar"
    if exact.is_file():
        return exact
    jars = sorted((sdk / "platforms").glob("*/android.jar"), reverse=True)
    if jars:
        return jars[0]
    raise SystemExit("No android.jar platform installed in SDK.")


def find_build_tools(sdk: Path) -> Path:
    root = sdk / "build-tools"
    dirs = [d for d in root.iterdir() if d.is_dir()]
    dirs.sort(key=lambda p: [int(x) if x.isdigit() else 0 for x in p.name.split(".")], reverse=True)
    for d in dirs:
        aapt2 = d / ("aapt2.exe" if os.name == "nt" else "aapt2")
        if aapt2.is_file() and (d / "lib" / "d8.jar").is_file():
            return d
    raise SystemExit("No suitable build-tools directory found.")


def ensure_keystore(keytool: str, args: argparse.Namespace) -> tuple[Path, str, str, str]:
    if args.keystore:
        return Path(args.keystore), args.ks_pass, args.key_pass, args.alias

    KS_DIR.mkdir(parents=True, exist_ok=True)
    if LOCAL_PROPS.is_file():
        props = {}
        for line in LOCAL_PROPS.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()
        if LOCAL_KS.is_file() and props.get("storePassword"):
            return LOCAL_KS, props["storePassword"], props.get("keyPassword", props["storePassword"]), props.get("alias", "duplex")

    password = secrets.token_hex(12)
    alias = "duplex"
    KS_DIR.mkdir(parents=True, exist_ok=True)
    run([
        keytool, "-genkeypair", "-v",
        "-keystore", str(LOCAL_KS), "-storetype", "PKCS12",
        "-keyalg", "RSA", "-keysize", "2048", "-validity", "10950",
        "-alias", alias, "-storepass", password, "-keypass", password,
        "-dname", "CN=Duplex Helper, OU=Print Bridge, O=Print Bridge, L=Colombo, ST=Western, C=LK",
    ], "Generating release signing keystore")

    LOCAL_PROPS.write_text(
        f"storeFile={LOCAL_KS.name}\nstorePassword={password}\nkeyAlias={alias}\nkeyPassword={password}\n",
        encoding="utf-8",
    )
    print(f"\nSaved local signing keystore + password in {KS_DIR} (gitignored — back it up!)")
    return LOCAL_KS, password, password, alias


def build(args: argparse.Namespace) -> Path:
    sdk = find_sdk()
    jt = find_java_tools()
    bt = find_build_tools(sdk)
    android_jar = find_platform(sdk, args.platform)
    ks_path, ks_pass, key_pass, alias = ensure_keystore(jt["keytool"], args)

    print(f"SDK: {sdk}\nBuild-tools: {bt}\nPlatform: {android_jar}\nJava: {jt['javac']}")

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    (BUILD_DIR / "classes").mkdir(parents=True)
    (BUILD_DIR / "gen").mkdir(parents=True)
    (BUILD_DIR / "dex").mkdir(parents=True)

    aapt2 = str(bt / ("aapt2.exe" if os.name == "nt" else "aapt2"))
    res_dir = BUILD_DIR / "res-compiled"
    res_dir.mkdir(parents=True, exist_ok=True)
    run([aapt2, "compile", "--dir", str(APP_SRC / "res"), "-o", str(res_dir)], "aapt2 compile resources")
    flat_files = [str(p) for p in res_dir.rglob("*.flat")]

    unsigned_base = BUILD_DIR / "base.apk"
    run([
        aapt2, "link",
        "-o", str(unsigned_base),
        "-I", str(android_jar),
        "--manifest", str(APP_SRC / "AndroidManifest.xml"),
        "--java", str(BUILD_DIR / "gen"),
        "-A", str(APP_SRC / "assets"),
        "--min-sdk-version", "29",
        "--target-sdk-version", "35",
        "--version-code", str(VERSION_CODE),
        "--version-name", VERSION_NAME,
    ] + flat_files, "aapt2 link APK skeleton + R.java")

    java_files = [str(p) for p in (APP_SRC / "java").rglob("*.java")]
    java_files += [str(p) for p in (BUILD_DIR / "gen").rglob("*.java")]
    run([
        jt["javac"],
        "-encoding", "UTF-8",
        "-source", "8", "-target", "8",
        "-bootclasspath", str(android_jar),
        "-d", str(BUILD_DIR / "classes"),
    ] + java_files, "javac compile Java sources")

    class_files = [str(p) for p in (BUILD_DIR / "classes").rglob("*.class")]
    run([
        jt["java"], "-cp", str(bt / "lib" / "d8.jar"), "com.android.tools.r8.D8",
        "--release", "--min-api", "29", "--lib", str(android_jar),
        "--output", str(BUILD_DIR / "dex"),
    ] + class_files, "D8 dex bytecode -> classes.dex")

    dex_file = BUILD_DIR / "dex" / "classes.dex"
    if not dex_file.is_file():
        raise SystemExit("d8 did not produce classes.dex")

    with_dex = BUILD_DIR / "with-dex.apk"
    with zipfile.ZipFile(unsigned_base, "r") as zin, zipfile.ZipFile(with_dex, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.write(dex_file, "classes.dex", compress_type=zipfile.ZIP_STORED)

    zipalign = str(bt / ("zipalign.exe" if os.name == "nt" else "zipalign"))
    aligned = BUILD_DIR / "aligned.apk"
    run([zipalign, "-p", "-f", "4", str(with_dex), str(aligned)], "zipalign align APK")

    out_dir = Path(args.output) if args.output else ANDROID_DIR / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)
    final_apk = out_dir / f"Duplex-Helper-Android-v{VERSION_NAME}.apk"

    run([
        jt["java"], "-jar", str(bt / "lib" / "apksigner.jar"), "sign",
        "--ks", str(ks_path), "--ks-key-alias", alias,
        "--ks-pass", f"pass:{ks_pass}", "--key-pass", f"pass:{key_pass}",
        "--out", str(final_apk), str(aligned),
    ], "apksigner sign APK")

    run([
        jt["java"], "-jar", str(bt / "lib" / "apksigner.jar"), "verify", "--verbose", str(final_apk),
    ], "apksigner verify signature")

    print(f"\nBUILD SUCCESSFUL: {final_apk} ({final_apk.stat().st_size:,} bytes)")
    return final_apk


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Build Duplex Helper Android APK without Gradle")
    p.add_argument("--keystore", help="Path to release keystore (defaults to auto-managed local keystore)")
    p.add_argument("--ks-pass", default="", help="Keystore store password")
    p.add_argument("--key-pass", default="", help="Key password (defaults to store password if empty via keystore)")
    p.add_argument("--alias", default="duplex", help="Key alias")
    p.add_argument("--platform", default="android-35", help="Android platform, e.g. android-35")
    p.add_argument("--output", help="Directory for final APK")
    parsed = p.parse_args()
    if parsed.keystore and not parsed.key_pass:
        parsed.key_pass = parsed.ks_pass
    build(parsed)
