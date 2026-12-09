# CPU Savior app icon: final (polish of concept rich-1 "Six of Eight")

Craft pass only. Same chip, same 4x2 cores with 6 lit and 2 dark, 8 pins per side, same amber. Everything re-renders from numbers: `python3 build-final.py` (pure Python, writes SVGs next to itself; write failures go to `../logs/polish.log`). PNGs: `sh ../render.sh cpusavior-mac.svg` for the 1024, then `sips -z N N` for the smaller sizes. Pixel probe: `python3 verify-png.py <png> corners | x,y ...`.

## Files
- `cpusavior-mac.svg`: 1024 viewBox, body 824x824 at (100,100), transparent outside the squircle.
- `cpusavior-mac.png` (1024) and `cpusavior-mac-{512,256,128,64,32,16}.png`: RGBA, corners alpha 0.
- `compare.png` (+ `compare.svg`, `_compare/`): concept vs final at 1024, 32, 16.
- `layers/layer-1-field.svg`, `layer-2-chip.svg`, `layer-3-cores.svg`: flat Icon Composer layers.
- `build-final.py`, `verify-png.py`.

## What changed vs the concept, and why (before -> after, 1024 units)
- Body: plain `rx 185` rounded rect -> continuous-corner squircle, radius 185, smoothing 0.6 (Figma-style path). Outside it is transparent.
- Shadow: one `dy14 sigma17 .55` -> two layers: ambient `dy18 sigma22 .42`, contact `dy4 sigma5 .50`.
- Rim light: 3 px white-to-amber -> 2 px white, `.36` at top, `.08` at 40%, `0` at bottom.
- Cores, die window, spreader, pins: back to the concept's geometry (revised after review; an earlier 44-gap version made skinny pills and a mottled amber smear at 16 px). Cores 88.5x131, gap 14, radius 11 -> 12; die window 440x320; spreader 480; pins 34 wide, gap 33.4, outer ends at 182 (margin 82), 8 per side.
- Pin colour (no gloss): metallic `#e9eaef / #a3a4ad / #5d5e66` -> flat light silver `#d6d7dd -> #b0b1b9`. Pin corner radius 6 -> 9.
- Pin-1 marker: 40 px sharp triangle -> 34 px triangle with every corner rounded (r 8).
- Field: bluish `#2e2e33 / #1b1b1e / #0e0e10` -> neutral graphite `#2b2b2b / #1e1e1e / #111111`, midpoint (offset 0.5) = house base `#1e1e1e` (scout 06, Accent/Glow/HouseConfig).
- Baked glow: core glow `sigma 16, .64` -> `sigma 16, .50`; big pool `.07` -> `.05`. Top sheen `.07` (was `.10 x .7`).
- Idle cores: fill `#17171a` -> `#1f1f23` (so 2 dark reads at small sizes), same `#4a3a18` edge; the 4 px bottom hairline removed.
- Core top highlight `.20` -> `.16`.
- Unchanged: lit core gradients (`#ffe9a8->#ffb020`, `#ffd465->#ff9a08`, `#ffbe3d->#e88400`), package `#4c4c54->#1b1b1f`, spreader `#74757d / #404046 / #26262a`, die `#151518->#050506`, amber `#ffb020`.

## Optical centre
Package, spreader, die and pin ring are all centred on (512,512); margins from pin tips to body are 74 on every side. Lit-core centroid is about (472, 482): up-left of centre because 6 of 8 cores are lit; that is the truth of the icon, not a drift.

## 16 px
Reads like the concept's 16 px: a clean solid amber block with a dark corner on the chip, pins merged into a grey fringe. At 32 px the individual lit cores and the two dark cores are visible. The 44-unit gap rule was dropped for this mark (it broke the solid-block read).

## Hand-off to Icon Composer
- Canvas 1024. Do not export the squircle mask or the shadow/rim; the system draws those. Use the three `layers/*.svg`: field (full bleed), chip, lit cores. Glass/specular effects are added in Composer, not baked.
- Group ids in `cpusavior-mac.svg`: `shadow`, `icon-body`, `field`, `glow-pool`, `pins`, `package`, `pin1-marker`, `heat-spreader`, `die`, `cores-idle`, `cores-glow`, `cores-lit`, `top-light`, `rim-light`.
- Set at least one element to white for the Mono appearance (suggest the lit cores). Needs a separate `.icns` for macOS 12 (Sofia).
- Apple's squircle grid (824 body, ~185 radius) is third-party per scout 01, not checked on Apple's page.
