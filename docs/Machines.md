# Machines and GPU reservations

[Leo](../README.md) works on the local Mac without a machine file. To add Linux, use aliases you already trust in SSH. Leo runs its Python collector over standard input and leaves no agent installed on the remote host. It checks host keys and disables agent, X11 and port forwarding on the SSH commands it constructs.

## Add a Linux host

1. Confirm that your Mac can reach the machine with noninteractive SSH, a verified host key and `python3` 3.9 or newer. The remote user needs access to the sessions you want to monitor. Use only machines and intermediate hosts you trust.
2. In **Settings**, click **Open data folder**. Create `machines.json` there. Here is a complete example for an existing SSH alias named `studio`.

```json
{
  "local": { "name": "This Mac" },
  "remotes": [
    { "id": "studio", "name": "Studio", "ssh": ["studio"] }
  ]
}
```

3. Keep the file private. Leo rejects symlinks, files owned by another user, group or world writable files, unknown fields and malformed routes. To restrict the file to your account, run `chmod 600 "$HOME/Library/Application Support/Leo/machines.json"`.
4. Restart Leo and enable **Studio** under **Settings → Machines**. The local Mac stays selected. If the configuration is invalid, Leo stays off and shows a warning. Correct the file and restart.

The [example file](../machines.example.json) also shows a two-hop route. In `"ssh": ["gateway", "renderer"]`, the Mac connects to `gateway`, then the gateway runs SSH to `renderer` using its own trust settings. Each hop needs a verified key and noninteractive authentication. You can instead use a single SSH alias configured with ProxyJump. A `fallback` array is for another route to the **same machine**. Leo won’t retry a send on an alternate route or fall back after a host-key error.

Choose a stable, unique `id` for each machine using lowercase letters, numbers, underscores and hyphens, starting with a letter. The display `name` can change. Keep the same ID for the same machine because session preferences and history use it. Keep usernames, keys, tokens and SSH options in your existing SSH setup.

## What the numbers mean

**Activity** and **reservations** are separate. An idle sample can belong to someone else’s lease. Leo only observes reservation data. He never takes or releases a lock.

| Reading | Interpretation |
| --- | --- |
| Active | At least 1% GPU utilization on Linux or 10% on the Mac, where light display activity is common. |
| Resident | A Linux GPU process is present with low or unavailable measured activity. |
| Idle | The sample is below the activity threshold and passes the process check for that platform. |
| Unknown or — | The sensor or reservation source was unavailable. Check the timestamp before relying on the result. |
| Leased or queued | A configured reservation source reported a holder or waiting request. The counts can overlap with active cards. |

Click **GPUs**, then a machine, to see CPU usage, temperature, system power, GPU power, memory, disk space, processes and queues where available. The Mac samples Metal client counters and available hardware sensors. NVIDIA uses `nvidia-smi`. Intel integrated graphics use available i915 counters. Jetson uses `tegrastats` or kernel load readings. Shared chip power is labelled separately. Short-lived processes, hidden sensors and unsupported power rails can be missing.

## Optional sensors and queues

The `sensors` object belongs inside `local` or an individual remote entry. All routes and sensor paths stay in your local configuration. A remote receives only the probe and settings or action intended for that machine.

```json
{
  "disk": "/srv/render",
  "locks": ["/var/lock/render/gpu-{index}.lock"],
  "queue": {
    "directory": "~/.local/state/render-queue",
    "stem": "gpu-{index}",
    "layout": "per-device"
  }
}
```

- `disk` selects the filesystem to sample. The default is `/`.
- `locks` lists paths watched for held file locks. Linux matches device and inode in `/proc/locks`, including waiting processes. The Mac uses `lsof` for held locks. Templates can contain `{index}` and `{uuid}` for NVIDIA GPU identifiers.
- `queue` reads plain `key=value` lines from a `<stem>.lease` file. A lease uses `expires` in Unix seconds with optional `who`, `for` and `pid`. Live tickets under `<stem>.waiters/` use `who`, `for`, optional `pid` and `at` in Unix nanoseconds. The `shared` layout uses `waiters/` instead. Tickets need a heartbeat within 30 seconds for per-device queues or 90 seconds for shared queues.
- `containers` enables collection of running Docker container names. `jetson` selects the integrated GPU probe when automatic detection is unavailable.
- `privilegedPower` defaults to `false`. Enabling it permits fixed, noninteractive `sudo -n` calls to `powermetrics` on macOS or to read RAPL energy and sample Intel GPU counters with `perf` on Linux. Leo makes no changes to sudoers. Leave it disabled if you don’t already have suitable access.

Without a compatible reservation source Leo cannot establish whether a GPU is free. The configuration parser is in [fleet.py](../Backend/fleet.py) and the collectors are in [metrics.py](../Backend/metrics.py).
