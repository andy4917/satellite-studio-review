"""A Windows project shortcut; arguments are data, never shell source."""
from __future__ import annotations

import base64
import os
from pathlib import Path
import subprocess
import sys


def launch_command(project_path):
    target = Path(sys.executable).resolve()
    arguments = ["--project", str(Path(project_path).resolve())]
    if not getattr(sys, "frozen", False):
        launcher = Path(__file__).resolve().parents[2] / "launcher.py"
        if not launcher.is_file():
            raise FileNotFoundError("V4 launcher is missing / V4 실행 파일을 찾을 수 없습니다.")
        arguments.insert(0, str(launcher))
    return target, subprocess.list2cmdline(arguments)


def create_project_shortcut(directory, project_path):
    """Create a new .lnk without overwriting another file. Return its filename."""
    if os.name != "nt":
        raise OSError("Project shortcuts require Windows / 프로젝트 바로가기는 Windows에서 지원합니다.")
    directory = Path(directory).resolve()
    target, arguments = launch_command(project_path)
    filename = "프로젝트 열기.lnk"
    index = 2
    while (directory / filename).exists():
        filename = f"프로젝트 열기 ({index}).lnk"
        index += 1
    output = directory / filename
    environment = os.environ.copy()
    environment.update(STUDIO_SAVEAS_LINK=str(output), STUDIO_SAVEAS_EXE=str(target),
        STUDIO_SAVEAS_ARGS=arguments, STUDIO_SAVEAS_CWD=str(target.parent))
    script = """$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $env:STUDIO_SAVEAS_LINK) { throw 'Shortcut already exists' }
$studioShell = New-Object -ComObject WScript.Shell
$studioLink = $studioShell.CreateShortcut($env:STUDIO_SAVEAS_LINK)
$studioLink.TargetPath = $env:STUDIO_SAVEAS_EXE
$studioLink.Arguments = $env:STUDIO_SAVEAS_ARGS
$studioLink.WorkingDirectory = $env:STUDIO_SAVEAS_CWD
$studioLink.Description = 'Open this Satellite Studio V4 project'
$studioLink.Save()
if (-not (Test-Path -LiteralPath $env:STUDIO_SAVEAS_LINK -PathType Leaf)) { throw 'Shortcut was not written' }
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        env=environment, capture_output=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        if output.exists():
            output.unlink()
        raise OSError("Project shortcut could not be created / 프로젝트 바로가기를 만들지 못했습니다.")
    return filename
