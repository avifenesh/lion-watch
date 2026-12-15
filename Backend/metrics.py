"""Read-only resource sampling. A lease and utilization are independent facts."""

import concurrent.futures
import contextlib
import csv
import glob
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import time
from pathlib import Path

from common import line, now, number, output, read_text


def process_live(s):
    if not s:
        return True
    if not str(s).isdigit() or int(s) <= 0:
        return False
    try:
        os.kill(int(s), 0)
        return True
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False


def fields(path):
    if path.is_symlink() or not path.is_file():
        return {}
    return dict(pair.split("=", 1) for pair in read_text(path, 4096).splitlines() if "=" in pair)


def queue_state(directory, stem, shared=False):
    """Observe files without participating, removing tickets or changing power profiles."""
    base = Path(directory)
    lease = fields(base / (stem + ".lease"))
    state = {"leaseKnown": base.is_dir() and os.access(base, os.R_OK | os.X_OK), "waiters": []}
    if (number(lease.get("expires")) or 0) > time.time() and process_live(lease.get("pid")):
        state["lease"] = {
            "owner": line(lease.get("who") or "Reserved", 60),
            "purpose": line(lease.get("for"), 220),
            "expires": int(float(lease["expires"])),
            "pid": line(lease.get("pid"), 16),
            "source": "Shared queue" if shared else "Device queue",
        }
    waiters = base / ("waiters" if shared else stem + ".waiters")
    for ticket in waiters.glob("*"):
        try:
            if ticket.name.endswith(".new") or time.time() - ticket.stat().st_mtime > (90 if shared else 30):
                continue
            item = fields(ticket)
            if not item or not process_live(item.get("pid")):
                continue
            state["waiters"].append(
                {
                    "owner": line(item.get("who"), 60),
                    "purpose": line(item.get("for"), 180),
                    "since": int((number(item.get("at")) or 0) / 1e9),
                }
            )
        except OSError:
            pass
    state["waiters"].sort(key=lambda s: s["since"])
    return state


def linux_locks():
    # Match live kernel locks by device and inode, including queued blocking flocks.
    locks = {}
    for entry in read_text("/proc/locks", 2000000).splitlines():
        m = re.search(r"\b(?:READ|WRITE)\s+(-?\d+)\s+([0-9a-f]+):([0-9a-f]+):(\d+)\s", entry, re.IGNORECASE)
        if m:
            key = (int(m[2], 16), int(m[3], 16), int(m[4]))
            locks.setdefault(key, []).append((m[1], "->" in entry))
    return locks


def match_locks(paths, table):
    active = set()
    waiting = set()
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            continue
        key = (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino)
        for pid, queued in table.get(key, []):
            (waiting if queued else active).add(pid)
    return sorted(active), sorted(waiting)


def lock_owner(pid):
    proc = read_text(f"/proc/{pid}/comm", 65).strip() if pid.isdigit() else ""
    return line((proc + " · " if proc else "") + "PID " + pid)


