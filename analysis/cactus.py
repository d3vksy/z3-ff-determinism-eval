"""Figure 2: solve time of the queries each configuration solved, fastest first.

Usage: python3 analysis/cactus.py [results_dir] > analysis/out/fig2_cactus.svg
Structural sat (free-output) queries are left out; the time is the median of three runs.
"""
import math
import os
import sys

from report import Run, read

SERIES = [  # config, legend text, dash pattern, marker
    ("z3ff", "Z3", "", "circle"),
    ("cvc5ff_gb", "cvc5 gb", "5 3", "square"),
    ("cvc5ff_split", "cvc5 split", "1.5 2.5", "triangle"),
]
X0, X1, Y0, Y1 = 40.0, 278.0, 206.0, 10.0  # plot area in pixels
N_MAX, T_MIN, T_MAX = 110, 0.01, 300.0
COUNT_OFFSET = {"z3ff": (6, 4, "start"), "cvc5ff_gb": (-6, -4, "end"), "cvc5ff_split": (7, 9, "start")}


def px(n):
    return X0 + (X1 - X0) * n / N_MAX


def py(t):
    span = math.log10(T_MAX) - math.log10(T_MIN)
    return Y0 - (Y0 - Y1) * (math.log10(max(t, T_MIN)) - math.log10(T_MIN)) / span


def marker(kind, x, y):
    style = 'fill="#fff" stroke="#111" stroke-width="1.2"'
    if kind == "circle":
        return '<circle cx="%.1f" cy="%.1f" r="3.2" %s/>' % (x, y, style)
    if kind == "square":
        return '<rect x="%.1f" y="%.1f" width="6" height="6" %s/>' % (x - 3, y - 3, style)
    return '<path d="M%.1f %.1f l3.6 6.4 h-7.2z" %s/>' % (x, y - 4, style)


def main():
    res = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results")
    m = Run(read(os.path.join(res, "main", "results.csv")))
    out = ['<svg xmlns="http://www.w3.org/2000/svg" font-family="Helvetica, Arial, sans-serif" width="340" height="236" '
           'viewBox="0 0 340 236" role="img" aria-label="Solve time by configuration">']
    for t in (0.01, 0.1, 1, 10, 100):
        out.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke="#ddd" stroke-width="0.6"/>' % (X0, X1, py(t), py(t)))
        out.append('<text x="36" y="%.1f" text-anchor="end" font-size="8" fill="#333">%g</text>' % (py(t) + 3, t))
    out.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke="#999" stroke-width="0.6" stroke-dasharray="2 2"/>' % (X0, X1, Y1, Y1))
    out.append('<text x="%.1f" y="7" text-anchor="end" font-size="7.5" fill="#333">300 s limit</text>' % X1)
    for n in range(0, N_MAX, 20):
        out.append('<text x="%.1f" y="218" text-anchor="middle" font-size="8" fill="#333">%d</text>' % (px(n), n))
        out.append('<line x1="%.1f" x2="%.1f" y1="206" y2="209" stroke="#111" stroke-width="0.6"/>' % (px(n), px(n)))
    out.append('<path d="M%.1f %.1f V%.1f H%.1f" fill="none" stroke="#111" stroke-width="0.8"/>' % (X0, Y1, Y0, X1))
    out.append('<text x="159" y="232" text-anchor="middle" font-size="8.5">Solved queries (sorted by time)</text>')
    out.append('<text transform="translate(10 108) rotate(-90)" text-anchor="middle" font-size="8.5">Solve time (s, log scale)</text>')
    for i, (cfg, label, dash, kind) in enumerate(SERIES):
        times = sorted(m.time(q, cfg) for q in m.queries if m.solved(q, cfg) and m.meta[q]["free_output"] != "1")
        pts = " ".join("%.1f,%.1f" % (px(k + 1), py(t)) for k, t in enumerate(times))
        dash_attr = ' stroke-dasharray="%s"' % dash if dash else ""
        out.append('<polyline points="%s" fill="none" stroke="#111" stroke-width="1.4" stroke-linejoin="round"%s/>' % (pts, dash_attr))
        x, y = px(len(times)), py(times[-1])
        dx, dy, anchor = COUNT_OFFSET[cfg]
        out.append(marker(kind, x, y))
        out.append('<text x="%.1f" y="%.1f" text-anchor="%s" font-size="8.5" font-weight="700">%d</text>' % (x + dx, y + dy, anchor, len(times)))
        ly = 24 + 12 * i
        out.append('<line x1="48" x2="72" y1="%d" y2="%d" stroke="#111" stroke-width="1.4"%s/>' % (ly, ly, dash_attr))
        out.append(marker(kind, 60, ly))
        out.append('<text x="77" y="%d" font-size="8">%s</text>' % (ly + 3, label))
        sys.stderr.write("%s: %d solved, slowest %.2f s\n" % (label, len(times), times[-1]))
    out.append("</svg>")
    print("".join(out))


if __name__ == "__main__":
    main()
