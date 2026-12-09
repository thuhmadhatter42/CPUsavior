#!/usr/bin/env python3
"""CPU Savior icon, final polish of concept rich-1 ("Six of Eight").
Pure Python, no deps. Run: python3 build-final.py
Writes next to itself: cpusavior-mac.svg, layers/*.svg.
Every write is wrapped: failures are appended to ../logs/polish.log and the script exits non-zero.
All geometry comes from the numbers in the CONFIG block."""
import os, sys, math, time

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "..", "logs", "polish.log")

# ---------------------------------------------------------------- CONFIG
C = 512                      # canvas centre (1024 viewBox)
BODY = (100, 100, 824)       # macOS body x, y, size
BODY_R, SMOOTH = 185, 0.6    # corner radius, continuous-corner smoothing
AMBER = "#ffb020"
BASE = "#1e1e1e"             # house base colour (Accent/Glow/HouseConfig, scout 06)
FIELD = ("#2b2b2b", BASE, "#111111")   # neutral graphite, midpoint = house base
# chip
PKG = 580                    # package square
IHS = 480                    # heat spreader square
PKG_R, IHS_R = 46, 30
# pins: 8 per side, concept geometry (34 wide, gap 33.4)
PIN_N, PIN_W, PIN_GAP = 8, 34, 33.43
PIN_OUT = 182                # outer end (margin to body = 82 on all four sides)
PIN_LEN = 62                 # runs under the package
PIN_R = 9
# die + cores (4x2, 6 lit)
DIE_W, DIE_H, DIE_PAD, DIE_R = 440, 320, 22, 18   # concept die window
CORE_GAP, CORE_R = 14, 12     # concept chunky cores 88.5 x 131
LIT = [(0,0,"hot"),(1,0,"mid"),(2,0,"hot"),(3,0,"warm"),(0,1,"mid"),(1,1,"warm")]
IDLE = [(2,1),(3,1)]
GLOW_SIGMA, GLOW_OP = 16, 0.5    # baked core glow (concept: sigma 16, 0.64)
POOL_OP = 0.05                   # big amber pool (concept 0.07)

def f(v): return ("%.2f" % v).rstrip("0").rstrip(".")

def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a") as fh:
            fh.write("%s %s\n" % (time.strftime("%H:%M"), msg))
    except Exception:
        sys.stderr.write("cannot write log: %s\n" % msg)

# ---------------------------------------------------------------- squircle (Figma-style corner smoothing)
def squircle(x, y, s, r, sm):
    p = (1 + sm) * r
    p = min(p, s / 2)
    sm = min(sm, p / r - 1) if p < (1 + sm) * r else sm
    arc_deg = 90 * (1 - sm)
    arc_len = math.sin(math.radians(arc_deg / 2)) * r * math.sqrt(2)
    alpha = (90 - arc_deg) / 2
    p3p4 = r * math.tan(math.radians(alpha / 2))
    beta = 45 * sm
    c = p3p4 * math.cos(math.radians(beta))
    d = c * math.tan(math.radians(beta))
    b = (p - arc_len - c - d) / 3
    a = 2 * b
    # top-right corner as relative vectors, then rotate 90 deg clockwise for each next corner
    segs = [("c", [(a, 0), (a + b, 0), (a + b + c, d)]),
            ("a", (arc_len, arc_len)),
            ("c", [(d, c), (d, b + c), (d, a + b + c)])]
    def rot(v, k):
        px, py = v
        for _ in range(k):
            px, py = -py, px
        return (px, py)
    out = ["M %s %s" % (f(x + s - p), f(y))]
    for k in range(4):
        for kind, data in segs:
            if kind == "c":
                out.append("c " + " ".join("%s %s" % (f(rot(v, k)[0]), f(rot(v, k)[1])) for v in data))
            else:
                rx, ry = rot(data, k)
                out.append("a %s %s 0 0 1 %s %s" % (f(r), f(r), f(rx), f(ry)))
        # straight edge to the next corner start
        if k == 0: out.append("L %s %s" % (f(x + s), f(y + s - p)))
        if k == 1: out.append("L %s %s" % (f(x + p), f(y + s)))
        if k == 2: out.append("L %s %s" % (f(x), f(y + p)))
    out.append("Z")
    return " ".join(out)

def rounded_tri(pts, r):
    """polygon with every corner rounded by quadratic fillets of length r"""
    n = len(pts); d = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        def toward(a, b, t):
            L = math.hypot(b[0] - a[0], b[1] - a[1]); return (a[0] + (b[0] - a[0]) * t / L, a[1] + (b[1] - a[1]) * t / L)
        s = toward(p1, p0, r); e = toward(p1, p2, r)
        d.append(("M" if i == 0 else "L") + " %s %s" % (f(s[0]), f(s[1])))
        d.append("Q %s %s %s %s" % (f(p1[0]), f(p1[1]), f(e[0]), f(e[1])))
    return " ".join(d) + " Z"

def rect(x, y, w, h, r, extra=""):
    return '<rect x="%s" y="%s" width="%s" height="%s" rx="%s" %s/>' % (f(x), f(y), f(w), f(h), f(r), extra)

