# 06 house-look

Thesis: the house look already makes CPU Savior's icon a dark, calm, one-amber-light object; the icon's job is to show one amber light that means "guarded and running", and to leave the glow to the system.

## Palette, read from disk (Accent.swift, Glow.swift, HouseConfig.swift)

- Accent: amber `#ffb020` (rgb 255,176,32). Default for every app; the user can pick another preset.
- Base (dark surface): `#1e1e1e` (rgb 30,30,30). Dark only.
- Glow: Artemis full `rgba(255,176,32,.6)`. Native apps draw it at 0.12 x opacity and 0.06 x radius, so the in-app halo is faint.
- No current icon exists in the repo. Nothing in CPUsavior/app matched AppIcon, .icns or Assets.xcassets. The popover screenshot at /Volumes/J2023/10-dev/cpu-guard-build/popover-screenshot.png was not read for this card.
- App name in HouseConfig: "CPU Guard". Bundle id `com.jshriver.cpuguard`. The working title is "CPU Savior"; confirm which name ships.

## References (verified this turn)

1. **Apple HIG, App icons** — https://developer.apple.com/design/human-interface-guidelines/app-icons.md
   Works: square 1024 layers, the system masks corners, the system adds the highlights and shadows. Steal: "Let the system handle blurring and other visual effects... no need to include specular highlights, drop shadows... glows." Keep the glyph centred and simple.
2. **Raycast, "A fresh look and feel"** — https://www.raycast.com/blog/a-fresh-look-and-feel
   Works: the team tried glass cubes and magnifiers, then chose a keycap, because it "represents our focus on the app's keyboard accessibility." Steal: pick one object that stands for what the app does, and let the object carry the meaning.
3. **MacStories, Things 3 review** — https://www.macstories.net/reviews/things-3-beauty-and-delight-in-a-task-manager/
   Works: "thoughtful splashes of color", colour used sparingly on an airy base; motion and haptics make taps feel "more real". Steal: one lit accent on a calm dark ground, and a small tactile change on the action (for the icon: one light turning on).
4. **Sketch, "tinted app icons" (Marcelo Marfil)** — https://sketch.com/blog/tinted-app-icons
   Quote: "If you provide a flat color glyph, you get a tinted icon that doesn't fit very well." Steal: build depth with gradient and opacity so the dark and tinted variants still read.
5. **Not verified.** Linear's icon pages (changelog 2024-03-20, "a-design-reset") had no icon or colour detail, so no fifth reference is listed.

Verification note: the Raycast press-kit glow claim came from a search snippet only. It is not used here.

## Psychology

A thumb goes to a light that is on and calm. A dark square with one warm amber point reads as "something is watching, and it is fine". Amber is warm and draws the eye without alarm. The risk is that a glowing icon reads as an alarm or a warning, so the light has to be steady and small, and the glow should show only in the active state. The House rule (glow only when active) applies to the icon's mood as well as to the UI. Static icons cannot animate, so the "on" state must be a shape, not a halo.

## Three rough icon ideas

1. Dark `#1e1e1e` rounded square; a single amber `#ffb020` shield outline centred, its inner edge lit with a soft gradient to `#ffcc66`.
2. An eight-segment ring (the core pool): six segments amber `#ffb020`, two segments grey `#3a3a3a`, a tiny amber dot in the centre. Reads as "6 of 8 in use".
3. An amber arch gate, a dark doorway inside, with one amber bar passing through the threshold, as the "one ID let in" idea.

## Three hard rules and pitfalls

1. No baked glow or halo. The HIG says the system adds glows and highlights; a painted one fights the system and goes stale. Keep edges crisp (no feathered foreground edges), so the system effects land cleanly.
2. Keep the amber on the glyph only, and one lit element at most. The house base is dark; a bright background breaks the "dark only" rule and loses the amber. Dark and tinted variants need the same core shape and gradient depth, or they read as flat.
3. No text, no thin lines, no tiny detail. Keep the glyph centred inside the mask, and check it at 16 px in the menu bar and the Dock.