def reservations(settings, index, gpu_id, locks, *, local=False):
    """Check only configured queue/lock paths. Absence of a provider means unknown."""
    state = {"leaseKnown": False, "waiters": []}
    q = settings.get("queue")
    if q:
        stem = q["stem"].replace("{index}", str(index))
        state = queue_state(Path(q["directory"]).expanduser(), stem, q.get("layout") == "shared")
    paths = []
    for pattern in settings.get("locks", []):
        if "{uuid}" in pattern and not re.fullmatch(r"GPU-[A-Fa-f0-9-]+", gpu_id):
            continue
        path = Path(pattern.replace("{index}", str(index)).replace("{uuid}", gpu_id)).expanduser()
        if not path.is_symlink():
            paths.append(path)
    if not paths:
        return state
    if local:
        for path in paths:
            if "lease" in state or not path.is_file():
                continue
            # lsof reports a held flock as W. Never open the file as a contender.
            lock = output(["/usr/sbin/lsof", "-nP", "-Fpcfl", str(path)], timeout=1)
            if re.search(r"(?m)^l[WXw]", lock):
                pid = re.search(r"(?m)^p(\d+)", lock)
                state.update(
                    leaseKnown=True,
                    lease={
                        "owner": "Local job",
                        "purpose": "GPU lock held",
                        "pid": pid[1] if pid else "",
                        "source": "flock",
                    },
                )
        return state
    if os.access("/proc/locks", os.R_OK) and any(os.access(p.parent, os.X_OK) for p in paths):
        state["leaseKnown"] = True
    held, queued = match_locks(paths, locks)
    if held and "lease" not in state:
        state["leaseKnown"] = True
        state["lease"] = {
            "owner": lock_owner(held[0]),
            "purpose": f"GPU {index} reserved",
            "pid": held[0],
            "source": "flock",
        }
    for pid in queued:
        state["waiters"].append({"owner": lock_owner(pid), "purpose": f"Waiting for GPU {index}", "since": 0})
    return state


def metal_clients():
    """A per-client cumulative counter, independent of process command lines."""
    raw = output(["/usr/sbin/ioreg", "-r", "-a", "-c", "AGXDeviceUserClient", "-d", "1"], 1.3)
    if not raw:
        return {}
    try:
        records = plistlib.loads(raw.encode())
        result = {}
        for entry in records:
            owner = re.fullmatch(r"pid (\d+), (.+)", entry.get("IOUserClientCreator", ""))
            if not owner or "IORegistryEntryID" not in entry:
                continue
            key = (int(owner[1]), line(owner[2], 80), entry["IORegistryEntryID"])
            result[key] = sum(int(info.get("accumulatedGPUTime", 0)) for info in entry.get("AppUsage", []))
        return result
    except (plistlib.InvalidFileException, KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return {}


def metal_activity(first, last, elapsed):
    result = {}
    if elapsed <= 0:
        return []
    for key, end in last.items():
        # Skip clients created during the sample and counters that reset.
        if key not in first or end <= first[key]:
            continue
        pid, name, _ = key
        result[pid, name] = result.get((pid, name), 0) + end - first[key]
    rows = []
    for (pid, name), ns in result.items():
        ms = round(ns / (elapsed * 1e6), 1)
        if pid > 0 and ms >= 10:
            rows.append({"name": name, "pid": pid, "gpuMS": ms})
    return sorted(rows, key=lambda r: -r["gpuMS"])


def mac_stats(helper, settings=None):
    settings = settings or {}
    data = {}
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        sample = pool.submit(output, [helper], 3) if helper else None
        first = metal_clients()
        start = time.monotonic()
        pm = (
            output(
                [
                    "/usr/bin/sudo",
                    "-n",
                    "/usr/bin/powermetrics",
                    "--samplers",
                    "tasks,cpu_power,gpu_power,thermal",
                    "--show-process-gpu",
                    "-i",
                    "550",
                    "-n",
                    "1",
                ],
                4,
            )
            if settings.get("privilegedPower")
            else ""
        )
        with contextlib.suppress(ValueError):
            data = json.loads(sample.result()) if sample else {}
        last = metal_clients()
        elapsed = time.monotonic() - start

    def match(expr, factor=1):
        # The dedicated GPU section follows the combined CPU/GPU estimate.
        values = re.findall(expr, pm, re.MULTILINE)
        return number(values[-1], factor) if values else None

    data["cpuName"] = output(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]) or "Apple Silicon"
    data["cpuWatts"] = match(r"^CPU Power:\s*([\d.]+) mW", 0.001)
    data["aneWatts"] = match(r"^ANE Power:\s*([\d.]+) mW", 0.001)
    thermal = re.search(r"Current pressure level:\s*(\w+)", pm)
    data["thermal"] = thermal[1] if thermal else None
    processes = metal_activity(first, last, elapsed)
    sampled = {p["pid"] for p in processes}
    for row in pm.splitlines():
        p = row.split()
        if len(p) < 9 or not p[-8].isdigit():
            continue
        app, pid, ms = " ".join(p[:-8]), int(p[-8]), number(p[-1])
        if pid > 0 and pid not in sampled and ms and ms >= 10 and app not in ("kernel_task", "powermetrics"):
            processes.append({"name": line(app, 80), "pid": pid, "gpuMS": ms})
    processes.sort(key=lambda x: -x["gpuMS"])
    util = match(r"^GPU HW active residency:\s*([\d.]+)%")
    if util is None:
        raw = output(["/usr/sbin/ioreg", "-r", "-c", "IOAccelerator", "-w0"])
        m = re.search(r'"Device Utilization %"=(\d+)', raw)
        util = number(m[1]) if m else None
    if data.get("cpu") is None:
        fallback = output(["/usr/bin/top", "-l", "2", "-s", "1", "-n", "0"], 3)
        m = re.findall(r"([\d.]+)% idle", fallback)
        data["cpu"] = number(100 - float(m[-1])) if m else None
    gpu = {
        "index": 0,
        "name": data["cpuName"],
        "util": util,
        "shared": True,
        "temperature": data.get("gpuTemp"),
        "watts": match(r"^GPU Power:\s*([\d.]+) mW", 0.001),
        "processes": processes[:12],
        **reservations(settings, 0, "", {}, local=True),
    }
    data["gpus"] = [gpu]
    data["tempLabel"] = "CPU peak"
    return data


