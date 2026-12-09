# Plain-Spoken Utility Designer on the Rich Utility Designer (rich-1, rich-2, rich-3)

Looked at: rich-1/2/3 at 1024 and 32 px, plus my own 16 px downsamples (sips, 16 px enlarged to 128 for viewing), rich-notes.md, and the anti-inspiration card (10). Judged against J's ruling: obvious what it is, not abstract, a utility. Honest scoring: I also mark where my own plain set is weaker.

## rich-1 Six of Eight: 7.5 / 10

Works
- Says "CPU" in under a second. Pins on four sides, pin-1 corner marker, heat spreader, die window. Nothing to decode, which is exactly the Activity Monitor / System Information standard J asked for.
- The 6-lit / 2-dark core grid is the app's own "6/8" readout drawn as the chip. It is the one idea in either set that is literally true to the product, not a metaphor.
- Amber is the only warm light on graphite, so the house look (dark, amber, glow only on what is active) holds. Calm, no red, no alarm.
- At 16 px it collapses to a dark squircle with an amber L-shaped block. Readable as "something lit on a chip", on par with my plain-1.

Fails
- Pins are brass/gold (#f1d58e / #c49d4c). They are the second warm colour on the icon and compete with the amber cores, so the "only lit things are amber" rule is diluted and the Dock icon looks a little beige. At 32 px the pins are sub-pixel ticks and vanish, so the thing that says "chip" is the first to go.
- The chip sits small in the squircle (about 60 percent of the width), and the die window is smaller still. The cores are small cells with engraved line detail; at 32 px the 6-versus-2 distinction is gone and it reads as one amber block. The reward the thumb wants (count the lit cores) only exists at 128 px and up.
- The etched shield-check is about 40 px of the 1024 canvas. It disappears below Dock size, so it adds a cliche (generic shield-check, same as every antivirus) while contributing nothing at the sizes people actually see. It is also the only part that says "guard", and it is the weakest part.
- Dock among other icons: dark graphite on dark graphite with a gold fringe looks like many "hardware" icons (Chip utilities, Intel-era CPU apps). Distinct enough from Activity Monitor, not distinct enough from a stock CPU icon.

Single change that makes it stronger
- Make the die window and cores fill most of the chip (cores about twice as big, line etching removed), recolour the pins to cool silver or graphite, and delete the shield. Then 6-versus-2 survives 32 px and amber is the only warm colour.

## rich-2 The Clamp: 5 / 10

Works
- The best-looking object of the six. Real depth, believable light, and raised lit cores against flat dark ones give the on/off state as shape, not only as a glow. Tactile, you want to touch the lever.
- Clamp as guardian ("holds, does not stop") is a thoughtful reading of J's "not a bouncer".

Fails
- It does not say "CPU" to most people. An LGA socket with a load plate is expert hardware knowledge; a normal Mac user will read a picture frame, a tray, a SIM tray or a tile puzzle. The six amber blocks in a staggered grid read as Tetris pieces. That is the opposite of J's "obvious what it is".
- The chip itself is hidden under the steel frame, so the one object that says CPU is not visible.
- Worst small read of the set. At 32 px it is a dark slab with a thin amber smudge; at 16 px a glow line. The icon floats in the middle with big empty top and bottom areas, and the lever sticks out to the right, so it looks off-centre in the Dock grid.
- Dark steel and black socket on a dark squircle gives low contrast against a light Dock or a light wallpaper. Black outline strokes on the isometric faces also look like a game-asset style, not a Mac utility.
- Cliche risk: isometric tech object is the standard AI-illustration look the anti-inspiration card warns about (the floating hero illustration).

Single change that makes it stronger
- Take away the load plate and lever, show the chip itself isometric with the 6 raised lit cores, centred and filling the squircle. At that point it is a 3D rich-1 and it loses the unreadable part.

## rich-3 The Line: 6 / 10

Works
- The only concept that tells what CPU Savior does: jobs wait in line, the front one is let in, the output side is quiet. Ties directly to J's "security guard at the door". The leading bright dot is a clear "next" and gives a small anticipation loop.
- Five lanes plus a die in the middle is a strong, asymmetric composition with a clear left-to-right direction. The dim right side shows "not overloaded", which suits calm and protective.

Fails
- It reads as "circuit board" or "neural network / AI", not "processor". The die is small and floats between traces; there are no pins, no package, and the traces run off the squircle edge and are clipped there. Circuit traces with glowing beads is one of the most common AI-tech icon looks (the card 10 cliche list: progress dots, glowing blobs).
- The dots are glossy pearls with highlights; they read as beads or balls, not as jobs.
- At 32 px the lanes are amber ticks left of a dark square; at 16 px a lit F-shaped mark. The story needs about 128 px to be seen, and J's actual first contact (the menu bar and the small Dock) is smaller than that.
- Corner hold-down brackets look like a camera focus frame or a "scan" icon, which says capture or screenshot, not protect.

Single change that makes it stronger
- Reduce to three lanes entering a bigger die with three large dots, and drop the brackets. Keep it only if J wants the "line" story in the Dock icon at the cost of the instant "CPU" read.

## Honest note on my own set

- plain-3 (check on chip) is generic: a check on a chip is every "verified" or "healthy" icon, and it says nothing about cores or load. Strong at 16 px, weak on being unique.
- plain-2 (boom gate) has real character but the white-and-amber stripes break dark-only house colour, it is off-centre, and it collapses at 32 px.
- plain-1 (four cells, three lit) is the clearest at 16 and 32 px, but a four-cell chip is less rich and less "app-store beautiful" than rich-1.

## Strongest idea across both sets so far

The lit-core grid on a literal chip, drawn as "N of the pool lit": rich-1's concept (6 of 8, matches the app's 6/8) built at plain-1's scale (large chunky cells, chip fills the squircle, amber the only warm colour). Reasons:
1. Obvious at a glance: a chip with lit cells is a CPU, no explanation.
2. It is the app's real number, not a metaphor, so it tells the truth and the menu-bar glyph (chip outline with filled cells) and the Dock icon are one idea.
3. It survives 16 and 32 px because the amber is large and the 6-versus-2 contrast is simple.
4. It carries the "lit only when active" rule for the glow, and it can later animate (cells light as jobs are let in) without changing the icon.

Open weak spot: a lit-core grid says "CPU monitor", not "guardian". The guard story needs to sit in the app UI and App Store copy, or a single small quiet mark (not a shield) on the chip, until J says he wants it in the icon.

## Scores

| Concept | Says CPU | Says CPU Savior | 16/32 px | Dock | Cliche risk | Score |
|---|---|---|---|---|---|---|
| rich-1 Six of Eight | 10 | 5 | 6 | 7 | medium (shield) | 7.5 |
| rich-2 The Clamp | 4 | 4 | 3 | 5 | medium-high (isometric) | 5 |
| rich-3 The Line | 5 | 8 | 4 | 6 | high (circuit traces) | 6 |
