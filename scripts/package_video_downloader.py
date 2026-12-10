"""Build a native downloader artifact and record its inputs and checksums."""

from dataclasses import dataclass
from hashlib import file_digest
from importlib.metadata import distribution
import json
from pathlib import Path
import platform
import ssl
import struct
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from skyte_tools import __version__

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


@dataclass(frozen=True)
class Target:
    file: str
    bundle: str
    program: str
    qt_platform: str
    qt_library: str


WINDOWS = Target(
    "skyte-video-downloader-windows-x64.exe", "", "",
    "windows", "qwindows.dll",
)
MACOS = Target(
    "skyte-video-downloader-macos-arm64.zip", "Skyte Video Downloader.app",
    "Contents/MacOS/skyte-video-downloader", "cocoa", "libqcocoa.dylib",
)
LINUX = Target(
    "skyte-video-downloader-linux-x64.tar.gz", "skyte-video-downloader",
    "skyte-video-downloader", "xcb", "libqxcb.so",
)
TARGETS = {
    ("win32", "amd64"): WINDOWS,
    ("win32", "x86_64"): WINDOWS,
    ("darwin", "arm64"): MACOS,
    ("linux", "x86_64"): LINUX,
}


def native_target() -> Target:
    target = TARGETS.get((sys.platform, platform.machine().lower()))
    if target is None or struct.calcsize("P") != 8:
        raise SystemExit(f"Unsupported packaging host: {sys.platform} {platform.machine()}.")
    if sys.version_info[:2] != (3, 12) or platform.python_implementation() != "CPython":
        raise SystemExit("Use 64-bit CPython 3.12 for downloader packaging.")
    return target


def bundled_chromium() -> tuple[dict, Path]:
    package = distribution("playwright").locate_file("playwright/driver/package")
    browsers = json.loads((package / "browsers.json").read_text(encoding="utf-8"))["browsers"]
    browser = next(item for item in browsers if item["name"] == "chromium-headless-shell")
    shell = (
        package / ".local-browsers" / f"chromium_headless_shell-{browser['revision']}"
        / "chrome-headless-shell-win64"
    )
    if not (shell / "chrome-headless-shell.exe").is_file():
        raise SystemExit("Install Chromium with PLAYWRIGHT_BROWSERS_PATH=0 before packaging.")
    return browser, shell


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def git(*arguments: str) -> str:
    return subprocess.check_output(["git", *arguments], cwd=ROOT, text=True, timeout=10).strip()


def write_notices(output: Path, packages: list[str], chromium: Path | None, openssl: Path | None) -> list[str]:
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as notices:
        for name in packages:
            installed = distribution(name)
            for relative in installed.files or ():
                if relative.suffix in {".pyc", ".pyo"}:
                    continue
                if ".dist-info" in relative.parts[0] and (
                    "licenses" in relative.parts or relative.name.lower().startswith(("license", "copying", "notice"))
                ):
                    notices.write(installed.locate_file(relative), f"{name}/{'/'.join(relative.parts[1:])}")
        if chromium is not None:
            driver = distribution("playwright").locate_file("playwright/driver")
            notices.write(driver / "LICENSE", "playwright/driver-LICENSE")
            notices.write(chromium / "LICENSE.headless_shell", "chromium/LICENSE.headless_shell")
        python_licenses = (
            Path(sys.base_prefix) / "LICENSE.txt",
            Path(sys.base_prefix) / "LICENSE",
            Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        )
        python_license = next((path for path in python_licenses if path.is_file()), None)
        if python_license is not None:
            notices.write(python_license, f"cpython/{python_license.name}")
        if (ROOT / "LICENSE").is_file():
            notices.write(ROOT / "LICENSE", "skyte-tools/LICENSE")
        if openssl is not None:
            notices.write(openssl, "openssl/copyright")
            apache = Path("/usr/share/common-licenses/Apache-2.0")
            if apache.is_file():
                notices.write(apache, "openssl/Apache-2.0")
        return sorted(notices.namelist())


