"""Figure 1: number of queries each configuration solved within a given time.

Usage: python3 analysis/cactus.py [results_dir] OUTPUT.{svg,pdf,png}
Needs matplotlib. Structural sat (free-output) queries are left out; the time is the median of three runs.
"""
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from report import Run, read  # noqa: E402

SERIES = [  # config, legend, colour, line style, marker
    ("z3ff", "Z3 5.3.3", "#257de0", "-", "o"),
    ("cvc5ff_split", "cvc5 1.4.2 (split)", "#f47230", "--", "^"),
    ("cvc5ff_gb", "cvc5 1.4.2 (gb)", "#00b894", ":", "s"),
]
T_MIN, T_MAX = 0.01, 300


def main():
    args = sys.argv[1:]
    out = args.pop()
    res = args[0] if args else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results")
    m = Run(read(os.path.join(res, "main", "results.csv")))
    plt.rcParams.update({"font.size": 8, "font.family": "DejaVu Sans", "axes.linewidth": 0.6,
                         "xtick.major.width": 0.6, "ytick.major.width": 0.6, "svg.fonttype": "path"})
    fig, ax = plt.subplots(figsize=(3.4, 2.4))
    handles = []
    for cfg, label, colour, style, marker in SERIES:
        t = sorted(m.time(q, cfg) for q in m.queries if m.solved(q, cfg) and m.meta[q]["free_output"] != "1")
        ax.step([T_MIN] + t + [T_MAX], [0] + list(range(1, len(t) + 1)) + [len(t)], where="post",
                color=colour, ls=style, lw=1.3)
        ax.plot(t[9::10], list(range(10, len(t) + 1, 10)), marker, color=colour, ms=3.5, mfc="white", mew=1.0)
        handles.append(plt.Line2D([], [], color=colour, ls=style, marker=marker, ms=3.5, mfc="white", lw=1.3))
        sys.stderr.write("%s: %d solved, slowest %.2f s\n" % (label, len(t), t[-1]))
    ax.set_xscale("log")
    ax.set_xlim(T_MIN, T_MAX)
    ax.set_ylim(0, 105)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Solved (#)")
    ax.grid(True, which="major", color="#dddddd", lw=0.5)
    ax.set_axisbelow(True)
    ax.legend(handles, [s[1] for s in SERIES], title="Solver", loc="lower right", fontsize=7, title_fontsize=7,
              framealpha=1, edgecolor="#cccccc")
    fig.tight_layout(pad=0.3)
    fig.savefig(out, dpi=300, metadata={"Date": None} if out.endswith(".svg") else None)


if __name__ == "__main__":
    main()
