---
title: Speed
description: Measured times for bd list and bd ready in beads and in bd-lite, how they were measured, and how to run the same test yourself.
---

In these runs `bd list --json` and `bd ready --json` ran two to three times as fast in bd-lite as in beads 1.3.1. That saves about 65 to 135 ms per call on the Linux machine and about 360 to 560 ms on the Windows machine. An agent that calls `bd` many times in a session gets that time back on each call.

The numbers come from `scripts/speed.py` in the bd-lite repo. The tables come first. The method is below them, so you can judge the numbers and [run the test yourself](#run-it-yourself).

## Linux

A Linux mini PC.

- Date: 2026-12-13 UTC
- bd-lite: 0.2.0
- beads: 1.3.1
- Issues imported: 502
- Samples: 5 cold, 20 warm per command

Both tools returned the same rows in this run: 377 issues for `list` and 63 for `ready`.

| Tool | Command | State | Median ms | Min ms | Max ms |
| --- | --- | --- | ---: | ---: | ---: |
| beads | list | cold | 206.97 | 194.67 | 209.87 |
| beads | list | warm | 195.23 | 185.69 | 208.35 |
| beads | ready | cold | 131.79 | 130.02 | 136.56 |
| beads | ready | warm | 134.42 | 121.25 | 139.54 |
| bd-lite | list | cold | 74.32 | 71.90 | 96.75 |
| bd-lite | list | warm | 63.75 | 51.57 | 78.23 |
| bd-lite | ready | cold | 66.70 | 55.59 | 69.36 |
| bd-lite | ready | warm | 54.29 | 47.98 | 93.52 |

## Windows

A Windows 11 desktop.

- Date: 2026-12-12 UTC
- bd-lite: 0.1.24
- beads: 1.3.1
- Issues imported: 502
- Samples: 5 cold, 20 warm per command

Both tools returned the same rows in this run: 377 issues for `list` and 63 for `ready`.

| Tool | Command | State | Median ms | Min ms | Max ms |
| --- | --- | --- | ---: | ---: | ---: |
| beads | list | cold | 840.22 | 673.65 | 1241.57 |
| beads | list | warm | 922.80 | 781.66 | 1253.81 |
| beads | ready | cold | 758.44 | 493.20 | 814.03 |
| beads | ready | warm | 697.69 | 637.54 | 952.83 |
| bd-lite | list | cold | 376.68 | 324.91 | 419.78 |
| bd-lite | list | warm | 361.77 | 236.46 | 397.97 |
| bd-lite | ready | cold | 394.03 | 313.06 | 422.42 |
| bd-lite | ready | warm | 331.34 | 240.71 | 416.21 |

## How to read the tables

- Cold is a first call. Warm is one untimed call, then the timed calls one after another. [How it was measured](#how-it-was-measured) has the exact setup.
- Each table has 5 cold and 20 warm samples per command and shows the median, the lowest and the highest. Five samples is few, so read the cold rows as rough.
- Compare beads with bd-lite inside one table. The two tables come from different machines and different bd-lite versions (0.1.24 and 0.2.0), so the gap between the tables says more about the machines than about the tools.

## How it was measured

- Two read commands were timed: `bd list --json --limit 100000` and `bd ready --json --limit 100000`. No write was timed.
- The data is made up: 502 items in one repo, built by `tests/speed_data.py`. A quarter of them are closed. Each has a description of 220 characters and two labels. Seven in eight depend on another item, and a third carry one comment. Both tools got the same data through `bd import`.
- One sample is one new `bd` process. The clock starts before the process starts and stops when its output is complete, so process start is part of each number.
- beads is the real `bd` 1.3.1 in a repo made with `bd init --non-interactive`, with the storage that command sets up by default.
- bd-lite is its client plus a temporary server on a free port of the same machine. No network sits between them. With the server on another machine, add the round trip to each call.
- Environment variables that start with `BD_` or `BEADS_` are removed for both tools.

What a cold sample is for each tool:

- beads: each sample runs in a fresh copy of the imported repo.
- bd-lite: each sample follows a server restart and a deleted client mode cache (`modes.json`). The clock starts once the server answers its health check.

The file cache of the operating system is not cleared, so cold is not a first call after a reboot.

## What the numbers leave open

- The page records no CPU, disk or memory for either machine.
- The runs are not repeated for each release.
- Larger repos, write commands and beads with a shared Dolt server were not measured.

## Run it yourself

From a checkout of the bd-lite repo:

```bash
uv run --locked python scripts/speed.py --bd '<path to the beads bd>'
```

It works in a temp folder, starts its own bd-lite server on a free port and leaves your data and your running server alone. It prints the details and a table in the format used on this page.

| Flag | Default | What it sets |
| --- | --- | --- |
| `--bd` | `real_bd` from the client config | The beads `bd` to compare with |
| `--cold` | 5 | Cold samples per command |
| `--warm` | 20 | Warm samples per command |
| `--beads` | 502 | Number of items to make |

When it cannot measure beads:

- With no beads `bd` given or set up, it measures bd-lite alone and prints `beads: not measured (no native bd configured)`.
- If `--bd` points at bd-lite's own `bd`, it stops with `speed: native bd reports bd-lite, pass --bd with the native beads executable`.
- If the beads side fails, it still prints the bd-lite rows and exits 1.
