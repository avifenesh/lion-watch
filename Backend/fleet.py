"""Owner-selected machines. Addresses and private telemetry paths stay outside the app."""

import json
import os
import re
from pathlib import Path

from common import line

ID = re.compile(r"[a-z][a-z0-9_-]{0,47}")
ALIAS = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,126}")
LOCAL = {"id": "local", "name": "This Mac", "local": True}


def require(test, message):
    if not test:
        raise ValueError(message)


def route(value):
    require(isinstance(value, (list, tuple)) and 1 <= len(value) <= 4, "Use one to four SSH aliases.")
    require(all(isinstance(alias, str) and ALIAS.fullmatch(alias) for alias in value), "Invalid SSH alias.")
    return tuple(value)


def valid_path(value):
    return (
        isinstance(value, str)
        and value.startswith(("/", "~/"))
        and len(value) <= 512
        and re.fullmatch(r"[a-zA-Z0-9_. /+~-]+", value.replace("{index}", "0").replace("{uuid}", "GPU-ID"))
        and ".." not in Path(value).parts
    )


def sensors(settings):
    require(isinstance(settings, dict), "Expected a sensors object.")
    flags = {"privilegedPower", "containers", "jetson"}
    require(not set(settings) - flags - {"disk", "locks", "queue"}, "Unknown sensor setting.")
    for key in flags:
        require(type(settings.get(key, False)) is bool, "Sensor flags must be true or false.")
    if "disk" in settings:
        require(valid_path(settings["disk"]), "Expected an absolute disk path.")
    paths = settings.get("locks", [])
    require(isinstance(paths, list) and len(paths) <= 24 and all(map(valid_path, paths)), "Invalid lock paths.")
    if "queue" in settings:
        q = settings["queue"]
        require(isinstance(q, dict) and set(q) <= {"directory", "stem", "layout"}, "Invalid queue settings.")
        require(q.get("layout", "per-device") in ("per-device", "shared"), "Unknown queue layout.")
        require(valid_path(q.get("directory")), "Expected an absolute queue path.")
        stem = q.get("stem", "")
        require(
            isinstance(stem, str) and ALIAS.fullmatch(stem.replace("{index}", "0")),
            "Invalid queue filename.",
        )
    return settings


class Fleet:
    def __init__(self, config=None):
        config = {} if config is None else config
        require(isinstance(config, dict) and set(config) <= {"local", "remotes"}, "Expected local or remotes.")
        mac, remotes = config.get("local", {}), config.get("remotes", [])
        require(isinstance(mac, dict) and isinstance(remotes, list), "Expected local object and remotes list.")
        self.catalog, self.routes, self.sensors = [], {}, {}
        for i, row in enumerate([mac, *remotes]):
            keys = {"id", "name", "sensors"}
            if i:
                keys.update(["ssh", "fallback"])
            require(isinstance(row, dict) and not set(row) - keys, "Unexpected machine setting.")
            ident = row.get("id", "" if i else LOCAL["id"])
            require(isinstance(ident, str) and ID.fullmatch(ident), "Invalid machine identifier.")
            require(ident not in self.sensors, "Duplicate machine identifier.")
            name = row.get("name", ident if i else LOCAL["name"])
            require(isinstance(name, str) and name and name == line(name, 48), "Invalid machine name.")
            if i:
                self.routes[ident] = [route(row.get("ssh"))]
                if "fallback" in row:
                    self.routes[ident].append(route(row["fallback"]))
            self.catalog.append({"id": ident, "name": name, "local": i == 0})
            self.sensors[ident] = sensors(row.get("sensors", {}))
        self.names = {r["id"]: r["name"] for r in self.catalog}
        self.local = self.catalog[0]["id"]

    @classmethod
    def load(cls, root):
        path = Path(root) / "machines.json"
        try:
            info = path.lstat()
        except FileNotFoundError:
            return cls()
        require(
            path.is_file() and not path.is_symlink() and info.st_uid == os.getuid() and not info.st_mode & 0o022,
            "Use an owner-controlled machines.json file.",
        )
        require(info.st_size <= 131072, "The machine file is too large.")
        data = json.loads(path.read_text(encoding="utf-8"))
        require(isinstance(data, dict), "Expected a machine configuration object.")
        return cls(data)
