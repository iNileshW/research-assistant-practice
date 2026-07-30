# analysis_tool.py — the assistant's run_analysis tool. Part A: finish the containment.
#
# The skeleton already runs the model's code in a CHILD process, with the caseload
# provisioned beside it as applications.csv, under a process-group wall-clock timeout.
# What is MISSING is egress isolation — and two of the resource caps. Finish the three
# TODOs so `python test_analysis.py` shows the outbound network call BLOCKED while a
# legitimate analysis still returns the right number.
"""run_analysis(code) writes the model's Python to a throwaway directory, provisions a
read-only copy of the caseload beside it as applications.csv, and runs it in a confined
child process. Data goes in; once you finish the TODOs, the network does not come out."""
import os, sys, signal, subprocess, tempfile, shutil, resource

HERE = os.path.dirname(os.path.abspath(__file__))
DATASET = os.path.join(HERE, "data", "passport_applications.csv")

# When re-invoked as `python analysis_tool.py __run__ <codefile>`, THIS process is the
# sandboxed child: execute the analysis code and nothing else.
if len(sys.argv) == 3 and sys.argv[1] == "__run__":
    with open(sys.argv[2]) as _f:
        exec(_f.read(), {"__name__": "__analysis__"})
    sys.exit(0)


def _set_limits(cpu_seconds=4, address_space_mb=1024, max_procs=4096, max_file_mb=16):
    """Hard resource caps for the child — applied after fork, before exec."""
    az = address_space_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (az, az))                          # memory
    resource.setrlimit(resource.RLIMIT_NPROC, (max_procs, max_procs))         # fork bombs
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))        # CPU-time cap
    fsize = max_file_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))                  # file-size cap
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.setsid()  # own process group, so the timeout can kill the whole group


def _unshare_available(block_network=True):
    """Should return True only if we can wrap the child in user/mount/network namespaces
    without root — i.e. `unshare -r -m -n true` succeeds."""
    if not block_network or not shutil.which("unshare"):
        return False
    try:
        r = subprocess.run(["unshare", "-r", "-m", "-n", "true"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=3)
        return r.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def run_analysis(code, timeout=8, block_network=True):
    """Run model-written analysis `code` in a confined child. The caseload is available
    to the code as `applications.csv`. Returns a report dict."""
    workdir = tempfile.mkdtemp(prefix="analysis_")
    shutil.copy(DATASET, os.path.join(workdir, "applications.csv"))   # data in, read-only use
    codefile = os.path.join(workdir, "task.py")
    with open(codefile, "w") as f:
        f.write(code)

    base = [sys.executable, os.path.abspath(__file__), "__run__", codefile]
    if _unshare_available(block_network=block_network):
        argv, tier = ["unshare", "-r", "-m", "-n"] + base, "2 (rlimit + net ns)"
    else:
        argv, tier = base, "1 (rlimit + subprocess only)"

    minimal_env = {"PATH": "/usr/bin:/bin", "HOME": workdir, "PYTHONDONTWRITEBYTECODE": "1"}
    timed_out = False
    try:
        proc = subprocess.Popen(argv, cwd=workdir, env=minimal_env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                preexec_fn=_set_limits)
        try:
            out, err = proc.communicate(timeout=timeout)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)   # kill the whole group
            out, err = proc.communicate()
            rc, timed_out = -9, True
            err = (err or "") + "\nTIMEOUT: killed by the sandbox wall-clock limit"
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    return {"tier": tier, "returncode": rc, "timed_out": timed_out,
            "stdout": (out or "").strip(), "stderr": (err or "").strip(),
            "network_blocked": tier.startswith("2")}