# ---------------------------------------------------------------- geometry
bx, by, bs = BODY
BODY_PATH = squircle(bx, by, bs, BODY_R, SMOOTH)
RIM_PATH = squircle(bx + 1, by + 1, bs - 2, BODY_R - 1, SMOOTH)

pin_run = PIN_N * PIN_W + (PIN_N - 1) * PIN_GAP
pin0 = C - pin_run / 2.0
pins = []
for i in range(PIN_N):
    t = pin0 + i * (PIN_W + PIN_GAP)
    far = 1024 - PIN_OUT - PIN_LEN
    pins.append(rect(t, PIN_OUT, PIN_W, PIN_LEN, PIN_R, 'fill="url(#pinTop)"'))      # top
    pins.append(rect(t, far, PIN_W, PIN_LEN, PIN_R, 'fill="url(#pinBot)"'))          # bottom
    pins.append(rect(PIN_OUT, t, PIN_LEN, PIN_W, PIN_R, 'fill="url(#pinLeft)"'))     # left
    pins.append(rect(far, t, PIN_LEN, PIN_W, PIN_R, 'fill="url(#pinRight)"'))        # right

pk = C - PKG / 2.0
ih = C - IHS / 2.0
die_x, die_y = C - DIE_W / 2.0, C - DIE_H / 2.0
cw = (DIE_W - 2 * DIE_PAD - 3 * CORE_GAP) / 4.0
ch = (DIE_H - 2 * DIE_PAD - CORE_GAP) / 2.0
def core_xy(col, row):
    return (die_x + DIE_PAD + col * (cw + CORE_GAP), die_y + DIE_PAD + row * (ch + CORE_GAP))

glow, lit, idle = [], [], []
grad = {"hot": "litHotG", "mid": "litG", "warm": "litWarmG"}
for col, row, kind in LIT:
    x, y = core_xy(col, row)
    glow.append(rect(x, y, cw, ch, CORE_R, 'fill="%s"' % AMBER))
    lit.append(rect(x, y, cw, ch, CORE_R, 'fill="url(#%s)"' % grad[kind]) +
               rect(x + 3, y + 3, cw - 6, ch * 0.34, CORE_R - 3, 'fill="#fff" opacity="0.16"'))
for col, row in IDLE:
    x, y = core_xy(col, row)
    idle.append(rect(x + 1.5, y + 1.5, cw - 3, ch - 3, CORE_R - 1.5, 'fill="#1f1f23" stroke="#4a3a18" stroke-width="3"'))

m = pk + 22   # pin-1 marker, inside the package corner
MARK = rounded_tri([(m, m), (m + 34, m), (m, m + 34)], 8)

# ---------------------------------------------------------------- shared defs
DEFS = f'''<defs>
<clipPath id="squircle-clip"><path d="{BODY_PATH}"/></clipPath>
<filter id="shadowAmbient" x="0" y="0" width="1024" height="1024" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="22"/></filter>
<filter id="shadowContact" x="0" y="0" width="1024" height="1024" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="5"/></filter>
<filter id="coreBlur" x="-300" y="-300" width="1700" height="1700" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="{GLOW_SIGMA}"/></filter>
<filter id="poolBlur" x="-300" y="-300" width="1700" height="1700" filterUnits="userSpaceOnUse"><feGaussianBlur stdDeviation="34"/></filter>
<filter id="chipDrop" x="-300" y="-300" width="1700" height="1700" filterUnits="userSpaceOnUse"><feDropShadow dx="0" dy="6" stdDeviation="6" flood-color="#000" flood-opacity="0.5"/></filter>
<radialGradient id="fieldG" cx="50%" cy="38%" r="85%"><stop offset="0" stop-color="{FIELD[0]}"/><stop offset="0.5" stop-color="{FIELD[1]}"/><stop offset="1" stop-color="{FIELD[2]}"/></radialGradient>
<linearGradient id="rimG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.36"/><stop offset="0.4" stop-color="#fff" stop-opacity="0.08"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<linearGradient id="topLightG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.07"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<linearGradient id="litG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffd465"/><stop offset="1" stop-color="#ff9a08"/></linearGradient>
<linearGradient id="litHotG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe9a8"/><stop offset="1" stop-color="#ffb020"/></linearGradient>
<linearGradient id="litWarmG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffbe3d"/><stop offset="1" stop-color="#e88400"/></linearGradient>
<linearGradient id="pkgG" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4c4c54"/><stop offset="1" stop-color="#1b1b1f"/></linearGradient>
<linearGradient id="ihsG" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#74757d"/><stop offset="0.45" stop-color="#404046"/><stop offset="1" stop-color="#26262a"/></linearGradient>
<linearGradient id="pinTop" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d6d7dd"/><stop offset="1" stop-color="#b0b1b9"/></linearGradient>
<linearGradient id="pinBot" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#d6d7dd"/><stop offset="1" stop-color="#b0b1b9"/></linearGradient>
<linearGradient id="pinLeft" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#d6d7dd"/><stop offset="1" stop-color="#b0b1b9"/></linearGradient>
<linearGradient id="pinRight" x1="1" y1="0" x2="0" y2="0"><stop offset="0" stop-color="#d6d7dd"/><stop offset="1" stop-color="#b0b1b9"/></linearGradient>
<radialGradient id="dieG" cx="50%" cy="40%" r="80%"><stop offset="0" stop-color="#151518"/><stop offset="1" stop-color="#050506"/></radialGradient>
</defs>'''

