"""What a session's own processes cost (REQUIREMENTS.md FR-16.26). Read only; it never decides an outcome."""
from __future__ import annotations

import json
import subprocess
import sys

# Every process once, from a fixed query; Forge picks its own tree out of the answer.
QUERY = ("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,KernelModeTime,UserModeTime,"
         "PeakWorkingSetSize | ConvertTo-Json -Compress")


def usage(pids: list[int], *, run=subprocess.run) -> dict:
    """CPU time and peak memory of these processes and everything they started, so far.

    `peak_ram_mb` adds up each process's own peak: an upper bound, since peaks fall at different times
    and shared memory counts more than once.
    """
    if sys.platform != "win32":
        raise OSError("measuring the clients works on Windows only")
    done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", QUERY],
               capture_output=True, text=True, timeout=30)
    if done.returncode != 0:
        raise OSError(f"the process list failed: {done.stderr.strip()[:200]}")
    rows = {row["ProcessId"]: row for row in json.loads(done.stdout)}
    ours = {pid for pid in pids if pid in rows}
    while True:
        more = {pid for pid, row in rows.items() if row["ParentProcessId"] in ours} - ours
        if not more:
            break
        ours |= more
    picked = [rows[pid] for pid in ours]
    return {"processes": len(picked),
            # 100 ns units; PeakWorkingSetSize is in KB.
            "cpu_seconds": round(sum((r["KernelModeTime"] or 0) + (r["UserModeTime"] or 0) for r in picked) / 1e7, 1),
            "peak_ram_mb": round(sum(r["PeakWorkingSetSize"] or 0 for r in picked) / 1024)}
