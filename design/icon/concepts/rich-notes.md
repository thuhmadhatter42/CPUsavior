# Rich Utility Designer: round 2 pitch (rich-1, rich-2, rich-3)

Brief taste: J's ruling (2026-12-08 21:13): "this is a utility app, I want it obvious what it is, not too abstract." Each icon is a real, tactile chip drawn as an object (pins, metal, lit cores), the protective element only a secondary detail. Baked glow kept modest (soft amber pool behind lit cores only). Source: `gen_rich.py` (generates all three SVGs). No text, no external assets. Idle state = dark cores; lit = amber.

Shared colours: amber #ffb020 (lit core gradient #ffd465 to #ff9a08, hot #ffe9a8, warm #e88400), body #2e2e33 to #0e0e10, package #4a4a52 to #1d1d21, dark core #1b1b1f with edge #4a3a18, brass pins #f1d58e / #c49d4c / #7d6330, steel #d3d4da to #6a6b73.

## rich-1: Six of Eight (top-down package)
- Idea: a QFP-style CPU seen from above: brass pins on all four sides, graphite package with pin-1 amber corner, heat spreader, and a recessed die window holding 8 cores in a 4x2 grid, 6 lit amber with a heat gradient, 2 dark. Under the window, a small amber shield-and-check etched in the spreader (secondary guard).
- Scout cards: 03 (chip as governed machine, amber only for lit state), 06 (#1e1e1e base, #ffb020 only as the light), 08 (one lit accent on matte black, Braun style; 6 of 8 matches the app's "6/8"), 02 (one dominant silhouette, light carries active state), 07 (6 of 8 ring idea, made literal).
- Avoids anti-inspiration card: no gauge, no graph, no blob, no sparkle, no stock gear, no generic shield alone (shield is a 40 px detail on a chip).
- Psychology: the lit grid is the reward, a small "six cores are working for me" snap of completion; dark cores leave a gap the eye wants to fill (closure) and match what the menu bar shows. Calm because amber is the only warm thing on graphite, no red. Instantly "that is a CPU", so no decoding cost.
- 32 px: reads as a chip with pins and an amber block; the strongest silhouette of the three.

## rich-2: The Clamp (isometric socket with load plate)
- Idea: a CPU seated in an LGA socket, drawn isometric with real thickness: gold contact lands on the socket tray, chip on top, a steel load plate clamped over it with screws and a lever arm. Six extruded amber cores glow through the plate window, two sit dark and flat. The load plate is the guardian: it holds the chip in place, it does not stop it.
- Scout cards: 03 (governor/valve: a mechanism that holds and regulates, "a door not a brake"), 08 (honest working parts visible, Rams), 04 (one physical object the use implies, light modeled from one source), 01 (separate depth layers that survive Liquid Glass).
- Avoids: no gauge/dial, no shield, no glossy sparkle; the object is a specific real thing a Mac power user has handled.
- Psychology: the tactile pull of a lever and clamp ("I could flip that"), plus depth that makes the amber cores feel switched on. The raised lit cores vs flat dark cores give the on/off reward as shape, not just halo.
- 32 px: weakest of the three; reads as a flat dark slab with an amber cluster. Strongest at Dock and App Store sizes.

## rich-3: The Line (die shot with job lanes)
- Idea: a die macro-shot with a real floorplan (2 columns of 4 cores, a central bus, cache strip) and hold-down corner brackets (secondary guard). Five circuit lanes run into the die from the left, each with amber job dots waiting in line, the front one lit at its pad; the right-hand output lanes are dim. This is J's door and line made literal on a chip.
- Scout cards: 03 (turnstile: counts one at a time), 04 (checkpoint/lane/ticket as the medium), 05 (lit gate for the next job), 09 (closure), 06 (amber only for lit things).
- Avoids: no door/ticket/rope/stage as the main idea (round-1 tropes); lanes are PCB traces, the subject is still a chip.
- Psychology: queue dots are tiny anticipation loops (which one goes in next?); the leading dot being brightest gives a clear "next" and a calm sense of order. Dim output side shows the machine is not overloaded.
- 32 px: lanes blur to amber ticks beside a lit die; the chip is clear, the queue story only appears at Dock size and larger.

## Notes for J / parent
- Pick for "obvious what it is": rich-1. rich-3 adds the story of the line at the cost of small-size clarity. rich-2 is the most beautiful object but least legible small.
- Baked glow is modest and local (amber under lit cores); Apple composites its own highlights, so flat layers survive Icon Composer, baked glow does not. The Tahoe icon grid used: 824 body at 100,100, rx 185 (third-party figures per scout 01, not verified on Apple's page).
- Menu-bar glyph is separate work: the chip-with-pins silhouette of rich-1 converts directly to a template glyph.

## Revision (round 2, after plain-on-rich critique)

Pre-revision files kept in `concepts/v1/` (PNGs, SVGs, `gen_rich_v1.py`). Generator now `gen_rich.py`. Renders checked at 1024 and 32 px (and 192 px enlargement of the 32 px file).

Taken from the critique: brass pins competed with amber, so all pins are now cool silver and amber is the only warm colour. Cores were too small and etched: removed the line etching and enlarged the die window so 6 lit vs 2 dark survives 32 px. The shield-check was a cliche that vanished below Dock size: deleted from the icon (guard story belongs in app UI and store copy, as the critic said). The clamp hid the chip: deleted. Brackets read as a camera focus frame: deleted. Glossy pearl dots read as beads: now flat matte discs.

Rejected: the critic's suggestion to drop the guard idea entirely and recolour nothing else was taken in full for rich-1, but I did not add a replacement "quiet mark". Reason: J asked for obvious and not abstract, and any extra mark adds back the decoding cost. The queue story stays only in rich-3, where it is the point.

### rich-1 Six of Eight
- Chip now spans about 660 px of the 824 squircle (was about 570). Pins 8 per side, 34 px wide, silver. Shield removed. Die window 440x320 with chunky 4x2 cores, no etching. Pin-1 corner marker kept (amber, tiny).
- 32 px: pins show as a grey fringe, the 6 lit cores and the 2 dark ones are distinguishable. Best small read of the set.

### rich-2 The Clamp (renamed in spirit: "The Chip, Raised"; id and filename unchanged)
- Load plate, lever and socket removed. It is now the chip itself in isometric: slab, silver pins on all four sides, heat spreader, recessed die window, 6 raised amber cores and 2 flat dark ones. Black outline strokes removed. Scaled up and centred.
- Keeps the one thing the critic praised (raised lit vs flat dark as shape, not just glow). Still the weakest at 32 px: the diamond shape reads as a chip but the 6 vs 2 count is lost. Ranked third for "obvious in the menu bar".

### rich-3 The Line
- Cut from five lanes to three, with three large matte job discs (front one hot and glowing at the middle pad, next one amber, last one dim), flowing into a full chip package with silver pins on three sides and the left side open as the gate. Brackets and via-grid removed. Die is now 2 cols x 4 rows: 6 lit, 2 dark, same 6/8 truth as rich-1.
- Fixes "circuit board / neural net" because the object is now an unmistakable package; the queue is a bonus that still reads at 32 px as three amber ticks feeding a lit chip.

### My ranking now
rich-1 (clearest, matches the app's 6/8), rich-3 (same chip plus the line story), rich-2 (best object, weakest small).
