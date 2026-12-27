"""Build a portable SVG from synthetic benchmark rows only."""

from pathlib import Path

from summarize import perf, rows


def make():
    ds = rows("perf")
    if not ds:
        return
    bands = sorted(set(x["k"] for x in ds))
    values = [(k, perf([x for x in ds if x["k"] == k])) for k in bands]
    ymax = max(
        r[key + "_ttft_ms"] / 1000 for k, r in values for key in ["top", "inline"]
    )
    step = next(
        v
        for v in [
            0.5,
            1,
            2,
            3,
            4,
            5,
            8,
            10,
            12,
            15,
            20,
            25,
            30,
            40,
            50,
            75,
            100,
            150,
            200,
        ]
        if v * 5 >= ymax
    )
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="920" height="520" viewBox="0 0 920 520" role="img" aria-labelledby="title desc"><title id="title">Qwen4 time to first token by prompt length</title><desc id="desc">Median paired follow-up TTFT on the same server. See by-length.csv for underlying data.</desc><rect width="920" height="520" fill="#fcfcfa"/>'
    ]

    def text(x, y, s, size=14, col="#41506a", anchor="start", weight=400):
        parts.append(
            f'<text x="{x}" y="{y}" font-family="Arial, sans-serif" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{col}">{s}</text>'
        )

    def line(x1, y1, x2, y2, c="#dbe2e7", w=1):
        parts.append(
            f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{c}" stroke-width="{w}" fill="none"/>'
        )

    text(36, 42, "Time to first token after loading tools", 25, "#162841", weight=700)
    text(
        36,
        70,
        f"Apple M6   /   Qwen4-35B-A3B   /   {len(ds)} synthetic pairs   /   median seconds",
        15,
    )
    def x(k):
        return {64:285,96:685}[k]
    def y(value):
        return 403-254*value/(5*step)
    for i in range(6):
        h=y(step*i)
        line(92,h,875,h)
        text(76,h+5,f'{i*step:g}s',13,anchor='end')
    for k,r in values:
        text(x(k),431,f'{k}K tokens',16,anchor='middle',weight=700)
        text(x(k),452,'n='+str(r['n'])+' pairs',13,anchor='middle')
    for j,(key,name,col) in enumerate([('top','Top-level tools','#ab4828'),('inline','Inline tools','#087472')]):
        line(39+202*j,99,65+202*j,99,col,4)
        text(72+202*j,104,name,15,col,weight=600)
        for k,r in values:
            secs=r[key+'_ttft_ms']/1000
            xx=x(k)+(j-.5)*130
            yy=y(secs)
            parts.append(f'<rect x="{xx-53}" y="{yy}" width="106" height="{403-yy}" rx="3" fill="{col}"/>')
            text(xx,yy-9,f'{secs:.2f}s',16,col,'middle',700)
    text(36,493,'First prompt length   ·   1K = 1,024 tokens   ·   1, 5 or 20 new tools   ·   one output token',14)
    parts.append('</svg>')
    Path('latency.svg').write_text('\n'.join(parts))
if __name__=='__main__':
    make()
