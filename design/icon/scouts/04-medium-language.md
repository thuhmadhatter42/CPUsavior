# 04 medium-language

**Thesis:** CPU Savior is a checkpoint, not an alarm. Its medium is the machine's own furniture: a door, a lane, a ticket, a gauge. The icon should show one lit thing in a dark, calm frame, and let the light mean "this is letting something through."

## References (live links checked this run)

1. **Bjango, "My Mac app icon design workflow"**: https://bjango.com/articles/macappiconworkflow/
   - Works on a 32×32 grid so it scales cleanly; designs in greyscale or a limited palette first; tests at 32 px and again at Dock size.
   - Steal: build a physical-looking object, then trace it as flat vector shapes; a backlit glow comes from one light source with physical falloff, not a paint-on halo.

2. **Raycast, "A fresh look and feel" (July 19, 2022)**: https://www.raycast.com/blog/a-fresh-look-and-feel
   - Tried glass cubes and magnifiers, then kept a keycap: "what stuck was a keycap." The metaphor came from the product's keyboard-first use.
   - Steal: pick one physical object the app's use already implies (a gate, a ticket, a gauge) and let that be the icon's whole idea. Keep the rest of the icon restrained.

3. **Linear, "Linear Liquid Glass" (October 21, 2025)**: https://linear.app/now/linear-liquid-glass
   - "we modeled a physical light source that moves through space as you interact with the app": light is modeled, not decorative. Depth comes from blur, masking and one highlight; they skipped refraction for readability.
   - Steal: glow should follow a real source and respond to state. Lit = something is moving; unlit = still.

4. **Gruber, "macOS 26 Tahoe's Dead Canary Utility App Icons" (August 25, 2025)**: https://daringfireball.net/2025/08/macos_26_tahoes_dead_canary_utility_app_icons
   - Names Disk Utility and Expansion Slot Utility as icons with no recognisable subject. A wrench motif inside Tahoe's squircle leaves "about 10 percent" of the icon to identify the app.
   - Steal: the negative example. The one subject must be readable in the first half-second. Anti-goal: a generic wrench or bolt.

5. **MacRumors, macOS 27 Golden Gate menu items (June 11, 2026)**: https://macrumors.com/2026/06/11/macos-27-golden-gate-menu-items/
   - Apple removed most menu-row glyphs: "In Golden Gate though, they're gone – or only used where genuinely useful."
   - Steal: restraint is the current house style. Use one glyph where it earns its place, nothing decorative.

Not used: exelban/stats (its README gives no description of menu-bar visuals; its screenshots were not readable) and iStat Menus (no icon breakdown found). Raycast's launch-week "red glow" line appeared only in a search snippet and is **unverified**; it is not used as a rule.

## Psychology

- A single lit amber point in a dark field pulls the eye, the way an indicator light does. Light that appears only when something is active turns attention into a small reward: the thumb goes toward the thing that is "on." This is a hypothesis from design reasoning, not measured.
- A checkpoint shape (door, lane, stub) reads as control and protection, not threat. Warm amber on near-black reads as "watched and safe"; hard red or alarm icons push the thumb away. Keep red out.
- The dopamine layer comes from anticipation: an empty gate that opens when a job gets through. Keep it to one event shape, not a constant animation.

## Three icon ideas (from this lens)

1. **Gate lamp**: dark squircle, one vertical amber gate bar at 60% height, a soft amber glow on the bar's lower edge only when a lane is admitting work.
2. **Core dial**: dark squircle, a ring of 8 short ticks, 6 lit amber, 2 dim grey, a single lit tick sweeping clockwise when a job is admitted.
3. **Ticket stub**: dark ticket shape with a notch on the left edge, one amber queue line through it, two faint stubs peeking behind; the amber stub glows when it is called up.

## Three hard rules and pitfalls

1. **One readable subject.** Tahoe's squircle leaves little room; the guard, gate or gauge must read at 16 px and at Dock size. No wrench, no bolt, no three-part compositions.
2. **Glow is earned by state.** No static halo. Unlit = still and dark; lit = admitting or running. Do not copy third-party hex values for the glow (the Linear style guides disagree with each other); derive from #ffb020 and test on black.
3. **Monochrome menu-bar glyph separately.** The menu-bar icon must stand alone at about 16 px in both light and dark menu bars and must not depend on the amber app-icon glow. Verify on macOS 26+ that the app is allowed to show a menu-bar item (the Stats README notes this gate).
