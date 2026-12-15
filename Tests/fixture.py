"""Fictional status for local macOS window tests and screenshots."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Backend"))
from common import now
from engine import DEFAULTS


def sample():
    t = now() - 22

    def session(name, status, summary, age, host="local", tool="Codex", prompt="", options=None, intent=""):
        ident = host + ":fixture:" + name
        return {
            "id": ident,
            "host": host,
            "title": name,
            "tool": tool,
            "kind": "codex" if tool == "Codex" else "tmux",
            "state": status,
            "summary": summary,
            "intent": intent,
            "updated": t - age,
            "assessed": True,
            "alert": bool(prompt),
            "alertKey": ident,
            "token": ident,
            "version": "v1",
            "question": prompt,
            "options": options or [],
            "writable": status != "terminal",
            "pasteOnly": status == "terminal",
        }

    sessions = [
        session(
            "Illustrated trail guide",
            "question",
            "The map is ready. The meeting point is still missing.",
            6,
            prompt="The map is ready. Which entrance did you book for the group?",
            options=["North gate", "East gate", "Visitor center"],
            intent="Build a printable trail map for new hikers.",
        ),
        session(
            "Audio cleanup",
            "running",
            "Removed the hum. Checking two tracks for clipping.",
            32,
            "studio",
            "claude",
        ),
        session(
            "Night sky timelapse",
            "waiting",
            "Frames rendered. Waiting for the video to finish encoding.",
            106,
            "render",
        ),
        session("Menu bar controls", "running", "Shortcuts work. Testing focus across displays.", 50),
        session("Photo archive", "done", "Sorted 240 pictures into albums and verified every original.", 810),
        session("render:0.0", "terminal", "Running ffmpeg.", 65, "render", "bash"),
    ]
    sessions[0]["id"] = "local:codex:11111111-1111-4111-8111-121212121212"
    sessions[0]["decision"] = "The itinerary doesn’t say which entrance you agreed on."
    sessions[1]["decision"] = "I asked for a listening check on the last two recordings before export."
    sessions[2]["decision"] = "The encoder is still working. I’ll check the result when it finishes."

    def gpu(index, name, util, watts, temperature, purpose="", shared=False):
        obj = {
            "index": index,
            "name": name,
            "util": util,
            "watts": watts,
            "temperature": temperature,
            "shared": shared,
            "activity": "Active" if util >= 8 else "Idle",
            "leaseKnown": True,
            "waiters": [],
            "processes": [],
        }
        if purpose:
            obj["lease"] = {"owner": "studio", "purpose": purpose, "expires": t + 1650, "source": "Device queue"}
            obj["processes"].append({"name": "encoder", "pid": 712, "memory": 3810})
        return obj

    def machine(host, chip, cpu, watts, temperature, gpus):
        return {
            "host": host,
            "cpuName": chip,
            "cores": 18,
            "sampled": t - 4,
            "online": True,
            "cpu": cpu,
            "cpuWatts": watts,
            "cpuTemp": temperature,
            "tempLabel": "CPU peak",
            "memoryUsed": 23500,
            "memoryTotal": 65536,
            "diskFree": 417,
            "diskTotal": 1024,
            "gpus": gpus,
        }

    local = machine("local", "Apple M3 Pro", 14, 3.4, 44.7, [gpu(0, "Apple M3 Pro", 6, 0.34, 41.5, shared=True)])
    local.update(systemWatts=18.2, fanRPM=1000, thermal="Nominal")
    intel = gpu(1, "Intel Graphics", 0, None, None, shared=True)
    intel.update(integrated=True, leaseKnown=False)
    studio = machine(
        "studio",
        "Intel Core i7",
        32,
        23.4,
        64,
        [gpu(0, "NVIDIA GeForce RTX 4070 Laptop GPU", 87, 118, 69, "Audio cleanup"), intel],
    )
    render = machine(
        "render",
        "AMD Ryzen 9",
        26,
        122,
        69,
        [
            gpu(i, "NVIDIA RTX 4090", n, round(n * 2.9 + 12, 1), 40 + n // 3, "Timelapse" if i == 0 else "")
            for i, n in enumerate([92, 0])
        ],
    )
    render["gpus"][0]["waiters"] = [{"owner": "lab", "purpose": "Texture preview", "since": t - 420}]
    machines = [
        local,
        studio,
        render,
        machine("lab", "AMD Ryzen 7", 7, 36, 52, [gpu(0, "NVIDIA RTX 3090", 14, 56, 46)]),
        {"host": "edge", "online": False, "sampled": t - 1, "gpus": [], "error": "No route to host"},
    ]
    names = {"local": "This Mac", "studio": "Studio", "render": "Render box", "lab": "Lab", "edge": "Edge"}
    catalog = [{"id": h, "name": name, "local": h == "local"} for h, name in names.items()]
    for row in sessions + machines:
        row.update(hostName=names[row["host"]], local=row["host"] == "local")
    history = [
        {"id": 25 - i, "at": t - i * 120, "agents": 5, "attention": 1 if not i else 0, "online": 4}
        for i in range(8)
    ]
    state = {
        "id": 25,
        "started": t - 8,
        "checked": t,
        "duration": 8,
        "sessions": sessions,
        "machines": machines,
        "notices": [],
        "model": "Codex",
        "reviewed": 3,
    }
    return {
        "type": "state",
        "phase": "",
        "prefs": dict(DEFAULTS, enabled=True, hosts=list(names)),
        "catalog": catalog,
        "activated": True,
        "snapshot": state,
        "history": history,
        "actions": [
            {
                "id": "d2",
                "target": sessions[1]["id"],
                "mode": "verify",
                "status": "sent",
                "title": "Audio cleanup",
                "message": "Check the last two recordings for clipping before export.",
                "reason": "The first pass only checked background noise.",
                "outcome": "Submitted to audio:0.0",
                "at": t - 64,
            },
            {
                "id": "d1",
                "target": sessions[3]["id"],
                "mode": "answer",
                "status": "sent",
                "title": "Menu bar controls",
                "message": "Test keyboard focus on both displays.",
                "reason": "The widget needs to follow the active display.",
                "outcome": "Sent to the running turn",
                "at": t - 143,
            },
        ],
        "chat": [],
        "next": state["started"] + DEFAULTS["interval"],
    }


if __name__ == "__main__":
    print(json.dumps(sample(), ensure_ascii=False))