def nvidia_stats(settings):
    smi = shutil.which("nvidia-smi")
    if not smi:
        return []
    q = "index,uuid,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,fan.speed,clocks.sm"
    rows = output([smi, "--query-gpu=" + q, "--format=csv,noheader,nounits"], 3)
    procq = "gpu_uuid,pid,process_name,used_gpu_memory"
    processes = output([smi, "--query-compute-apps=" + procq, "--format=csv,noheader,nounits"], 3)
    per_gpu = {}
    for proc in csv.reader(processes.splitlines(), skipinitialspace=True):
        if len(proc) >= 4 and proc[1].isdigit():
            per_gpu.setdefault(proc[0], []).append(
                {"pid": int(proc[1]), "name": line(os.path.basename(proc[2]), 72), "memory": number(proc[-1])}
            )
    table = linux_locks() if settings.get("locks") else {}
    gpus = []
    for row in csv.reader(rows.splitlines(), skipinitialspace=True):
        if len(row) != 11 or not row[0].isdigit():
            continue
        idx, uid, name = int(row[0]), row[1], row[2]
        gpus.append(
            {
                "index": idx,
                "name": line(name, 100),
                "util": number(row[3]),
                "memoryUsed": number(row[4]),
                "memoryTotal": number(row[5]),
                "temperature": number(row[6]),
                "watts": number(row[7]),
                "limit": number(row[8]),
                "fan": number(row[9]),
                "clock": number(row[10]),
                "shared": "GB10" in name,
                "processes": per_gpu.get(uid, []),
                **reservations(settings, idx, uid, table),
            }
        )
    return gpus


def linux_ticks():
    values = [int(v) for v in read_text("/proc/stat").splitlines()[0].split()[1:9]]
    return sum(values), sum(values[3:5])


def cpu_energy(privileged):
    e = "/sys/class/powercap/intel-rapl:0/energy_uj"
    raw = read_text(e)
    if not raw and privileged and os.path.exists(e):
        raw = output(["/usr/bin/sudo", "-n", "/usr/bin/cat", e], 1)
    return number(raw, 0.000001), time.monotonic()


