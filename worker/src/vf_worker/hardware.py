"""What this machine has, and how busy it is."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil

from vf_worker import config

AMD_VENDOR = "0x1002"
WSL_DEVICE = Path("/dev/dxg")


def _nvidia() -> list[dict[str, Any]]:
    try:
        import pynvml

        pynvml.nvmlInit()
    except Exception:
        return []
    gpus = []
    for index in range(pynvml.nvmlDeviceGetCount()):
        handle = pynvml.nvmlDeviceGetHandleByIndex(index)
        memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
        name = pynvml.nvmlDeviceGetName(handle)
        try:
            busy = pynvml.nvmlDeviceGetUtilizationRates(handle).gpu
        except pynvml.NVMLError:
            busy = None
        gpus.append(
            {
                "name": name.decode() if isinstance(name, bytes) else name,
                "memory": memory.total,
                "memory_used": memory.used,
                "busy": busy,
            }
        )
    return gpus


def _amd(root: Path = Path("/sys/class/drm")) -> list[dict[str, Any]]:
    """The AMD driver publishes everything needed as plain files."""

    def read(path: Path) -> str:
        try:
            return path.read_text().strip()
        except OSError:
            return ""

    gpus = []
    for device in sorted(root.glob("card[0-9]*/device")):
        total = read(device / "mem_info_vram_total")
        if read(device / "vendor") != AMD_VENDOR or not total:
            continue
        busy = read(device / "gpu_busy_percent")
        gpus.append(
            {
                "name": read(device / "product_name") or "AMD GPU",
                "memory": int(total),
                "memory_used": int(read(device / "mem_info_vram_used") or 0),
                "busy": int(busy) if busy else None,
            }
        )
    return gpus


def _wsl() -> list[dict[str, Any]]:
    """Linux inside Windows has no driver files, so ask the training library, in its own process."""
    if not WSL_DEVICE.exists():
        return []
    code = (
        "import json, torch; c = torch.cuda; d = range(c.device_count());"
        "p = [c.get_device_properties(i) for i in d];"
        "print(json.dumps([{'name': x.name, 'memory': x.total_memory} for x in p]))"
    )
    try:
        done = subprocess.run(
            [sys.executable, "-c", code], timeout=180, check=True, stdout=subprocess.PIPE, text=True
        )
        found = json.loads(done.stdout.splitlines()[-1])
    except (subprocess.SubprocessError, ValueError, IndexError):
        found = []
    # Windows passed a GPU on, so say that it does not work instead of quietly using the processor.
    return found or [{"name": "GPU in Windows", "memory": 0}]


def gpus() -> list[dict[str, Any]]:
    return _nvidia() or _amd()


def _cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.machine()


def gpu_works() -> bool:
    """Whether the training library can really use the GPU, checked in its own process."""
    code = "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)"
    try:
        return subprocess.run([sys.executable, "-c", code], timeout=180).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def describe() -> dict[str, Any]:
    found = gpus() or _wsl()
    return {
        "cpu": _cpu_name(),
        "cores": psutil.cpu_count() or 1,
        "memory": psutil.virtual_memory().total,
        "gpus": [{"name": g["name"], "memory": g["memory"]} for g in found],
        "gpu_ready": bool(found) and gpu_works(),
        "system": f"{platform.system()} {platform.release()}",
    }


def telemetry() -> dict[str, Any]:
    memory = psutil.virtual_memory()
    config.DATA.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(config.DATA)
    return {
        "cpu": psutil.cpu_percent(),
        "memory_used": memory.total - memory.available,
        "disk_used": round(disk.used / (disk.used + disk.free), 3),
        "gpus": [{"busy": g["busy"], "memory_used": g["memory_used"]} for g in gpus()],
    }
