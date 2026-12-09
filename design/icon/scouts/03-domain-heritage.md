# 03 domain-heritage

**Thesis:** CPU Savior is a door, not a brake. The strongest old objects for it are devices that keep a fast machine in a safe band by deciding who passes next, not by stopping it: the flyball governor, the turnstile, the sluice gate and the safety valve. The icon should show one of those, calm and in control, lit amber only when it is working.

## References

1. **Centrifugal (flyball) governor** — https://en.wikipedia.org/wiki/Centrifugal_governor (fetched 2026-12-08)
   - What makes it work: two weighted balls on a spinning spindle rise as speed rises and pull a linkage that partly closes the valve. It throttles, never shuts off, so it holds speed inside a band. Watt adapted it for steam in 1788.
   - Steal: the idea of a ball-and-arm silhouette that lifts with load. Two weights, one spindle, a visible linkage.

2. **Turnstile** — https://en.wikipedia.org/wiki/Turnstile (fetched 2026-12-08)
   - What makes it work: it admits one person at a time, one way, and counts each one. Its shape is a three-arm bar on a vertical post that moves in notches.
   - Steal: the three-arm rotor as a clean, countable mark. Arms can light one at a time, one per lane or job.

3. **Safety valve** — https://en.wikipedia.org/wiki/Safety_valve (fetched 2026-12-08)
   - What makes it work: a fail-safe that releases pressure automatically at a set limit, so the vessel never bursts. Papin's 1679 weighted valve is the origin; the pop valve came in 1873.
   - Steal: the weighted lever and the "release only over the line" idea. The safety is the outline, not a warning sign.

4. **Sluice gate** — https://en.wikipedia.org/wiki/Sluice (fetched 2026-12-08)
   - What makes it work: a gate that is raised or lowered to regulate flow, not to stop it. Mill races were fed through it; Blanken's 1808 fan gate shows the metered-release idea.
   - Steal: a half-raised gate over a channel, so the icon reads as "flow allowed, amount controlled".

5. **Apple HIG, App icons** — https://developer.apple.com/design/human-interface-guidelines/app-icons
   - Status: link only. The fetch returned the page title and no body, so its rules are NOT verified here. Check the live page before any size, margin or layer rule is used.
   - Steal (unverified): nothing taken from it yet.

Shortfall: five real references are given, but one (Apple HIG) has no verified content. Four are verified by fetch this turn.

## Psychology

The pull is control and relief, not alarm. A governor visibly settling its balls, or a turnstile clicking one arm into place, gives the eye a small completed motion: "it is handled." That closure is the thumb-tap pull, provided the motion is slow and ends in rest. It repels when it looks like a warning light, a stop sign, or a red alert; J's brief rules out alarm. The amber glow is the only reward: lit = something is being let through, dark = idle and safe. Lighting only on activity makes the lit state feel earned rather than decorative.

## Three rough icon ideas

1. **Governor:** dark rounded square; a centred amber spindle with two brass-grey balls on angled arms; the arms lift a few degrees and glow amber when jobs run.
2. **Turnstile:** dark slate square; a three-arm bar on a short post, arms in charcoal, one arm amber and shifted a notch to show a job admitted.
3. **Sluice:** dark square; a single amber gate half-raised over a dark channel line, with a thin amber water line under the gate; the gate lifts when the lane opens.

## Hard rules and pitfalls

1. **No text or letters.** The name must not appear in the icon. At 16 px a glyph becomes a smudge, and the brand reads through the shape.
2. **One object, thick stroke, no fine detail.** Governor linkages, turnstile teeth and sluice ribbing vanish under 32 px. Keep one silhouette and drop the rest.
3. **Amber is a state, not decoration.** Use #ffb020 only for the lit/active part. A fully amber icon reads as an alarm, which breaks the guardian feel.

## Notes on the research run

- No app named "CPU Savior" turned up in search. Results showed only generic menu-bar CPU monitors (MacResourceMonitor, NeatMonitor, Stats). Nothing was taken from them.
- Shared log `logs/03-domain-heritage.log` also holds earlier lines from 20:37 (render.py hangs, curl 404s) that this scout did not write. This scout ran no headless browser or render.py.
