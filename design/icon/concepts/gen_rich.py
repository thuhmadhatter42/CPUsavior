#!/usr/bin/env python3
"""Generates rich-1/2/3.svg ROUND 2 (CPU Savior, Rich Utility Designer). v1 generator kept at v1/gen_rich_v1.py. Run: python3 gen_rich.py"""
import os, math
OUT = os.path.dirname(os.path.abspath(__file__))

AMBER = "#ffb020"

def head(extra_defs=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
<defs>
<filter id="shadow" x="0" y="0" width="1024" height="1024" filterUnits="userSpaceOnUse"><feDropShadow dx="0" dy="14" stdDeviation="17" flood-color="#000" flood-opacity="0.55"/></filter>
<filter id="gS" x="-300" y="-300" width="1700" height="1700" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="7"/></filter>
<filter id="gM" x="-300" y="-300" width="1700" height="1700" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="16"/></filter>
<filter id="gL" x="-300" y="-300" width="1700" height="1700" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="34"/></filter>
<filter id="drop" x="-300" y="-300" width="1700" height="1700" filterUnits="userSpaceOnUse"><feDropShadow dx="0" dy="6" stdDeviation="6" flood-color="#000" flood-opacity="0.55"/></filter>
<clipPath id="body"><rect x="100" y="100" width="824" height="824" rx="185"/></clipPath>
<linearGradient id="edgeG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.34"/><stop offset="0.35" stop-color="#fff" stop-opacity="0.04"/><stop offset="0.85" stop-color="#ffb020" stop-opacity="0.05"/><stop offset="1" stop-color="#ffb020" stop-opacity="0.22"/></linearGradient>
<linearGradient id="sheenG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.10"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<linearGradient id="litG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffd465"/><stop offset="1" stop-color="#ff9a08"/></linearGradient>
<linearGradient id="litHotG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe9a8"/><stop offset="1" stop-color="#ffb020"/></linearGradient>
<linearGradient id="litWarmG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffbe3d"/><stop offset="1" stop-color="#e88400"/></linearGradient>
{extra_defs}
</defs>
'''

def squircle(bg_defs_id):
    return f'''<rect x="100" y="100" width="824" height="824" rx="185" fill="#000" filter="url(#shadow)"/>
<g clip-path="url(#body)">
<rect x="100" y="100" width="824" height="824" fill="url(#{bg_defs_id})"/>
'''

def squircle_close():
    return '''</g>
<g clip-path="url(#body)"><rect x="100" y="100" width="824" height="330" fill="url(#sheenG)" opacity="0.7"/></g>
<rect x="101.5" y="101.5" width="821" height="821" rx="183.5" fill="none" stroke="url(#edgeG)" stroke-width="3"/>
</svg>
'''


PIN_STOPS = '<stop offset="0" stop-color="#e9eaef"/><stop offset="0.5" stop-color="#a3a4ad"/><stop offset="1" stop-color="#5d5e66"/>'

def core_defs():
    return ''

def cores_4x2(wx0, wy0, ww, wh, pad, gap, rx, state):
    cw = (ww - 2*pad - 3*gap) / 4; ch = (wh - 2*pad - gap) / 2
    glows, cells = "", ""
    for r in range(2):
        for c in range(4):
            x = wx0 + pad + c*(cw+gap); y = wy0 + pad + r*(ch+gap)
            st = state[r][c]
            if st == "off":
                cells += f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="{rx}" fill="#17171a" stroke="#4a3a18" stroke-width="3"/>'
                cells += f'<rect x="{x+3:.1f}" y="{y+ch-9:.1f}" width="{cw-6:.1f}" height="4" rx="2" fill="#2a2a30"/>\n'
            else:
                g = {"hot": "litHotG", "lit": "litG", "warm": "litWarmG"}[st]
                glows += f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="{rx}" fill="{AMBER}" opacity="0.8"/>'
                cells += f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="{rx}" fill="url(#{g})"/>'
                cells += f'<rect x="{x+3:.1f}" y="{y+3:.1f}" width="{cw-6:.1f}" height="{ch*0.34:.1f}" rx="{rx-3}" fill="#fff" opacity="0.2"/>\n'
    return glows, cells

# ---------------------------------------------------------------- rich-1
def rich1():
    s = head(f"""
<radialGradient id="bg" cx="50%" cy="38%" r="85%"><stop offset="0" stop-color="#2e2e33"/><stop offset="0.6" stop-color="#1b1b1e"/><stop offset="1" stop-color="#0e0e10"/></radialGradient>
<linearGradient id="pkg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4c4c54"/><stop offset="1" stop-color="#1b1b1f"/></linearGradient>
<linearGradient id="ihs" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#74757d"/><stop offset="0.45" stop-color="#404046"/><stop offset="1" stop-color="#26262a"/></linearGradient>
<linearGradient id="pinH" x1="0" y1="0" x2="0" y2="1">{PIN_STOPS}</linearGradient>
<linearGradient id="pinV" x1="0" y1="0" x2="1" y2="0">{PIN_STOPS}</linearGradient>
<radialGradient id="dieBg" cx="50%" cy="40%" r="80%"><stop offset="0" stop-color="#151518"/><stop offset="1" stop-color="#050506"/></radialGradient>
""")
    s += squircle("bg")
    s += '<ellipse cx="512" cy="530" rx="360" ry="320" fill="#ffb020" opacity="0.07" filter="url(#gL)"/>\n'
    pk0, pk1 = 222, 802
    n = 8; margin = 54; pitch = ((pk1-pk0) - 2*margin) / (n-1)
    pw, pl = 34, 62
    s += '<g filter="url(#drop)">\n'
    for i in range(n):
        c = pk0 + margin + i*pitch
        s += f'<rect x="{c-pw/2:.1f}" y="{pk0-pl+22}" width="{pw}" height="{pl}" rx="6" fill="url(#pinV)"/>\n'
        s += f'<rect x="{c-pw/2:.1f}" y="{pk1-22}" width="{pw}" height="{pl}" rx="6" fill="url(#pinV)"/>\n'
        s += f'<rect x="{pk0-pl+22}" y="{c-pw/2:.1f}" width="{pl}" height="{pw}" rx="6" fill="url(#pinH)"/>\n'
        s += f'<rect x="{pk1-22}" y="{c-pw/2:.1f}" width="{pl}" height="{pw}" rx="6" fill="url(#pinH)"/>\n'
    s += '</g>\n'
    s += f'<rect x="{pk0}" y="{pk0}" width="{pk1-pk0}" height="{pk1-pk0}" rx="46" fill="url(#pkg)" filter="url(#drop)"/>\n'
    s += f'<rect x="{pk0+1.5}" y="{pk0+1.5}" width="{pk1-pk0-3}" height="{pk1-pk0-3}" rx="44.5" fill="none" stroke="#fff" stroke-opacity="0.24" stroke-width="3"/>\n'
    s += f'<path d="M{pk0+26},{pk0+26} l40,0 l-40,40 z" fill="{AMBER}"/>\n'
    h0, h1 = 272, 752
    s += f'<rect x="{h0}" y="{h0}" width="{h1-h0}" height="{h1-h0}" rx="30" fill="url(#ihs)"/>\n'
    s += f'<rect x="{h0+1.5}" y="{h0+1.5}" width="{h1-h0-3}" height="{h1-h0-3}" rx="28.5" fill="none" stroke="#fff" stroke-opacity="0.38" stroke-width="3"/>\n'
    s += f'<rect x="{h0}" y="{h0}" width="{h1-h0}" height="{h1-h0}" rx="30" fill="none" stroke="#000" stroke-opacity="0.5" stroke-width="2" transform="translate(0 2)"/>\n'
    # die window, large
    wx0, wy0, ww, wh = 292, 352, 440, 320
    s += f'<rect x="{wx0-6}" y="{wy0-6}" width="{ww+12}" height="{wh+12}" rx="24" fill="#000" opacity="0.55"/>\n'
    s += f'<rect x="{wx0}" y="{wy0}" width="{ww}" height="{wh}" rx="18" fill="url(#dieBg)"/>\n'
    s += f'<rect x="{wx0}" y="{wy0+wh-1}" width="{ww}" height="2" rx="1" fill="#fff" opacity="0.16"/>\n'
    state = [["hot", "lit", "hot", "warm"], ["lit", "warm", "off", "off"]]
    glows, cells = cores_4x2(wx0, wy0, ww, wh, 22, 14, 11, state)
    s += f'<g filter="url(#gM)" opacity="0.8">{glows}</g>\n' + cells
    s += '</g>\n'.replace('</g>\n', '')  # no wrapper group
    s += squircle_close()
    return s

# ---------------------------------------------------------------- rich-2 (isometric chip, raised cores)
K = 0.866
CY = 540
SC = 1.3
def P(x, y, z):
    return (512 + (x - y) * K * SC, CY + (x + y) * 0.5 * SC - z * SC)

def poly(pts, fill, stroke=None, sw=1.5, extra=""):
    d = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
    st = f' stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"' if stroke else ""
    return f'<polygon points="{d}" fill="{fill}"{st} {extra}/>\n'

def box(x0, y0, x1, y1, z0, z1, top, left, right, stroke=None, sw=1.5):
    out = ""
    out += poly([P(x1, y0, z1), P(x1, y1, z1), P(x1, y1, z0), P(x1, y0, z0)], right, stroke, sw)
    out += poly([P(x0, y1, z1), P(x1, y1, z1), P(x1, y1, z0), P(x0, y1, z0)], left, stroke, sw)
    out += poly([P(x0, y0, z1), P(x1, y0, z1), P(x1, y1, z1), P(x0, y1, z1)], top, stroke, sw)
    return out

def rich2():
    s = head(f"""
<radialGradient id="bg" cx="50%" cy="38%" r="85%"><stop offset="0" stop-color="#2c2c31"/><stop offset="0.6" stop-color="#1a1a1d"/><stop offset="1" stop-color="#0d0d0f"/></radialGradient>
<linearGradient id="pkgTop" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5a5a62"/><stop offset="1" stop-color="#2e2e33"/></linearGradient>
<linearGradient id="ihsTop" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#9a9ba4"/><stop offset="0.5" stop-color="#55555c"/><stop offset="1" stop-color="#37373c"/></linearGradient>
<linearGradient id="pinTop" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f1f2f6"/><stop offset="1" stop-color="#b0b1ba"/></linearGradient>
""")
    s += squircle("bg")
    s += '<ellipse cx="512" cy="570" rx="380" ry="300" fill="#ffb020" opacity="0.07" filter="url(#gL)"/>\n'
    H = 140; PL = 44; T = 50      # package half, pin length, slab thickness
    sh = [P(-H-PL, -H-PL, 0), P(H+PL, -H-PL, 0), P(H+PL, H+PL, 0), P(-H-PL, H+PL, 0)]
    s += poly([(a, b + 26) for a, b in sh], "#000", extra='opacity="0.6" filter="url(#gM)"')
    pw = 17; n = 8; pitch = (2*H - 60) / (n - 1)
    cs = [-H + 30 + i*pitch for i in range(n)]
    pz0, pz1 = 14, 28
    pin = ("url(#pinTop)", "#8d8e97", "#5f6068")
    # back pins (extend toward -x and -y), behind slab
    for c in cs:
        s += box(-H-PL, c-pw/2, -H+6, c+pw/2, pz0, pz1, *pin)
        s += box(c-pw/2, -H-PL, c+pw/2, -H+6, pz0, pz1, *pin)
    # slab
    s += box(-H, -H, H, H, 0, T, "url(#pkgTop)", "#232327", "#151518")
    # front pins
    for c in cs:
        s += box(H-6, c-pw/2, H+PL, c+pw/2, pz0, pz1, *pin)
        s += box(c-pw/2, H-6, c+pw/2, H+PL, pz0, pz1, *pin)
    # spreader
    S = 112
    s += box(-S, -S, S, S, T, T+8, "url(#ihsTop)", "#43434a", "#2a2a2e")
    z0 = T + 8
    # pin-1 dot
    a, b = P(-S+16, S-16, z0 + 0.4)
    s += f'<ellipse cx="{a:.1f}" cy="{b:.1f}" rx="11" ry="6.4" fill="{AMBER}"/>\n'
    # die window
    cw, ch, g = 38, 50, 8
    ww = 4*cw + 3*g; wh = 2*ch + g
    pad = 10
    wx0, wy0 = -ww/2, -wh/2
    s += poly([P(wx0-pad, wy0-pad, z0), P(wx0+ww+pad, wy0-pad, z0), P(wx0+ww+pad, wy0+wh+pad, z0), P(wx0-pad, wy0+wh+pad, z0)], "#060607")
    state = [["hot", "lit", "hot", "warm"], ["lit", "warm", "off", "off"]]
    glows = ""; cores = ""
    for r in range(2):
        for c in range(4):
            x0 = wx0 + c*(cw+g); y0 = wy0 + r*(ch+g)
            st = state[r][c]
            if st == "off":
                cores += box(x0, y0, x0+cw, y0+ch, z0, z0+3, "#222226", "#131315", "#0d0d0f")
            else:
                top = {"hot": "#ffe08a", "lit": "#ffc440", "warm": "#ffae1a"}[st]
                glows += poly([P(x0, y0, z0+18), P(x0+cw, y0, z0+18), P(x0+cw, y0+ch, z0+18), P(x0, y0+ch, z0+18)], AMBER, extra='opacity="0.95"')
                cores += box(x0, y0, x0+cw, y0+ch, z0, z0+17, top, "#d98400", "#a66200")
    s += f'<g filter="url(#gM)" opacity="0.9">{glows}</g>\n' + cores
    s += squircle_close()
    return s

# ---------------------------------------------------------------- rich-3 (three lanes into the chip)
def rich3():
    s = head(f"""
<radialGradient id="bg" cx="50%" cy="45%" r="80%"><stop offset="0" stop-color="#252529"/><stop offset="0.65" stop-color="#161619"/><stop offset="1" stop-color="#0b0b0d"/></radialGradient>
<linearGradient id="pkg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4c4c54"/><stop offset="1" stop-color="#1b1b1f"/></linearGradient>
<linearGradient id="ihs" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#74757d"/><stop offset="0.45" stop-color="#404046"/><stop offset="1" stop-color="#26262a"/></linearGradient>
<linearGradient id="pinH" x1="0" y1="0" x2="0" y2="1">{PIN_STOPS}</linearGradient>
<linearGradient id="pinV" x1="0" y1="0" x2="1" y2="0">{PIN_STOPS}</linearGradient>
<radialGradient id="dieBg" cx="50%" cy="40%" r="80%"><stop offset="0" stop-color="#151518"/><stop offset="1" stop-color="#050506"/></radialGradient>
<linearGradient id="dotHot" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe9a8"/><stop offset="1" stop-color="#ffb020"/></linearGradient>
<linearGradient id="dotMid" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffc440"/><stop offset="1" stop-color="#e88400"/></linearGradient>
<linearGradient id="dotLow" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9a6a1a"/><stop offset="1" stop-color="#6b4710"/></linearGradient>
""")
    s += squircle("bg")
    s += '<g transform="translate(26 0)">\n'
    s += '<ellipse cx="560" cy="530" rx="330" ry="300" fill="#ffb020" opacity="0.06" filter="url(#gL)"/>\n'
    # chip on the right: pins top, bottom, right; left is the open gate
    pk0, pk1 = 372, 792
    py0, py1 = 302, 722
    n = 6; margin = 50; pitch = ((pk1-pk0) - 2*margin) / (n-1)
    pw, pl = 32, 58
    s += '<g filter="url(#drop)">\n'
    for i in range(n):
        c = pk0 + margin + i*pitch
        s += f'<rect x="{c-pw/2:.1f}" y="{py0-pl+22}" width="{pw}" height="{pl}" rx="6" fill="url(#pinV)"/>\n'
        s += f'<rect x="{c-pw/2:.1f}" y="{py1-22}" width="{pw}" height="{pl}" rx="6" fill="url(#pinV)"/>\n'
        cy = py0 + margin + i*pitch
        s += f'<rect x="{pk1-22}" y="{cy-pw/2:.1f}" width="{pl}" height="{pw}" rx="6" fill="url(#pinH)"/>\n'
    s += '</g>\n'
    # lanes (3), drawn under the chip
    ys = [(402, 372), (512, 512), (622, 652)]   # (pad y, start y)
    def lane(pad_y, sy):
        dy = abs(pad_y - sy)
        return f"M150,{sy} H178 L{178+dy},{pad_y} H{pk0}"
    for pad_y, sy in ys:
        d = lane(pad_y, sy)
        s += f'<path d="{d}" fill="none" stroke="{AMBER}" stroke-opacity="0.30" stroke-width="26" stroke-linecap="round" stroke-linejoin="round" filter="url(#gS)"/>'
        s += f'<path d="{d}" fill="none" stroke="#000" stroke-opacity="0.5" stroke-width="18" stroke-linecap="round" stroke-linejoin="round" transform="translate(0 3)"/>'
        s += f'<path d="{d}" fill="none" stroke="#6b4a10" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>'
        s += f'<path d="{d}" fill="none" stroke="{AMBER}" stroke-opacity="0.6" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" transform="translate(0 -1.5)"/>'
    s += "\n"
    # package + spreader + window
    s += f'<rect x="{pk0}" y="{py0}" width="{pk1-pk0}" height="{py1-py0}" rx="42" fill="url(#pkg)" filter="url(#drop)"/>\n'
    s += f'<rect x="{pk0+1.5}" y="{py0+1.5}" width="{pk1-pk0-3}" height="{py1-py0-3}" rx="40.5" fill="none" stroke="#fff" stroke-opacity="0.24" stroke-width="3"/>\n'
    s += f'<path d="M{pk0+13},{py0+13} l28,0 l-28,28 z" fill="{AMBER}"/>\n'
    h0, h1 = pk0+30, pk1-30
    hy0, hy1 = py0+30, py1-30
    s += f'<rect x="{h0}" y="{hy0}" width="{h1-h0}" height="{hy1-hy0}" rx="26" fill="url(#ihs)"/>\n'
    s += f'<rect x="{h0+1.5}" y="{hy0+1.5}" width="{h1-h0-3}" height="{hy1-hy0-3}" rx="24.5" fill="none" stroke="#fff" stroke-opacity="0.36" stroke-width="3"/>\n'
    wx0, wy0, ww, wh = h0+30, hy0+30, (h1-h0)-60, (hy1-hy0)-60
    s += f'<rect x="{wx0-6}" y="{wy0-6}" width="{ww+12}" height="{wh+12}" rx="22" fill="#000" opacity="0.55"/>\n'
    s += f'<rect x="{wx0}" y="{wy0}" width="{ww}" height="{wh}" rx="16" fill="url(#dieBg)"/>\n'
    # cores 2 cols x 4 rows
    pad, gap = 18, 12
    cw = (ww - 2*pad - gap) / 2; ch = (wh - 2*pad - 3*gap) / 4
    state = [["hot", "lit"], ["lit", "hot"], ["warm", "lit"], ["off", "off"]]
    # 6 lit + 2 dark: make rows 0-2 lit, last row dark
    glows = ""; cells = ""
    for r in range(4):
        for c in range(2):
            x = wx0 + pad + c*(cw+gap); y = wy0 + pad + r*(ch+gap)
            st = state[r][c]
            if st == "off":
                cells += f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="10" fill="#17171a" stroke="#4a3a18" stroke-width="3"/>'
            else:
                gname = {"hot": "litHotG", "lit": "litG", "warm": "litWarmG"}[st]
                glows += f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="10" fill="{AMBER}" opacity="0.8"/>'
                cells += f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="10" fill="url(#{gname})"/>'
                cells += f'<rect x="{x+3:.1f}" y="{y+3:.1f}" width="{cw-6:.1f}" height="{ch*0.34:.1f}" rx="7" fill="#fff" opacity="0.2"/>'
    s += f'<g filter="url(#gM)" opacity="0.75">{glows}</g>\n' + cells + "\n"
    # entry pads at left edge of package
    for pad_y, _ in ys:
        s += f'<rect x="{pk0-26}" y="{pad_y-24}" width="40" height="48" rx="9" fill="url(#dotHot)"/>'
    s += "\n"
    # queued jobs: big matte discs. front at gate (middle lane), then staggered back
    jobs = [(2, 322, "dotHot", True), (1, 262, "dotMid", False), (0, 238, "dotLow", False)]
    # lane index: 0=top(402),1=mid(512),2=bottom(622); order: mid lane front, top lane second, bottom lane third
    jobs = [(1, 318, "dotHot", True), (0, 262, "dotMid", False), (2, 262, "dotLow", False)]
    glow = ""
    for (ln, x, g, hot) in jobs:
        y = ys[ln][0]
        if hot:
            glow += f'<circle cx="{x}" cy="{y}" r="46" fill="{AMBER}" opacity="0.8"/>'
    s += f'<g filter="url(#gM)">{glow}</g>\n'
    for (ln, x, g, hot) in jobs:
        y = ys[ln][0]
        ring = "#b36200" if g != "dotLow" else "#3a2808"
        s += f'<circle cx="{x}" cy="{y+4}" r="37" fill="#000" opacity="0.5"/><circle cx="{x}" cy="{y}" r="36" fill="url(#{g})" stroke="{ring}" stroke-width="5"/>'
    s += "\n"
    s += '</g>\n'
    s += squircle_close()
    return s

for name, fn in (("rich-1", rich1), ("rich-2", rich2), ("rich-3", rich3)):
    with open(os.path.join(OUT, name + ".svg"), "w") as f:
        f.write(fn())
    print("wrote", name)
