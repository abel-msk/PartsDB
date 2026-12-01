"""Prepare browser executables, arguments and diagnostic commands for each platform."""
import ntpath
import os.path
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path

import ElCommon
from ElTemplates import templateArguments, templateVariables

logger = ElCommon.setLogger(__name__)


def _macBrowserProgram(path):
    """Resolve a macOS application bundle to the executable receiving browser CLI arguments.

    @param path [str] Expanded executable or .app path.
    @return [str] Direct executable path; invalid bundles raise ValueError or a file/parsing error.
    """
    if not path.lower().endswith('.app'):
        return path
    bundle = Path(path)
    if not bundle.is_dir():
        raise ValueError('Browser application bundle does not exist')
    with (bundle / 'Contents' / 'Info.plist').open('rb') as source:
        executable = plistlib.load(source).get('CFBundleExecutable')
    if not isinstance(executable, str) or not executable:
        raise ValueError('Browser application bundle has no executable')
    program = bundle / 'Contents' / 'MacOS' / executable
    if not program.is_file():
        raise ValueError('Browser application bundle has no executable')
    logger.debug('Resolved macOS browser bundle: bundle=%s executable=%s', bundle, program)
    return str(program)


def browserCommand(path, params, values, platform=None):
    """Prepare a detached browser launch without starting a process or invoking a shell.

    @param path [str] Configured browser executable; macOS also accepts an application bundle.
    @param params [str] Browser argument template.
    @param values [Mapping[str, str]] Available variables; url is the required order page address.
    @param platform [str, None] sys.platform value: darwin, linux or win32; None uses the host.
    @return [tuple[str, list[str]]] Program and separate arguments for QProcess.startDetached.
    """
    platform = sys.platform if platform is None else platform
    path = path.strip()
    if platform == 'win32':
        # Windows executable paths and PATH names go directly to QProcess/CreateProcess.
        program = ntpath.expanduser(path)
    elif platform == 'darwin':
        # LaunchServices/open are intentionally excluded from browser CLI handling.
        program = _macBrowserProgram(str(Path(path).expanduser()))
    else:
        # Linux (and other Unix systems) use an executable path or a command in PATH.
        program = os.path.expanduser(path)
    arguments = templateArguments(params, values, platform=platform)
    if 'url' not in templateVariables(params):
        arguments.append(values['url'])
    logger.debug('Prepared browser command: platform=%s program=%s argument_count=%s',
                 platform, program, len(arguments))
    return program, arguments


def browserCommandText(program, arguments, platform=None):
    """Format the actual program and argv for an INFO log in the platform's quoting style.

    @param program [str] Resolved browser executable.
    @param arguments [list[str]] Fully expanded separate arguments.
    @param platform [str, None] sys.platform value; None selects the host.
    @return [str] Diagnostic command line only; it is never executed through a shell.
    """
    platform = sys.platform if platform is None else platform
    command = [program, *arguments]
    return subprocess.list2cmdline(command) if platform == 'win32' else shlex.join(command)