def ubuntu_openssl_notice(runtime: Path) -> Path | None:
    notice = Path("/usr/share/doc/libssl3t64/copyright")
    system_libraries = Path("/usr/lib/x86_64-linux-gnu")
    libraries = ("libssl.so.3", "libcrypto.so.3")
    if notice.is_file() and all(
        (runtime / name).is_file() and (system_libraries / name).is_file()
        and sha256(runtime / name) == sha256(system_libraries / name)
        for name in libraries
    ):
        return notice
    return None


def write_inventory(artifact: Path, target: Target, source: dict, frozen: Path) -> None:
    import av

    packages = ["PySide6-Essentials", "shiboken6", "av", "m3u8", "yt-dlp", "PyInstaller"]
    browser = None
    shell = None
    if target is WINDOWS:
        browser, shell = bundled_chromium()
        driver = distribution("playwright").locate_file("playwright/driver/node.exe")
        browser["node"] = subprocess.check_output([str(driver), "--version"], text=True, timeout=10).strip()
        packages.extend(("playwright", "greenlet"))
    notices = artifact.with_name(f"{artifact.name}.notices.zip")
    openssl = ubuntu_openssl_notice(frozen / target.bundle / "_internal") if target is LINUX else None
    notice_files = write_notices(notices, packages, shell, openssl)
    manifest = {
        "source": source,
        "version": __version__,
        "operating_system": platform.platform(),
        "architecture": platform.machine(),
        "linux_release": platform.freedesktop_os_release().get("PRETTY_NAME") if target is LINUX else None,
        "python": platform.python_version(),
        "openssl": ssl.OPENSSL_VERSION,
        "packages": {name: distribution(name).version for name in packages},
        "pyinstaller_hooks": distribution("pyinstaller-hooks-contrib").version,
        "license_expressions": {
            name: distribution(name).metadata.get("License-Expression") for name in packages
        },
        "ffmpeg": {"version": av.ffmpeg_version_info, "libraries": av.library_versions},
        "chromium": browser,
        "artifact": {"file": artifact.name, "sha256": sha256(artifact)},
        "notices": {"file": notices.name, "sha256": sha256(notices), "entries": notice_files},
        "distribution": "Development QA. Dependency and platform distribution review is required.",
    }
    artifact.with_name(f"{artifact.name}.build.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8",
    )


def publish(artifact: Path) -> None:
    # The OS releases this lock on close and if the publisher exits unexpectedly.
    with (DIST / f".{artifact.name}.lock").open("a+b") as lock:
        if sys.platform == "win32":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for file in (
            artifact,
            artifact.with_name(f"{artifact.name}.notices.zip"),
            artifact.with_name(f"{artifact.name}.build.json"),
        ):
            file.replace(DIST / file.name)


def main() -> None:
    from PyInstaller.__main__ import run

    target = native_target()
    if target is WINDOWS:
        bundled_chromium()
    source = {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}
    DIST.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="video-downloader-", dir=DIST) as directory:
        work = Path(directory)
        frozen = work / "frozen"
        run([
            "--clean", "--noconfirm", "--distpath", str(frozen), "--workpath", str(work / "build"),
            str(ROOT / "packaging" / "video_downloader.spec"),
        ])
        artifact = work / target.file
        if target is WINDOWS:
            (frozen / target.file).replace(artifact)
        elif target is MACOS:
            subprocess.run(
                ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(frozen / target.bundle), str(artifact)],
                check=True, timeout=120,
            )
        else:
            subprocess.run(
                ["tar", "-czf", str(artifact), "-C", str(frozen), target.bundle],
                check=True, timeout=120,
            )
        if not artifact.is_file() or not artifact.stat().st_size:
            raise SystemExit(f"Missing packaging output: {target.file}")
        write_inventory(artifact, target, source, frozen)
        publish(artifact)
    print(DIST / target.file)


if __name__ == "__main__":
    main()
