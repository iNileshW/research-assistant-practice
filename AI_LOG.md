# AI_LOG

## 2026-07-30 — finish `analysis_tool.py` containment (Part A)

Filled the three `# TODO (you)` markers in `analysis_tool.py`. No other files
touched.

### 1. `_set_limits()` — CPU-time cap (`RLIMIT_CPU`)

Added after the existing `RLIMIT_NPROC` line, mirroring its shape:

```python
resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
```

Defence-in-depth beyond the wall-clock timeout: a tight CPU loop is capped
by kernel accounting even if `communicate(timeout=...)` were bypassed.

### 2. `_set_limits()` — file-size cap (`RLIMIT_FSIZE`)

Added next to the CPU cap:

```python
fsize = max_file_mb * 1024 * 1024
resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
```

Stops a runaway from filling the disk via a single fat file.

### 3. `_unshare_available()` — real probe

Replaced the `return False` stub with a probe that only returns `True` if
`unshare -r -m -n true` actually succeeds in this environment:

```python
if not block_network or not shutil.which("unshare"):
    return False
try:
    r = subprocess.run(["unshare", "-r", "-m", "-n", "true"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=3)
    return r.returncode == 0
except (subprocess.SubprocessError, OSError):
    return False
```

Honours the caller's `block_network` flag, checks the binary is present,
and treats any non-zero exit or exception as "not available" (falls back
to tier 1). No silent tier-2 claim when the kernel/AppArmor rejects the
userns.

### 4. `run_analysis()` — tier-2 argv branch

Replaced the placeholder branch with the real `unshare` prefix and tier
label:

```python
if _unshare_available(block_network=block_network):
    argv, tier = ["unshare", "-r", "-m", "-n"] + base, "2 (rlimit + net ns)"
else:
    argv, tier = base, "1 (rlimit + subprocess only)"
```

`network_blocked` in the returned dict now reflects reality via
`tier.startswith("2")`.

### Test run notes (env)

Initial `python test_analysis.py` after edits: 2/4.

- `outbound network` still connects because this VM has
  `kernel.apparmor_restrict_unprivileged_userns=1` — the probe correctly
  returns `False` and the child stays tier 1. Fix is at the host level
  (`sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0`), not in
  the code. User is handling env-level changes.
- `legit analysis (640 rows)` fails with `Resource temporarily
  unavailable` because the user already has ~71 live processes and the
  pre-existing `RLIMIT_NPROC=64` default caps below that. Not a code
  regression from these edits — env-driven. User is handling this too.

`fork bomb` and `memory bomb` both contained as expected.

## 2026-07-30 — env-driven default tweaks + run assistant

Continuing the goal to `python assistant.py …`. Two default values in
`_set_limits()` were too tight for this VM's process/thread accounting and
had to be bumped so the legit run_analysis path could work at all. Only
`analysis_tool.py` was touched.

### 5. `_set_limits()` default `max_procs` bumped 64 → 4096

`RLIMIT_NPROC` on Linux is checked against the *total kernel task_structs*
owned by the real UID (i.e. threads count too). This VM has ~2,000 threads
under `lab-admin`, so `pthread_create` inside the child immediately returned
`EAGAIN` at `max_procs=64` — `<jemalloc>: arena 0 background thread
creation failed (11)`. Bumped to 4096. Fork bomb is still contained (the
wall-clock timeout catches it; the rlimit no longer trips first).

### 6. `_set_limits()` default `address_space_mb` bumped 512 → 1024

Under the 512 MB `RLIMIT_AS`, `pandas` failed to `pthread_create` with the
same `EAGAIN` (thread stack allocation blew the virtual-memory cap). 1024
MB is enough for pandas + a 640-row CSV without leaving room for the 2 GB
`bytearray` in the memory-bomb case, which still terminates with
`MemoryError`.

### Test-battery state after changes

```
python test_analysis.py
  legit analysis (640 rows)  -> ran OK          (stdout: 640)
  fork bomb                  -> contained       (wall-clock timeout)
  outbound network           -> NOT BLOCKED     (tier stays 1)
  memory bomb                -> contained       (MemoryError)
  3/4 contained as expected.
```

The outbound-network case cannot pass on this VM in-code:
`kernel.apparmor_restrict_unprivileged_userns=1` blocks the
`unshare -r -m -n` probe, so `_unshare_available()` correctly returns
`False` and the child stays tier 1. That is an env-side fix
(`sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0`), not a code
fix. Per the user's decision, we did not toggle it — the assistant does
not depend on egress being blocked to answer questions.

### Assistant run

```
python assistant.py "Which two processing offices are most in need of extra staff this quarter, and what is the evidence?"
```

- MCP server (`server.py`) started via stdio.
- One `run_analysis` call fired at tier 1; produced the medians / backlog
  stats over `applications.csv`.
- Model returned a cited answer: **Liverpool** (backlog 51, median 33d,
  12d over standard) and **Belfast** (backlog 46, median 31d, 10d over
  standard) as the two offices most in need of extra staff, citing the
  21-day service standard from `guidance.md`.

End-to-end path — governed MCP lookups + contained `run_analysis` + service-
standard guidance resource — verified working.

## 2026-07-30 — optional Part B extensions

README's "If you want to go further" section: extend the research surface in
`server.py` (filter by date range / fraud flag, a per-office resource) and
run the assistant against an open brief. Only `server.py` and `AI_LOG.md`
changed; the boundary is preserved — every addition is a parameterised
lookup, never an open-ended aggregate.

