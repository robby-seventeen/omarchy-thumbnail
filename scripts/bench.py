"""Time thumbnailers over a directory, one process at a time, interleaved.

Usage: python3 -I scripts/bench.py CORPUS OUT_JSON REPS TOOL...
TOOL is vips (plug-ins on, as on Omarchy), vips-nomod (plug-ins off), or rust.
Reports the per-image median over REPS, after one unmeasured warm-up run each.
"""
import collections, json, os, pathlib, statistics, sys, tempfile, time

root = pathlib.Path(__file__).resolve().parent.parent
usr = root / ".tools/vips/usr"
lib = usr / "lib/x86_64-linux-gnu"
corpus, dest, reps, tools = pathlib.Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4:]
base = {"PATH": "/usr/bin", "HOME": "/nonexistent", "VIPS_CONCURRENCY": "1", "LD_LIBRARY_PATH": str(lib)}
mod = base | {"VIPSHOME": str(usr / "lib"),
              "MAGICK_CODER_MODULE_PATH": str(lib / "ImageMagick-7.1.2/modules-Q16/coders"),
              "MAGICK_CONFIGURE_PATH": f"{root}/.tools/vips/etc/ImageMagick-7"}
if not tools or set(tools) - {"vips", "vips-nomod", "rust"}:
    sys.exit(__doc__)


def command(tool, src, out):
    if tool == "rust":
        exe = str(root / "target/release/omarchy-thumbnail")
        return [exe, str(src), out, "--size", "1536x864"], {"PATH": "/usr/bin"}
    exe = str(usr / "bin/vipsthumbnail")
    return [exe, str(src), "--size", "1536x864", "--smartcrop=centre", "--path", out + "[Q=82,strip]"], mod if tool == "vips" else base


def run(tool, src, out):
    argv, env = command(tool, src, out)
    null = [(os.POSIX_SPAWN_OPEN, fd, "/dev/null", os.O_WRONLY, 0) for fd in (1, 2)]
    t = time.perf_counter()
    pid = os.posix_spawn(argv[0], argv, env, file_actions=null)
    _, status, ru = os.wait4(pid, 0)
    wall = time.perf_counter() - t
    return wall * 1e3, (ru.ru_utime + ru.ru_stime) * 1e3, ru.ru_maxrss / 1024, status


files = sorted(corpus.resolve().iterdir())
res = {t: {} for t in tools}
with tempfile.TemporaryDirectory(dir=root / "out") as d:
    for f in files:
        rows = collections.defaultdict(list)
        for r in range(reps + 1):
            for t in tools:
                x = run(t, f, f"{d}/o.jpg")
                if r:
                    rows[t].append(x)
        for t, x in rows.items():
            res[t][f.name] = dict(wall=statistics.median(a[0] for a in x), cpu=statistics.median(a[1] for a in x),
                                  rss=max(a[2] for a in x), ok=all(a[3] == 0 for a in x))
json.dump(res, open(dest, "w"), indent=1)

kinds = sorted({f.name.split("-")[0] for f in files})
print(f"{len(files)} images, {reps} runs each, median ms wall / cpu, peak MiB")
print("group".ljust(8), "n ", *(t.rjust(24) for t in tools))
for k in kinds + ["ALL"]:
    names = [f.name for f in files if k in ("ALL", f.name.split("-")[0])]
    cells = []
    for t in tools:
        ok = [res[t][n] for n in names if res[t][n]["ok"]]
        fails = len(names) - len(ok)
        if not ok:
            cells.append("all failed".rjust(24)); continue
        cells.append((f"{statistics.mean(o['wall'] for o in ok):.0f} / {statistics.mean(o['cpu'] for o in ok):.0f} / {max(o['rss'] for o in ok):.0f}"
                      + (f" ({fails} fail)" if fails else "")).rjust(24))
    print(k.ljust(8), str(len(names)).ljust(2), *cells)
