"""Recycle one explicitly selected, closed project from the fixed library."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import os
import stat


def _process_snapshot():
    """Read process names/parent IDs without starting a shell or opening UIs."""
    if os.name != 'nt': raise OSError('Windows process verification is unavailable.')
    import ctypes
    from ctypes import wintypes
    class ProcessEntry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                    ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG),
                    ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.Process32FirstW.restype = wintypes.BOOL
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.Process32NextW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]; kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if handle == ctypes.c_void_p(-1).value: raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ProcessEntry(); entry.dwSize = ctypes.sizeof(entry)
        if not kernel.Process32FirstW(handle, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        result = []
        while True:
            result.append((int(entry.th32ProcessID), int(entry.th32ParentProcessID), str(entry.szExeFile)))
            if not kernel.Process32NextW(handle, ctypes.byref(entry)):
                error = ctypes.get_last_error()
                if error != 18: raise ctypes.WinError(error)  # ERROR_NO_MORE_FILES
                break
        return result
    finally:
        kernel.CloseHandle(handle)


def other_v4_instances():
    """Conservatively block any separate V4 execution, including older builds.

    A PyInstaller one-file launch has both a bootloader parent and the running
    application child. The current process and its ancestors are one execution;
    unrelated V4 processes must be closed before project deletion is safe.
    """
    snapshot = _process_snapshot()
    current = os.getpid()
    parents = {pid: parent for pid, parent, _ in snapshot}
    if current not in parents: raise OSError('The current V4 process could not be verified.')
    ancestors = {current}
    while current in parents and parents[current] not in ancestors and parents[current] != 0:
        current = parents[current]; ancestors.add(current)
    return tuple(pid for pid, _, name in snapshot
                 if name.casefold() in ('satellitestudio-v4.0.exe','satellitestudio-v5.0.exe','satellitestudio-v6.0.exe') and pid not in ancestors)


@dataclass(frozen=True)
class ProjectDeletion:
    root: Path
    project_path: Path
    folder: Path
    identity: tuple


def _identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_ctime_ns


def _reject_link(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError('링크·정션 경로는 삭제할 수 없습니다. / Linked or junction paths cannot be deleted: ' + str(path))


def prepare_project_deletion(root, project_path):
    """Resolve and validate the exact folder before presenting confirmation."""
    root = Path(root).absolute()
    project_path = Path(project_path).absolute()
    _reject_link(root)
    if project_path.name != 'project.json' or project_path.parent.parent != root:
        raise ValueError('고정 저장 위치 바로 아래의 프로젝트만 삭제할 수 있습니다. / Select a direct project in the fixed library.')
    folder = project_path.parent
    _reject_link(folder); _reject_link(project_path)
    canonical = root.resolve(strict=True)
    if folder.resolve(strict=True).parent != canonical or project_path.resolve(strict=True).parent != folder.resolve(strict=True):
        raise ValueError('프로젝트 경로가 고정 저장 위치를 벗어납니다. / Project path leaves the fixed library.')
    if not folder.is_dir() or not project_path.is_file():
        raise ValueError('프로젝트 파일을 찾을 수 없습니다. / Project manifest is missing.')
    return ProjectDeletion(root, project_path, folder, _identity(folder))


def _validate_contents(plan):
    # Folder deletion must never traverse a link into inputs or another export.
    # Run this potentially large scan in the deletion worker, not the UI thread.
    current = prepare_project_deletion(plan.root, plan.project_path)
    if current.identity != plan.identity:
        raise ValueError('프로젝트 폴더가 변경되었습니다. 새로고침하세요. / Project folder changed; refresh the library.')
    for directory, children, files in os.walk(plan.folder, followlinks=False):
        for name in children + files: _reject_link(Path(directory) / name)
    if _identity(plan.folder) != plan.identity:
        raise ValueError('프로젝트 폴더가 변경되었습니다. / Project folder changed.')


def recycle_project(plan):
    """No permanent-delete fallback; failed recycle operations remain errors."""
    _validate_contents(plan)
    # Recheck in the worker after its filesystem scan; another V4 window may
    # have appeared while the confirmation dialog or scan was running.
    if other_v4_instances():
        raise OSError('다른 V4 창을 닫은 뒤 프로젝트를 삭제하세요. / Close the other V4 window before deleting a project.')
    _recycle_windows(plan.folder)
    if plan.folder.exists():
        raise OSError('프로젝트 폴더가 남아 있습니다. 삭제가 완료되지 않았습니다. / Recycling did not remove the project folder.')
    return str(plan.folder)


def _recycle_windows(path):
    # IFileOperation uses the Windows 8+ recycle-only operation flag. Keeping
    # this small COM boundary here avoids a PowerShell process or shell quoting.
    # https://learn.microsoft.com/windows/win32/api/shobjidl_core/nf-shobjidl_core-ifileoperation-setoperationflags
    if os.name != 'nt': raise OSError('Project recycling is available on Windows only.')
    import ctypes
    from ctypes import wintypes
    import uuid
    class GUID(ctypes.Structure):
        _fields_ = [('data', ctypes.c_ubyte * 16)]
        def __init__(self, value):
            super().__init__(); self.data[:] = uuid.UUID(value).bytes_le
    def check(result):
        if result < 0: raise OSError('Windows Recycle Bin failed: HRESULT 0x%08X' % (result & 0xffffffff))
    def invoke(pointer, index, types, *arguments):
        address = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[index]
        function = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(address)
        result = function(pointer, *arguments); check(result); return result
    ole = ctypes.OleDLL('ole32'); shell = ctypes.OleDLL('shell32')
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole.CoInitializeEx.restype = ctypes.c_long
    check(ole.CoInitializeEx(None, 2))  # The background worker owns its COM apartment.
    operation = ctypes.c_void_p(); item = ctypes.c_void_p()
    try:
        ole.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        ole.CoCreateInstance.restype = ctypes.c_long
        check(ole.CoCreateInstance(ctypes.byref(GUID('3AD05575-8857-4850-9277-11B85BDB8E09')), None, 1,
                                   ctypes.byref(GUID('947AAB5F-0A5C-4C13-B4D6-4BF7836FC9F8')), ctypes.byref(operation)))
        # Recycle, user undo record, stop on errors, no progress/error windows.
        # WANTNUKEWARNING additionally forbids an unannounced destructive fallback.
        flags = 0x00080000 | 0x20000000 | 0x00100000 | 0x0400 | 0x0010 | 0x0004 | 0x4000
        invoke(operation, 5, [wintypes.DWORD], flags)
        shell.SHCreateItemFromParsingName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p,
                                                    ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        shell.SHCreateItemFromParsingName.restype = ctypes.c_long
        check(shell.SHCreateItemFromParsingName(str(path), None,
                                               ctypes.byref(GUID('43826D1E-E718-42EE-BC55-A1E261C37BFE')), ctypes.byref(item)))
        invoke(operation, 18, [ctypes.c_void_p, ctypes.c_void_p], item, None)
        invoke(operation, 21, [])
        aborted = wintypes.BOOL()
        invoke(operation, 22, [ctypes.POINTER(wintypes.BOOL)], ctypes.byref(aborted))
        if aborted.value: raise OSError('Windows Recycle Bin operation was cancelled.')
    finally:
        for pointer in (item, operation):
            if pointer:
                address = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2]
                ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(address)(pointer)
        ole.CoUninitialize()
