# 01 apple-rules

**Thesis:** Apple's current icon system is a frame, not a picture. Tahoe forces every app icon into one squircle and builds it from layers that the system lights and refracts, so CPU Savior's icon should be one calm amber-lit shape with at most two or three layers, designed to read at 16 px, and a `.icns` fallback is needed for macOS 12.

## Status of this card

- Verified live this run: Apple HIG "App icons" page exists at its URL, but WebFetch returned only the page title, so Apple's own rule text is **not verified here**. Everything below marked "third-party" is from a developer source, not Apple.
- Komori (macOS icon guide) returned HTTP 403, so its numbers are **not used**.
- Full error log: /Volumes/J2023/10-dev/CPUsavior-icon-work/logs/01-apple-rules.log

## References

1. **Apple HIG, App icons** — https://developer.apple.com/design/human-interface-guidelines/app-icons (page live, body not retrieved).
   - Works: sets the system rules (layers, six appearances).
   - Steal: nothing yet; read it in a browser for exact wording before the build.

2. **Liquid Glass design, "Liquid Glass icons: six appearances in Icon Composer"** — https://liquidglassdesign.com/blog/liquid-glass-app-icons-icon-composer (fetched and read).
   - Works: shows the Icon Composer model: max four groups, per-group specular, blur, refraction, shadow; Default, Dark and Mono are authored, Clear and Tinted are generated.
   - Steal: author Default and Mono first. Mono drives both Clear and Tinted, so a plain amber-on-black mark gets the variants for free.

3. **Michael Tsai, "Separate Icons for macOS Tahoe vs. Earlier"** — https://mjtsai.com/blog/2025/08/08/separate-icons-for-macos-tahoe-vs-earlier/ (fetched; dated 2025-08-08 to 2026-02-04).
   - Works: documents the Xcode 26 beta fight over showing a different icon on macOS 26 vs older systems, and Apple's reply "this is by design" (2025-09-10).
   - Steal: plan for a separate pre-Tahoe `.icns` from day one; don't rely on one `.icon` file for Monterey.

4. **Apple Developer Forums, thread 794485, "Icon Composer: Any way to add icons to the app bundle for older macOS versions?"** — https://developer.apple.com/forums/thread/794485 (fetched).
   - Works: records the workarounds people use (name-matched `.appiconset`, `--enable-icon-stack-fallback-generation=disabled`, a hand-built hybrid `Assets.car` plus `.icns`) and that the flag stopped working in Xcode 26.1.
   - Steal: do not design the build around the undocumented flag. Ship the `.icns` path and test it on the Intel Mac Pro (macOS 12.7.6).

5. **One Foot Tsunami, "Tahoe's Terrible Icons"** — https://onefoottsunami.com/2025/11/05/tahoes-terrible-icons/ (fetched; dated 2025-11-05).
   - Works: a critique of "icon jail": non-squircle icons get placed on a grey tile on macOS 26. Its point is that the uniform frame strips personality.
   - Steal: the grey-tile warning. The icon must sit inside the squircle as its own shape (a window-of-amber, not a free-floating object).

## Psychology: why this pulls a thumb

- A single lit amber point in a dark squircle is the classic "something is alive here" cue: it draws the eye and reads as a status light that wants attention, which matches the glow rule (lit only when something is active).
- The guardian metaphor works best as a closed door with a small open gap. A closed-looking shape feels safe; the gap creates a small curiosity loop ("what is passing through?").
- Calm over alarm: low contrast around the lit point, no red, no exclamation. Restraint reads as control, which is the feeling J wants.
- Risk: Tahoe's frame strips personality (point 5), so a plain rounded square with a dot will look generic. The dopamine must come from one precise detail, not from the frame.

## Three rough icon ideas (this lens)

1. **Gate ring:** dark squircle; a thick amber arc (#ffb020) across the top third, like a doorway lintel, with a single bright amber dot passing under it. Glow on the dot only.
2. **Core gauge:** dark squircle; eight short bars in a ring, six lit amber (#ffb020), two dim grey; the lit count is the "6/8" the app shows. Simple enough for 16 px.
3. **Checkpoint tick:** dark squircle; a small amber check inside a circle at centre, with a faint amber halo behind it. Reads as "allowed in" and works as a Mono silhouette.

## Hard rules and pitfalls

1. **Squircle grid is third-party, not Apple-verified.** Sources agree on a 1024 px canvas with about an 824 px inner squircle (about 100 px margin), corner radius about 185 px. Verify on Apple's page before the master is drawn. Icon Composer exports with no margin (mjtsai, 2025-10-02), so the margin must be added in the design.
2. **macOS 12 needs a hand-made `.icns`.** The `.icon` file goes to `Assets.car` (macOS 26+); the older systems read `CFBundleIconFile`. Do not rely on Xcode's auto-generated fallback, and do not rely on the 26.1-broken flag. Test the fallback on macOS 12.7.6 before any ship.
3. **Glass belongs to the control layer, not to the content.** Keep the amber mark as a flat or lightly lit layer; put the glass effect only on a background group. "Glass on glass" and busy refraction fail at small sizes and on older macOS, where refraction shows no effect (liquidglassdesign).
