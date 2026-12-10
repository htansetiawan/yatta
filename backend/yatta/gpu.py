"""GPU gate: Yatta waits for other projects' GPU jobs instead of sharing.

    python -m yatta.gpu foreign  # other projects' busy GPU processes

train_avatar.sh polls the command above and starts a GPU stage only when it
prints nothing.
"""

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from yatta import core
from yatta.config import PACKAGE, settings

# GPU processes started from these folders are Yatta's own: its engines run
# from the GaussianTalker checkout, this repository and narrate.
OWN_ROOTS = (
    str(settings.gaussian_talker),
    str(PACKAGE.parents[1]),
    str(settings.narrate.parent),
)
# time.time() when another project was last seen working on the GPU.
LAST_FOREIGN = 0.0
# Percent. Below this, other projects' processes are idle residents (a model
# server waiting for requests), not jobs.
BUSY_UTILIZATION = 20
RENDER_MIN_FREE_MIB = 12000
TRAIN_MIN_FREE_MIB = 24000


def process_info(pid: int | str) -> tuple[str, str]:
    """Returns a process's (command line, working directory) from /proc.

    Both are empty when the process is gone or belongs to another user.
    """
    try:
        cmdline = (
            Path(f"/proc/{pid}/cmdline")
            .read_bytes()
            .replace(b"\0", b" ")
            .decode(errors="replace")
            .strip()
        )
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return "", ""
    return cmdline, cwd


def status() -> dict[str, Any]:
    """Reads the GPU's state from nvidia-smi.

    Returns:
        ``available`` (False without a working nvidia-smi), ``name``,
        ``utilization`` (percent), ``memory_used`` and ``memory_total``
        (MiB), ``processes`` (pid, memory, ``own`` and a short label each)
        and ``foreign_busy``: another project has a process on the GPU and
        utilization is at least BUSY_UTILIZATION.
    """
    result = {
        "available": False,
        "utilization": None,
        "memory_used": None,
        "memory_total": None,
        "processes": [],
    }
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        name, util, used, total = [
            x.strip() for x in out.stdout.strip().splitlines()[0].split(",")
        ]
        result.update(
            available=True,
            name=name,
            utilization=int(util),
            memory_used=int(used),
            memory_total=int(total),
        )
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-compute-apps=pid,used_memory",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return result
    rows = []
    for line in out.stdout.strip().splitlines():
        pid, memory = [x.strip() for x in line.split(",")]
        cmdline, cwd = process_info(pid)
        rows.append((int(pid), cmdline, cwd, int(memory)))
    foreign = {
        p[0]
        for p in core.foreign_processes(
            [(p[0], p[1], p[2]) for p in rows], OWN_ROOTS
        )
    }
    result["processes"] = [
        {
            "pid": pid,
            "memory": memory,
            "own": pid not in foreign,
            "label": describe(cmdline),
        }
        for pid, cmdline, _, memory in rows
    ]
    result["foreign_busy"] = (
        bool(foreign) and result["utilization"] >= BUSY_UTILIZATION
    )
    if result["foreign_busy"]:
        global LAST_FOREIGN
        LAST_FOREIGN = time.time()
    return result


def describe(cmdline: str) -> str:
    """Returns a short label for a GPU process, e.g. 'maestro · train.py'.

    The project is the first folder in the script's path other than home,
    git, the user's name and hidden folders.
    """
    parts = cmdline.split()
    script = next(
        (p for p in parts if p.endswith(".py")),
        parts[0] if parts else "process",
    )
    project = next(
        (
            seg
            for seg in Path(script).parts
            if seg not in ("/", "home", "git")
            and not seg.startswith(".")
            and seg != Path(script).name
            and seg != os.environ.get("USER", "")
        ),
        "",
    )
    return f"{project} · {Path(script).name}" if project else Path(script).name


def foreign_busy(
    min_free_mib: int = RENDER_MIN_FREE_MIB, samples: int = 3
) -> list[dict[str, Any]]:
    """Lists other projects' GPU processes that should make Yatta wait.

    Yatta never runs alongside another project's GPU job. A process that
    holds some memory at 0 % utilization (an idle model server) is not a job,
    though: Yatta may start when utilization stays under BUSY_UTILIZATION
    over a few samples a second apart and enough memory is free.

    Args:
        min_free_mib: GPU memory the job about to start needs.
        samples: Utilization readings to take.

    Returns:
        The other projects' processes, or [] if Yatta may start now.
    """
    current = status()
    foreign = [p for p in current["processes"] if not p["own"]]
    if not foreign or not current["available"]:
        return foreign
    utilization = [current["utilization"]]
    for _ in range(samples - 1):
        time.sleep(1)
        utilization.append(status()["utilization"])
    free = current["memory_total"] - current["memory_used"]
    if max(utilization) < BUSY_UTILIZATION and free >= min_free_mib:
        return []
    global LAST_FOREIGN
    LAST_FOREIGN = time.time()
    return foreign


if __name__ == "__main__":
    if sys.argv[1:] == ["foreign"]:
        for process in foreign_busy(TRAIN_MIN_FREE_MIB, samples=5):
            print(process["pid"], process["label"])
    else:
        sys.exit("usage: python -m yatta.gpu foreign")
