"""Explicit Windows acceptance check for a packaged, hidden SAS analysis.

Requires psutil for the probe only. Inspect only our own test process tree and
record counts, never window titles, command lines or system-wide process details.
"""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import secrets
import time

import psutil
import pytest

from conftest import require_live_sas
from statdesk import VERSION
from test_live_sas import CASES
from windows_upgrade import edition


def visible_window(pid):
    windows=ctypes.WinDLL("user32",use_last_error=True)
    callback=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    windows.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    windows.IsWindowVisible.argtypes=[wintypes.HWND]
    windows.EnumWindows.argtypes=[callback,wintypes.LPARAM]
    seen=False

    @callback
    def inspect(hwnd,_):
        nonlocal seen
        owner=wintypes.DWORD()
        windows.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value==pid and windows.IsWindowVisible(hwnd):
            seen=True
        return True

    if not windows.EnumWindows(inspect,0):
        raise ctypes.WinError(ctypes.get_last_error())
    return seen


def test_background_sas(tmp_path):
    require_live_sas()
    program=Path(os.environ["STATDESK_TEST_EXECUTABLE"]).resolve()
    flags={"-noterminal","-nosplash","-nostatuswin","-noicon","-noxcmd"}
    checks=visible=0
    jobs=set()
    case,expected=CASES["survival"]
    with edition(program,tmp_path/"isolated",VERSION) as client,ThreadPoolExecutor(1) as pool:
        client.post("/api/setup",json={"name":"window-trial","password":secrets.token_urlsafe(24)}).raise_for_status()
        server,=[p for p in psutil.Process().children() if Path(p.exe())==program]
        future=pool.submit(client.post,"/api/projects/1/runs",json=case)
        while not future.done():
            for process in server.children(recursive=True):
                try:
                    if process.name().lower()!="sas.exe":
                        continue
                    if process.pid not in jobs:
                        assert flags.issubset(process.cmdline()),"Missing SAS background flags"
                        jobs.add(process.pid)
                    visible+=int(visible_window(process.pid))
                    checks+=1
                except psutil.NoSuchProcess:
                    # A completed batch can exit between process discovery and inspection.
                    continue
            time.sleep(.05)
        actual=future.result().raise_for_status().json()["result"]["numbers"]
        for key,value in expected.items():
            assert float(actual[key])==pytest.approx(value,rel=1e-7)
    print("SAS background check",dict(jobs=len(jobs),samples=checks,visible=visible))
    assert jobs and checks>0 and not visible