G_FIELD = '<g id="field"><rect x="0" y="0" width="1024" height="1024" fill="url(#fieldG)"/></g>'
G_POOL = ('<g id="glow-pool"><ellipse cx="512" cy="520" rx="340" ry="300" fill="%s" opacity="%s" filter="url(#poolBlur)"/></g>' % (AMBER, POOL_OP))
G_PINS = '<g id="pins" filter="url(#chipDrop)">' + "".join(pins) + '</g>'
G_PKG = ('<g id="package">' + rect(pk, pk, PKG, PKG, PKG_R, 'fill="url(#pkgG)" filter="url(#chipDrop)"') +
         rect(pk + 1, pk + 1, PKG - 2, PKG - 2, PKG_R - 1, 'fill="none" stroke="#fff" stroke-opacity="0.22" stroke-width="2"') + '</g>')
G_MARK = '<g id="pin1-marker"><path d="%s" fill="%s"/></g>' % (MARK, AMBER)
G_IHS = ('<g id="heat-spreader">' + rect(ih, ih, IHS, IHS, IHS_R, 'fill="url(#ihsG)"') +
         rect(ih + 1, ih + 1, IHS - 2, IHS - 2, IHS_R - 1, 'fill="none" stroke="#fff" stroke-opacity="0.34" stroke-width="2"') +
         rect(ih, ih + 2, IHS, IHS, IHS_R, 'fill="none" stroke="#000" stroke-opacity="0.45" stroke-width="2"') + '</g>')
G_DIE = ('<g id="die">' + rect(die_x - 6, die_y - 6, DIE_W + 12, DIE_H + 12, DIE_R + 6, 'fill="#000" opacity="0.55"') +
         rect(die_x, die_y, DIE_W, DIE_H, DIE_R, 'fill="url(#dieG)"') +
         rect(die_x + 8, die_y + DIE_H - 1, DIE_W - 16, 2, 1, 'fill="#fff" opacity="0.14"') + '</g>')
G_IDLE = '<g id="cores-idle">' + "".join(idle) + '</g>'
G_GLOW = '<g id="cores-glow" filter="url(#coreBlur)" opacity="%s">' % GLOW_OP + "".join(glow) + '</g>'
G_LIT = '<g id="cores-lit">' + "".join(lit) + '</g>'
G_LIGHT = '<g id="top-light"><rect x="100" y="100" width="824" height="330" fill="url(#topLightG)"/></g>'

def svg(inner, title):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">\n'
            '<title>%s</title>\n%s\n%s\n</svg>\n' % (title, DEFS, inner))

MAIN = (
    '<g id="shadow">'
    '<path id="shadow-ambient" d="%s" fill="#000" opacity="0.42" transform="translate(0 18)" filter="url(#shadowAmbient)"/>'
    '<path id="shadow-contact" d="%s" fill="#000" opacity="0.5" transform="translate(0 4)" filter="url(#shadowContact)"/>'
    '</g>\n' % (BODY_PATH, BODY_PATH) +
    '<g id="icon-body" clip-path="url(#squircle-clip)">\n' +
    "\n".join([G_FIELD, G_POOL, G_PINS, G_PKG, G_MARK, G_IHS, G_DIE, G_IDLE, G_GLOW, G_LIT, G_LIGHT]) +
    '\n</g>\n'
    '<path id="rim-light" d="%s" fill="none" stroke="url(#rimG)" stroke-width="2"/>' % RIM_PATH)

OUTPUTS = {
    "cpusavior-mac.svg": svg(MAIN, "CPU Savior app icon (macOS, 1024)"),
    # Icon Composer hand-off: flat layers, no enclosure mask, no baked shadow or rim
    "layers/layer-1-field.svg": svg(G_FIELD, "CPU Savior layer 1: field"),
    "layers/layer-2-chip.svg": svg("\n".join([G_PINS, G_PKG, G_MARK, G_IHS, G_DIE, G_IDLE]), "CPU Savior layer 2: chip"),
    "layers/layer-3-cores.svg": svg(G_GLOW + "\n" + G_LIT, "CPU Savior layer 3: lit cores"),
}

if __name__ == "__main__":
    bad = 0
    for name, text in OUTPUTS.items():
        try:
            path = os.path.join(HERE, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(text)
            print("wrote", path)
        except Exception as e:
            bad += 1
            log("build-final.py write %s failed: %r" % (name, e))
    print("core %.1f x %.1f px, gap %d, pin %d gap %d" % (cw, ch, CORE_GAP, PIN_W, PIN_GAP))
    sys.exit(1 if bad else 0)
