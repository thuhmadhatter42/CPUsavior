# 02 best-mac-icons

Thesis: the best Mac icons in CPU Savior's category read as one calm object at 16 px because they draw one idea, a single dominant silhouette with a tiny accent, and the active state is carried by light, not by a second shape.

Scope: WebSearch and WebFetch only, no browser. Items marked unverified are not facts about the icon.

## 5 references

1. **Stats (exelban), menu bar monitor**
   - Link: https://github.com/exelban/stats
   - Verified: one-liner "macOS system monitor in your menu bar"; lists CPU, GPU, memory, disk, network, battery, sensors. README embeds an icon but does not describe it.
   - Works because: the closest category peer, free and open, living in the bar as small live readouts.
   - Steal: the menu-bar-first model. Its glyph competes with a dozen neighbours, so CPU Savior's must read in a crowded bar.

2. **iStat Menus (Bjango)**
   - Link: https://bjango.com/mac/istatmenus/versionhistory/
   - Verified: 7.0 (31 July 2024) added "Added icon menu bar mode" under CPU. Newest listed entry is 7.5 (14 September 2026), details "coming soon".
   - Works because: proves an icon-only CPU state is an expected mode in this category.
   - Steal: an icon-only state that still shows load at a glance, as the fallback to the numeric readout.

3. **Rogue Amoeba, "Free the Icons"**
   - Link: https://weblog.rogueamoeba.com/2026/06/26/free-the-icons/
   - Verified (26 June 2026): Tahoe's enforced squircle erased expressive shapes; colour alone fails users with colour-vision deficiency and makes similar icons hard to tell apart. Quote: "Apple's prohibition on shapes is a step backward for both usability and creativity in app icons."
   - Works because: identity lives in the silhouette, not just the colour.
   - Steal: the silhouette must be identifiable without amber. Test in greyscale.

4. **Halide (Lux)**
   - Link: https://halide.cam/
   - Verified: "Halide was designed with our favorite object in mind: the delightfully tactile and beautiful film camera"; "Gestures are modeled after the intuitive manipulation of dials."
   - Works because: one tactile physical metaphor carried through the product.
   - Steal: pick one physical object (a dial, a gauge, a door) and make the icon feel like something you could turn.
   - Unverified: an older icon rationale about silver-halide emulsion came from a search snippet only; not used.

5. **Things 3 (Cultured Code)**
   - Link: https://culturedcode.com/things/features/ (fetched)
   - Verified: the to-do view opens as "a clear white piece of paper." The page does not describe the icon.
   - Works because: restraint and negative space.
   - Steal: a quiet icon that is not shouting for attention.
   - Unverified: the blue-frame checkmark description came from a third-party icon archive (snippet only); not used.

Not verified: the Apple HIG app-icon page returned only its title on fetch, so Apple's shape and grid figures are secondhand (third-party guides give an 824 px keyline on a 1024 canvas) and must be checked against Apple's live template before build.

## Psychology: why this pulls a thumb, or repels

- Pull: a dial or door object with one warm light. Touch-like shapes read as "I can handle this"; Halide's dial is the proof.
- Pull: calm. A guardian shape with a soft lit centre reads as protection, not alarm. Amber on near-black is warm, not urgent.
- Repel: red, exclamation marks, spinning or pulsing motifs. That is alarm, the opposite of the brief.
- Repel: a generic shield or padlock with no edge. SaaS-default clip-art, not an object you want.
- Dopamine comes from the lit state only: glow when a lane admits a job, dim graphite when the door is empty. The reward is the change.

## 3 rough icon ideas for CPU Savior

1. **Door-dial.** Dark squircle, one raised amber arc like a dial at 6/8, with a small door-frame notch in the bottom edge. Amber arc = active; graphite arc = idle.
2. **Core meter.** Eight short vertical bars, six lit #ffb020, two dim graphite; only the lit bars glow.
3. **Shield with one lit core.** Shield outline in #ffb020 at 2 px on near-black, one solid amber dot centre; the dot brightens and glows only while work is admitted.

## 3 hard rules and pitfalls

1. Test at 16 px in the menu bar and in greyscale first. The silhouette must survive without amber, since menu bar icons get template-tinted.
2. One idea, one accent. Two shapes plus a glow ring is already noise at 16 px. No red.
3. Lit and idle states share one silhouette; only light and fill change, so the bar never jumps. Check on macOS 12 and Tahoe, since shape rules changed (Apple guide not verified this run).
