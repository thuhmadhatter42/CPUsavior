# Plain-Spoken Utility Designer: round 2 concepts

Rule from J (2026-12-08 21:13): obvious what it is, not abstract. Every concept is a literal processor chip (body, pins on the sides, notch dot), the way Activity Monitor / System Information say what they are. No gauges, dials, shields, doors, tickets or ropes. Generator: gen_plain.py. Log: ../logs/plain.log.

## plain-1  Four Cores, Three Lit
- Idea: a CPU chip in top view, die split into four core cells; three glow amber, one sits dim graphite. It is the app's "cores in use out of the pool" readout drawn as the chip itself.
- Scouts: 02 (core meter, one silhouette lit vs idle), 08 (one warm accent on matte black, honest working parts), 10 (calm single mark, anti-gauge), 01 (one amber shape, two or three layers).
- Psychology: the dim fourth cell is an open slot and the eye wants it filled; amber only on active cells, so lit equals work admitted. Square cells and glossy tops look like keys you could press. No alarm colour.
- Colours: #ffc640 to #ff9d10 (lit cells), #17171a (die well), #2c2c32 (idle cell), #4a4a52 to #2c2c32 (chip), #b8b8c0 to #8a8a94 (pins), background #2a2a2f to #131315, glow #ffb020.

## plain-2  Chip With a Boom Gate
- Idea: the chip with a striped amber-and-white boom gate raised in front of it. Chip says CPU, gate says "decides who goes in", raised arm says allowed through, not a bouncer. Die lit solid amber.
- Scouts: 03 (sluice/turnstile: a gate that regulates, never shuts off), 05 and 10 (guard checking in, not alarm), 04 (checkpoint, one lit thing).
- Psychology: the diagonal arm adds motion and a small story (gate just lifted), and everyone reads hazard stripes as "controlled access". The die glows because the gate let work in. Most characterful of the three, least minimal.
- Colours: stripes #ffc640 to #ff9d10 on #f4f4f6, post #4a4a52 to #2c2c32, pivot #17171a with amber hub, pins #b8b8c0 to #8a8a94, glow #ffb020. Weakest at 32 px (arm thins out); chip plus amber die still reads.

## plain-3  Cleared Chip
- Idea: the chip with one big glowing amber check mark on its die: the processor, cleared and protected. The check is the guard having verified the ID.
- Scouts: 01 (checkpoint tick works as a Mono silhouette), 09 (closure and completion reward in one glance), 07 (one gesture, blur test), 06 (one lit element at most).
- Psychology: a check is the most-tapped completion mark there is, so the thumb gets the small "handled" reward at once; glow sits only behind the check, so it reads calm. Strongest read at 16 px.
- Colours: check #ffc640 to #ff9d10 with #ffb020 halo, die #17171a, chip #4a4a52 to #2c2c32, pins #b8b8c0 to #8a8a94, notch dot #ffb020.

## Shared notes
- Grid: body 824x824 at (100,100), rx 185, soft drop shadow (0,14, blur 16, 55%), 1.5 px inner rim.
- Menu-bar glyph (separate, monochrome template): chip outline with pins; plain-1 = four cells with three filled, plain-3 = check inside.
- Contact sheet previews are PNG with transparent corners (viewers may show them on white).

## Revision (round 2, after rich-on-plain critique)
Generator: gen_plain2.py (v1 files kept in concepts/v1/). Taken from the crit for all three: chip now fills ~65% of the icon width (was ~45%), pins dropped to muted brass so amber is the only bright hue, body lightened against a darker background and given a heat-spreader plate so the edge is carried by value not a hairline, baked glow disc removed (glow is now a tight blur hugging only the lit shapes), glossy white band on cells replaced by a three-stop amber gradient. Rejected: "silicon-realism" extras (more pins, fine hairlines): they die at 32 px and J asked for obvious, not detailed.
- plain-1 Four Cores, Three Lit -> Eight Cores, Six Lit: took the crit's single change in full: 4x2 cells with 6 lit, the app's real "6/8", cells fat (~9% of icon width each) so they survive 32 px. Rejected adding the shield-check: unreadable at small sizes and says nothing a lit cell does not.
- plain-2 Chip With a Boom Gate: took: centred chip, no white stripes, no glow disc, arm kept inside the chip silhouette and off every pin row. Stripes are now two ambers (light/dark), calm not hazard-tape. Added the story the crit said the die lacked: the arm is raised at left, the four cores beyond it are lit (admitted), so it shows the app's real job (decides who goes in) and has a core count. Not taken: dropping the gate; it is the only concept that carries the guard idea. Still the weakest at 32 px (gate becomes a diagonal fleck) but the chip plus lit cores still read.
- plain-3 Cleared Chip: took: check no longer overpowers the die (thinner, tapered two-weight stroke, tight keyline instead of a fat sticker outline) and the die now carries the faint 8-core grid so load stays in the picture. Rejected: shrinking the check to a corner badge: that makes plain-3 a copy of plain-1 and the badge fails at 16 px (the crit itself says so for the shield). The check stays the hero; cells are texture.
Checked at 1024 and 32: all three read as "CPU chip with amber" at 32 px; plain-1 is clearest.
