"""Build the downloader for the current host."""

from importlib.util import find_spec
import sys
from pathlib import Path, PurePosixPath

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

spec_dir = Path(SPECPATH)
root = spec_dir.parent
windows = sys.platform == "win32"
macos = sys.platform == "darwin"

data = collect_data_files("yt_dlp")
if (root / "LICENSE").is_file():
    data.append((str(root / "LICENSE"), "licenses"))
analysis = Analysis(
    [str(spec_dir / "video_downloader_launcher.py")],
    pathex=[str(root / "src")],
    datas=data,
    hiddenimports=collect_submodules("yt_dlp.extractor"),
    excludes=["playwright"] if not windows else [],
)

if windows:
    from package_video_downloader import bundled_chromium

    _, headless_shell = bundled_chromium()
    browser_root = ("playwright", "driver", "package", ".local-browsers")

    def runtime_entry(entry):
        parts = PurePosixPath(entry[0].replace(chr(92), "/")).parts
        return parts[:4] != browser_root or parts[4:5] == (headless_shell.parent.name,)

    # Keep only the matched browser used by the headless discovery path.
    analysis.datas = [entry for entry in analysis.datas if runtime_entry(entry)]
    analysis.binaries = [entry for entry in analysis.binaries if runtime_entry(entry)]

    # Match _ssl and _hashlib to the OpenSSL DLLs shipped with this interpreter.
    # Other tools on PATH can provide DLLs with the same names and a different ABI.
    ssl_directory = Path(find_spec("_ssl").origin).parent
    tls_libraries = [
        library for prefix in ("libssl", "libcrypto") for library in ssl_directory.glob(f"{prefix}-3*.dll")
    ]
    if len(tls_libraries) != 2:
        raise SystemExit("Expected the CPython OpenSSL 3 DLL pair next to _ssl.")
    tls_names = {library.name.casefold() for library in tls_libraries}
    analysis.binaries = [entry for entry in analysis.binaries if entry[0].casefold() not in tls_names]
    analysis.binaries += [(library.name, str(library), "BINARY") for library in tls_libraries]

pyz = PYZ(analysis.pure)
if windows:
    app = EXE(
        pyz, analysis.scripts, analysis.binaries, analysis.datas,
        name="skyte-video-downloader-windows-x64",
        console=True, hide_console="hide-early", upx=False,
    )
else:
    executable = EXE(
        pyz, analysis.scripts, name="skyte-video-downloader", exclude_binaries=True,
        console=not macos, target_arch="arm64" if macos else None, upx=False,
    )
    app = COLLECT(
        executable, analysis.binaries, analysis.datas,
        name="skyte-video-downloader", upx=False,
    )
    if macos:
        from skyte_tools import __version__

        app = BUNDLE(
            app, name="Skyte Video Downloader.app", bundle_identifier="io.github.skyte.video-downloader",
            version=__version__, info_plist={"CFBundleVersion": __version__},
        )