def linux_sensors():
    temps, zones = [], []
    watts = None
    for path in Path("/sys/class/hwmon").glob("hwmon*"):
        name = read_text(path / "name").strip()
        if name in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal"):
            for t in path.glob("temp*_input"):
                v = number(read_text(t), 0.001)
                if v and 5 < v < 128:
                    temps.append(v)
        if name == "amd_hsmp_hwmon":
            watts = number(read_text(path / "power1_input"), 0.000001)
    for path in Path("/sys/class/thermal").glob("thermal_zone*"):
        name = read_text(path / "type").strip().lower()
        v = number(read_text(path / "temp"), 0.001)
        if v and 5 < v < 128:
            if "cpu" in name or "pkg_temp" in name:
                temps.append(v)
            elif name in ("acpitz", "soc-thermal", "soc0-thermal"):
                zones.append(v)
    return {
        "cpuTemp": max(temps or zones, default=None),
        "cpuWatts": watts,
        "tempLabel": "CPU peak" if temps else "SoC peak",
    }


def tegra_sample():
    raw = ""
    if shutil.which("tegrastats"):
        try:
            p = subprocess.Popen(
                ["tegrastats", "--interval", "400"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
            )
            try:
                import select

                if select.select([p.stdout], [], [], 1.6)[0]:
                    raw = p.stdout.readline(4096)
            finally:
                p.terminate()
                try:
                    p.wait(0.4)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        except OSError:
            pass

    return raw


def jetson(data, raw):
    def stat(expr, factor=1):
        m = re.search(expr, raw)
        return number(m[1], factor) if m else None

    util = stat(r"GR3D_FREQ\s+([\d.]+)%")
    if util is None:
        for path in glob.glob("/sys/devices/platform/*gpu*/load") + glob.glob(
            "/sys/devices/platform/*/*gpu*/load"
        ):
            util = number(read_text(path), 0.1)
            if util is not None:
                break
    data["systemWatts"] = stat(r"VDD_IN\s+([\d.]+)mW", 0.001)
    data["computeWatts"] = stat(r"VDD_CPU_GPU_CV\s+([\d.]+)mW", 0.001)
    data["cpuWatts"] = stat(r"\bVDD_CPU\s+([\d.]+)mW", 0.001)
    if data.get("cpuTemp") is None:
        data["cpuTemp"] = stat(r"(?i)cpu@([\d.]+)C")
    data["gpus"] = [
        {
            "name": "Jetson GPU",
            "index": 0,
            "shared": True,
            "util": util,
            "temperature": stat(r"(?i)gpu@([\d.]+)C"),
            "watts": stat(r"\bVDD_GPU\s+([\d.]+)mW", 0.001),
            "processes": [],
            "leaseKnown": False,
            "waiters": [],
        }
    ]


def intel_gpu(index, privileged=False):
    """i915 reports engine-busy nanoseconds. Report the busiest engine, never sum parallel engines."""
    intel = next(
        (
            p
            for p in Path("/sys/class/drm").glob("card[0-9]*")
            if re.fullmatch(r"card[0-9]+", p.name) and read_text(p / "device/vendor").strip() == "0x8086"
        ),
        None,
    )
    if not intel:
        return None
    pmu = Path("/sys/bus/event_source/devices/i915/events")
    known = ["rcs0", "ccs0", "bcs0", "vcs0", "vcs1", "vecs0"]
    events = ["i915/" + k + "-busy/" for k in known if (pmu / (k + "-busy")).is_file()]
    usage = []
    if events and privileged and os.path.exists("/usr/bin/perf"):
        try:
            result = subprocess.run(
                [
                    "/usr/bin/sudo",
                    "-n",
                    "/usr/bin/perf",
                    "stat",
                    "-a",
                    "-x,",
                    "-e",
                    ",".join(events),
                    "--",
                    "/usr/bin/sleep",
                    "0.45",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=2,
                encoding="utf-8",
                errors="replace",
                check=False,
                env=dict(os.environ, LC_ALL="C"),
            )
            for row in csv.reader(result.stderr.splitlines()):
                if len(row) < 4 or row[1] != "ns" or row[2] not in events:
                    continue
                busy, elapsed = number(row[0]), number(row[3])
                if busy is not None and elapsed:
                    usage.append(min(100.0, busy * 100 / elapsed))
        except (OSError, subprocess.SubprocessError):
            pass
    name = "Intel Graphics"
    if read_text(intel / "device/device").strip() == "0x7d67":
        name += " · Arrow Lake"
    return {
        "name": name,
        "index": index,
        "shared": True,
        "integrated": True,
        "util": round(max(usage), 1) if usage else None,
        "clock": number(read_text(intel / "gt_act_freq_mhz")),
        "processes": [],
        "leaseKnown": False,
        "waiters": [],
    }


def linux_stats(settings):
    privileged = settings.get("privilegedPower", False)
    cpuinfo = read_text("/proc/cpuinfo")
    name = re.search(r"(?m)^(?:model name|Hardware)\s*:\s*(.+)", cpuinfo)
    chip = read_text("/sys/firmware/devicetree/base/model").strip("\0")
    data = {"cpuName": line(name[1] if name else chip or platform.machine(), 90)}
    mem = {k: int(v) for k, v in re.findall(r"(\w+):\s+(\d+) kB", read_text("/proc/meminfo"))}
    if "MemTotal" in mem and "MemAvailable" in mem:
        data.update(
            memoryTotal=round(mem["MemTotal"] / 1024, 1),
            memoryUsed=round((mem["MemTotal"] - mem["MemAvailable"]) / 1024, 1),
        )
    data.update(linux_sensors())
    a, idle = linux_ticks()
    e, start = cpu_energy(privileged)
    # An integrated Jetson can have an nvidia-smi row with every sensor marked unavailable.
    if settings.get("jetson") or "jetson" in chip.lower():
        jetson(data, tegra_sample())
        data["gpus"][0].update(reservations(settings, 0, "", linux_locks() if settings.get("locks") else {}))
    else:
        data["gpus"] = nvidia_stats(settings)
        igpu = intel_gpu(max((g["index"] for g in data["gpus"]), default=-1) + 1, privileged)
        if igpu:
            data["gpus"].append(igpu)
    if settings.get("containers") and shutil.which("docker"):
        data["containers"] = [
            line(x, 90) for x in output(["docker", "ps", "--format", "{{.Names}}"], 1.8).splitlines()[:16]
        ]
    time.sleep(max(0.0, 0.5 - (time.monotonic() - start)))
    b, end_idle = linux_ticks()
    if b > a:
        data["cpu"] = number(100 * (1 - (end_idle - idle) / (b - a)))
    if e is not None and not data["cpuWatts"]:
        final, end = cpu_energy(privileged)
        if final is not None and final >= e:
            v = (final - e) / (end - start)
            if 0 < v < 1500:
                data["cpuWatts"] = number(v)
    return data


def machine(host, helper=None, settings=None, *, local=False):
    settings = settings or {}
    info = mac_stats(helper, settings) if local else linux_stats(settings)
    disk_path = Path(settings.get("disk", "/")).expanduser()
    disk = shutil.disk_usage(disk_path if disk_path.is_dir() else "/")
    info.update(
        host=host,
        online=True,
        sampled=now(),
        cores=os.cpu_count() or 1,
        diskFree=round(disk.free / (1024**3), 1),
        diskTotal=round(disk.total / (1024**3), 1),
        platform=platform.system() + " " + platform.release().split("-")[0],
        load=round(os.getloadavg()[0], 2),
    )
    for gpu in info["gpus"]:
        util = gpu.get("util")
        running = bool([p for p in gpu["processes"] if p["name"] != "WindowServer"])
        if util is not None and util >= (10 if local else 1):
            gpu["activity"] = "Active"
        elif running and not local:
            gpu["activity"] = "Resident"
        elif util is None:
            gpu["activity"] = "Unknown"
        else:
            gpu["activity"] = "Idle"
    return info