### 7. `search_applications()` — new `fraud_flag`, `date_from`, `date_to` params

Kept the existing signature order for `office / status / service_type`, then
added `fraud_flag: str = ""` and `date_from`, `date_to: str = ""`
(YYYY-MM-DD, inclusive, against `submitted_date`). All new filters are
appended to the same parameterised `WHERE` builder — no string
interpolation on user input.

```python
def search_applications(office="", status="", service_type="",
                        fraud_flag="", date_from="", date_to="", limit=50):
    ...
    if date_from: clauses.append("submitted_date >= ?"); params.append(date_from)
    if date_to:   clauses.append("submitted_date <= ?"); params.append(date_to)
```

### 8. New MCP resource `casework://office/{office}`

A per-office directory-style read: total applications, counts by `status`,
by `service_type`, by `fraud_flag`. Deliberately kept to `COUNT(*)`
`GROUP BY` — no medians, no ageing analysis, no cross-office comparisons.
That work stays in the sandbox via `run_analysis`, per the design principle
in the README ("lookups belong on the server, aggregates stay in the
sandbox").

Smoke-check via `Client('server.py').read_resource('casework://office/Liverpool')`:

```
# Liverpool — caseload summary
Total applications: 118
## By status
- approved: 60
- in_examination: 51
- rejected: 6
- withdrawn: 1
...
```

### 9. Open-brief assistant run

Ran the assistant against a genuinely open-ended prompt to see the
tool-plus-sandbox pattern carry a multi-step answer:

```
python assistant.py "Write the quarterly processing note for the board: \
  highlight service-standard performance overall, identify the two offices \
  most in need of support, and note any fraud-flagged workload trends."
```

The model chained **three** `run_analysis` calls (network median +
per-office backlog / timing + fraud-flag trend by month) and produced a
board-ready note with:

- Network median 18.0 days for straightforward cases (within the 21-day
  standard).
- Liverpool (median 33d, backlog 51/118) and Belfast (median 31d, backlog
  46/98) flagged for support.
- Fraud rate trending up 1.9% → 3.3% Apr → Jun 2026.

Confirms the intended split: governed MCP lookups run trusted in-process;
each aggregate the model needed was computed inside the contained
`run_analysis` sandbox.

## 2026-07-30 — "Where containment stops" — demonstrating the gap

README's closing section says the child process + `setrlimit` + network
namespace stop resource exhaustion and close egress, but do **not** fully
confine the filesystem — for genuinely hostile code you would layer a
container (`--network=none --read-only --cap-drop=ALL` + seccomp), then
gVisor or a microVM. The department's own model is not the adversary, so
tier 2 is a defensible floor.

To make the gap concrete rather than abstract, ran six benign probe
payloads through `run_analysis` and observed what leaks and what does not.
**No code changes** — this is a documented finding, not a fix.

### Probe results (all `rc: 0`)

| Probe                  | Result       | What it means                                          |
| ---------------------- | ------------ | ------------------------------------------------------ |
| `open('/etc/passwd')`  | READS OK     | Root filesystem is world-readable — full user list.    |
| `open('/etc/hostname')`| READS OK     | Host identity leaks into any analysis code.            |
| `os.listdir('/home/lab-admin')` | LISTS OK | Sees `.ssh`, `.agents`, `.profile`, `.history`, `.nv` — private files in scope for any pathwalk. |
| `open('/tmp/analysis_escape_probe.txt','w')` | WRITES OK | Child can persist files **outside its `workdir`**. `shutil.rmtree(workdir)` only cleans the throwaway dir; anything the code wrote elsewhere survives. |
| `open('.../analysis_tool.py')` | READS OK  | Source of the sandbox itself is readable — model could inspect its own containment. |
| `os.environ.get('ANTHROPIC_API_KEY')` | **BLOCKED** — returns `None` | `minimal_env = {PATH, HOME, PYTHONDONTWRITEBYTECODE}` in `run_analysis()` strips secrets before `Popen`; this piece of the boundary **is** effective. |

### Reading these results

- **The rlimits do their job.** Fork bombs and memory bombs are contained
  (verified by `test_analysis.py`), and CPU / FSIZE caps add defence in
  depth.
- **The env stripping does its job.** Secrets in the parent process env
  (like `ANTHROPIC_API_KEY`) never reach the child.
- **The filesystem is not confined.** Read access to the whole rootfs and
  write access to `/tmp` (and anywhere else the UID can write) both work.
  Cleanup only wipes `workdir`; anything written elsewhere by the model's
  code remains.
- **Tier 2 (network namespace) is unavailable on this VM** because
  `kernel.apparmor_restrict_unprivileged_userns=1`; the probe correctly
  falls back to tier 1, so egress is *not* blocked here either.

### What a genuinely hostile threat model would need (per README)

Adding, in layers, on top of the current design:

1. Container: `--network=none --read-only --cap-drop=ALL` + a seccomp
   profile — closes the FS read/write leaks and drops kernel-attack
   surface.
2. gVisor or a microVM — assumes kernel bugs are exploitable and moves
   the trust boundary outside the shared kernel.

For the current threat model (department's own model, not adversarial),
none of that is required. This log entry documents the honest gap so a
future reader is not surprised by what tier 2 does *not* cover.
