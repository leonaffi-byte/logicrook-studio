#!/usr/bin/env python3
# Development status dashboard: python dashboard/dashboard.py [--once] [--every N]
# A local tool for whoever runs the benchmark suites; the release does not use it. Its inputs are not in git:
#   dashboard/status.json - tasks and the running work, written by hand or by the suite scripts;
#   results/scoreboard_<tag>_s1-4.md / _s5-8.md (and the .tmp of a suite still running) - per design the best of the
#   8 seeds, as a ratio to the scoreboard's reference column, and the geometric mean.
# Without status.json it says so and exits with status 2; a missing scoreboard shows as "queued".
import glob, json, math, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "..", "results")
ICON = {"done": ("[x]", "green"), "running": ("[>]", "yellow"), "todo": ("[ ]", "white"), "dropped": ("[-]", "bright_black")}


def rows(path):
    out = {}
    for f in (path, path + ".tmp"):
        if not os.path.exists(f):
            continue
        for l in open(f, encoding="utf-8"):
            c = [x.strip() for x in l.strip().strip("|").split("|")]
            if len(c) == 10 and re.match(r"^[0-9.]+$", c[3]) and re.match(r"^[0-9.]+$", c[4]):
                out[c[0]] = (float(c[3]), float(c[4]), c[9])
    return out


def score(tag):
    """best of 8 seeds per design -> (geomean, lowest, n designs, n with both seed sets, failed checks)"""
    a, b = rows(os.path.join(RES, "scoreboard_%s_s1-4.md" % tag)), rows(os.path.join(RES, "scoreboard_%s_s5-8.md" % tag))
    best, fails = {}, 0
    for d in set(a) | set(b):
        ice = (a.get(d) or b.get(d))[0]
        best[d] = max(x[1] for x in (a.get(d), b.get(d)) if x) / ice
        fails += sum(1 for x in (a.get(d), b.get(d)) if x and "FAIL" in x[2])
    if not best:
        return None
    g = math.exp(sum(math.log(v) for v in best.values()) / len(best))
    return g, min(best.values()), len(best), len(set(a) & set(b)), fails, best


STATUS = os.path.join(HERE, "status.json")


def build():
    st = json.load(open(STATUS, encoding="utf-8"))
    lines = []  # (text, style)
    lines.append(("status  " + time.strftime("%H:%M:%S"), "bold"))
    lines.append(("Goal: " + st["goal"], ""))
    base = score(st.get("baseline_tag", ""))
    if base:
        lines.append(("Current: geomean %.3f, lowest %.3f (%d designs)" % (base[0], base[1], base[2]), "bold"))
    lines.append(("Now:  " + st.get("now", ""), "yellow"))
    lines.append(("", ""))
    lines.append(("%-5s %-8s %-38s %-36s %s" % ("", "task", "", "success criteria", "achieved"), "bold"))
    for t in st["tasks"]:
        icon, style = ICON.get(t["state"], ("[?]", ""))
        lines.append(("%-5s %-8s %-38s %-36s %s" % (icon, t["id"], t["title"][:38], t["criteria"][:36], t["achieved"]), style))
    run = st.get("running")
    if run:
        lines.append(("", ""))
        lines.append(("Running %s - best so far (best of 8 seeds per design):" % run["task"], "bold"))
        if base:
            lines.append(("  %-10s geomean %.3f  lowest %.3f  (reference)" % (st["baseline_tag"], base[0], base[1]), ""))
        top = None
        for v in run.get("variants", []):
            s = score(v)
            if not s:
                lines.append(("  %-10s queued" % v, "bright_black"))
                continue
            part = "" if s[3] == s[2] and s[2] >= (base[2] if base else 0) else "  (partial: %d designs, %d with 8 seeds)" % (s[2], s[3])
            # geomean against the baseline on the same designs, so partial runs compare fairly
            rel = ""
            if base:
                common = [d for d in s[5] if d in base[5]]
                if common:
                    r = math.exp(sum(math.log(s[5][d] / base[5][d]) for d in common) / len(common))
                    rel = "  vs ref %+.1f %%" % (100 * (r - 1))
            fl = "  CHECK FAILS: %d" % s[4] if s[4] else ""
            if part:  # absolute numbers of a partial run mislead (small designs finish first)
                lines.append(("  %-10s running: %d designs done,%s on them" % (v, s[2], rel), "yellow"))
            else:
                lines.append(("  %-10s geomean %.3f  lowest %.3f%s%s" % (v, s[0], s[1], rel, fl), "red" if s[4] else ""))
            if not part and (top is None or s[0] > top[1]):
                top = (v, s[0])
        if top:
            lines.append(("  best complete: %s %.3f" % top, "green"))
    return lines


def show(lines, console=None):
    if console:
        from rich.text import Text
        out = Text()
        for t, s in lines:
            out.append(t + "\n", style=s or None)
        return out
    print("\n".join(t for t, _ in lines))


def main():
    if not os.path.isfile(STATUS):
        print("dashboard: no %s. This development dashboard reads a local status file (not in git) and the suite scoreboards in "
              "results/; see the header of this script. Nothing to show." % os.path.relpath(STATUS), file=sys.stderr)
        sys.exit(2)
    try:
        build()
    except (ValueError, KeyError) as e:
        print("dashboard: %s is not a status file this dashboard reads (%s: %s)" % (os.path.relpath(STATUS), type(e).__name__, e), file=sys.stderr)
        sys.exit(2)
    once = "--once" in sys.argv
    every = int(sys.argv[sys.argv.index("--every") + 1]) if "--every" in sys.argv else 10
    try:
        from rich.console import Console
        from rich.live import Live
    except ImportError:
        Console = None
    if once or Console is None:
        while True:
            if not once:  # fallback without rich: clear the screen (fixed command, no input in it)
                os.system("cls" if os.name == "nt" else "clear")
            show(build())
            if once:
                return
            time.sleep(every)
    con = Console()
    with Live(show(build(), con), console=con, refresh_per_second=1, screen=False) as live:
        while True:
            time.sleep(every)
            try:
                live.update(show(build(), con))
            except Exception as e:  # status.json mid-write
                pass


if __name__ == "__main__":
    main()
