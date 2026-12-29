"""Run one command; print exit status, wall seconds, and peak memory.

Usage: python3 -I review/measure.py LABEL CMD...
Core dumps are switched off for the child so an abort leaves no crash report.
"""
import os, resource, signal, sys, time

label, argv = sys.argv[1], sys.argv[2:]
t = time.perf_counter()
pid = os.fork()
if not pid:
    # 1 byte is the kernel's "do not pipe this dump to a handler" value.
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    try:
        os.execvp(argv[0], argv)
    finally:
        os._exit(127)
_, status, ru = os.wait4(pid, 0)
wall = time.perf_counter() - t
if os.WIFSIGNALED(status):
    how = f"killed by {signal.Signals(os.WTERMSIG(status)).name}"
else:
    how = f"exit {os.WEXITSTATUS(status)}"
print(f"{label:34} {how:18} {wall:6.2f} s  peak {ru.ru_maxrss / 1024:7.0f} MiB", flush=True)
