# Rich Utility Designer on the Plain-Spoken set (round 2)

Looked at: plain-1/2/3 at 1024, the supplied 32 px files, my own 16 px downsample (sips), the plain notes, and anti-inspiration card 10. Judged against J's ruling (2026-12-08 21:13): obvious it is a utility, not abstract, calm guardian.

Shared issues across all three (they share one chip drawing):
- The chip package fills only about 45% of the squircle width. Pins are the lightest, highest-contrast shape (#b8b8c0 on near-black), brighter than the graphite body, so at small sizes the eye lands on grey sticks, not amber. Pin colour should drop in value or go warm brass so amber is the only bright hue.
- Body (#4a4a52 to #2c2c32) is close in value to the background (#2a2a2f to #131315): the chip edge is carried by a 1.5 px rim only. Dark-on-dark Dock presence is thin.
- Flat, even pins and a plain rectangle package: it says "CPU clip-art", not "beautiful tactile object". J asked for obvious, not generic; materials (brass, bevel, spreader plate) are where it earns the tap.
- Dock among other icons: all three are dark squircles with a centred grey chip. Next to Activity Monitor, Stats and System Information (also chip-centred) they differ only by the amber. That is enough colour to find it, not enough to be remembered.

## plain-1: Four Cores, Three Lit. Score 7/10
Works:
- Best 16/32 px read of the set: three fat amber squares on a dark well still show as "chip with lit cores" at 16 px (checked). Big cells, few shapes, one hue.
- Honest data: 3 of 4 lit is the app's cores-in-use readout. The dim cell is a real open slot (closure pull) without alarm.
- Amber appears only on active cells, which matches the house rule (glow only when active). Calm, no red.
Fails:
- A 2x2 grid of rounded squares reads as a tile/launcher glyph (Microsoft-logo or Launchpad-like) before it reads as cores. Chip pins rescue it, but the die is the focal point and the die is a generic grid.
- 4 cores does not match J's pool (8 cores on his Macs, "6/8" in the app). A 3/4 icon cannot grow into the app's real numbers.
- Says nothing about the guard. It is a CPU monitor icon; the "waits at the door" idea is absent (acceptable per J's ruling, but it is the app's only differentiator).
- Glossy cell highlights are a flat white band on top; looks plastic, not like silicon.
Single change: move to 8 cores as 4x2 with 6 lit (the app's real "6/8"), keep the cells fat enough to survive 32 px (cells at least ~10% of icon width), and replace the pale grey pins with brass or a darker steel.

## plain-2: Chip With a Boom Gate. Score 5/10
Works:
- The only concept with a verb: something is being allowed in. The raised arm is a small, readable story and the most characterful drawing of the three.
- Concept maps to J's "guard at the door, not a bouncer": a gate lifts, it does not slam.
Fails:
- Composition is lopsided: chip pushed up and right, gate pushed down and left, large dead space bottom right. In the Dock it looks off-centre and smaller than its neighbours.
- The glow is a hard-edged disc visible behind the chip (the circle edge is obvious at 1024). Reads as a rendering mistake, and it is baked glow Apple will not composite.
- The white-and-amber hazard stripes are the brightest, highest-contrast object, brighter than the chip. They say "construction / caution / parking garage", which fights the calm guardian feel and the card-10 rule of not alarming. Boom gate is also a parking-app cliche.
- The arm overlaps the pin row and the chip corner awkwardly; at 32 px the arm collapses into a muddy diagonal (confirmed in the 32 and 16 px files, which read as a dark blob with amber bits).
- Solid single amber die square is less informative than plain-1's cells: no core count.
Single change: centre the chip, make the gate a short, low-contrast amber arm (no white stripes, or stripes in two ambers) that stays inside the chip's silhouette and never crosses a pin row; remove the glow disc.

## plain-3: Cleared Chip. Score 6/10
Works:
- One shape, strong silhouette: the check is bold and the second-best 16 px read (an amber tick on a dark square survives).
- Calm: "handled", nothing flashing. Glow is behind the check only and modest.
- Clean, instantly obvious "chip".
Fails:
- A check on a chip means "hardware passed diagnostics", not "jobs wait in line". It is the generic OK mark; sits next to Reminders and every to-do/antivirus app. Cliche risk is the highest of the three.
- Static and always "done": no sense of load. A CPU utility whose icon always says all clear loses the core-count idea of plain-1 and the lit-vs-idle state that carries the amber rule.
- The check is oversized and slightly crude (round-capped stroke, no weight variation); on the die it overpowers the chip so the chip becomes a frame. Check glow is baked, which Apple strips.
Single change: shrink the check into a small badge (about 1/4 of the die) in the corner or under a row of cores, and give the die the lit-cell grid so core load stays the hero.

## Strongest idea across both sets so far
The strongest idea is "the chip itself is the readout": eight cores on a real package with 6 lit and 2 dark, so the icon states the app's 6/8 and says CPU with zero decoding. It appears in my rich-1 (brass pins, spreader, 4x2 window, small shield-check) and in plain-1 (3 of 4). Honest verdict: plain-1 beats my rich-1 at 16/32 px because its cells are fat and its shapes few; rich-1 beats plain-1 at Dock size on materials and on matching 6/8. The winning icon is rich-1's package and 4x2 grid with plain-1's cell scale (cells bigger, fewer hairlines, window tighter), brass pins, and the shield-check kept only if it is big enough to read, otherwise dropped. plain-3's check and plain-2's gate are best kept as the menu-bar/"state" language (a check badge when idle-clear, a gate glyph in the queue UI), not as the main icon.
