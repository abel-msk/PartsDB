"""Start or reuse a Chromium browser in a dedicated local tracking profile."""
import hashlib
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import time

from ElPartsPluginApi.importers import PluginError
from playwright.sync_api import Error


def browser_program(configured_path):
    """Resolve the configured executable or macOS app bundle."""
    if not configured_path.strip():
        raise PluginError("Set the browser executable or .app path in the Magnit Delivery plugin settings.")
    program = Path(configured_path.strip()).expanduser()
    if sys.platform == "darwin" and program.suffix.lower() == ".app":
        try:
            with (program / "Contents" / "Info.plist").open("rb") as metadata:
                executable = plistlib.load(metadata)["CFBundleExecutable"]
            program = program / "Contents" / "MacOS" / executable
        except (OSError, KeyError, TypeError, ValueError, plistlib.InvalidFileException) as exc:
            raise PluginError(f"Cannot open the configured browser bundle: {program}") from exc
    executable = shutil.which(os.fspath(program))
    if executable is None:
        raise PluginError(f"Browser executable not found: {program}")
    return Path(executable).resolve()


def browser_profile(program):
    """Keep the original macOS Chrome profile and isolate other configured browsers."""
    if sys.platform == "darwin":
        data_dir = Path.home() / "Library/Application Support/PartsDB"
        if program == Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
            return data_dir / "Magnit Chrome"
    else:
        data_dir = Path.home() / ".local/share/PartsDB"
    identity = hashlib.sha256(os.fsencode(program)).hexdigest()[:16]
    return data_dir / f"Magnit Browser {identity}"


def connect_existing(chromium, profile):
    """Connect only to the loopback browser endpoint recorded by this profile."""
    try:
        port, endpoint, *_ = (profile / "DevToolsActivePort").read_text(encoding="ascii").splitlines()
        if not port.isdecimal() or not 1 <= int(port) <= 65535:
            return None
        if not re.fullmatch(r"/devtools/browser/[0-9a-fA-F-]+", endpoint):
            return None
        return chromium.connect_over_cdp(f"ws://127.0.0.1:{port}{endpoint}", timeout=1_000)
    except (OSError, UnicodeError, ValueError, Error):
        return None


def connect_browser(chromium, program, profile):
    """Reuse the plugin browser or launch it independently of the plugin worker."""
    browser = connect_existing(chromium, profile)
    if browser is not None:
        return browser

    profile.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        detach = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        detach = {"start_new_session": True}
    process = subprocess.Popen(
        [
            str(program), f"--user-data-dir={profile}", "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
            "about:blank",
        ],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        browser = connect_existing(chromium, profile)
        if browser is not None:
            return browser
        # A concurrent start can hand off to another Chromium process.
        process.poll()
        time.sleep(0.25)
    raise PluginError(
        "Could not connect to the configured browser. Use a Chromium-based browser. "
        "If the Magnit profile is already open without remote debugging, close that window and retry."
    )
