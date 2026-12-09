# 10 anti-inspiration

Thesis: a CPU guard icon earns a thumb-tap by being specific and quiet, not by looking like "AI". The menu-bar monitors already on the Mac all reach for the same percentage-and-graph vocabulary, so the stealable move is a calm, single guardian mark that is lit only when work is queued or running.

## Five real references (live links, fetched this run)

1. **Stats** (open source, exelban) — https://github.com/exelban/stats
   - Works: the category standard. Free, native, one-line "macOS system monitor in your menu bar", shows CPU as a live menu-bar item.
   - Steal: the trust signal of open source and a plain, unshowy one-line promise.
   - Avoid: the dense multi-metric look; it reads as a dashboard, not a guard.

2. **iStat Menus** (Bjango) — https://bjango.com/mac/istatmenus/
   - Works: "Everything about your Mac, right in your menu bar." Each stat is its own item; a "Combined" mode merges several into one item and moves detail into the dropdown.
   - Steal: the Combined idea. One quiet item, detail on click.
   - Avoid: the marketing "ultimate" tone; it is the reason the category looks like a cockpit.

3. **DodoPulse** (open source) — https://github.com/DodoApps/dodopulse
   - Works: one-line promise "A lightweight, native macOS menu bar app for real-time system monitoring with beautiful mini graphs"; left-click opens cards with a per-core history graph.
   - Steal: the per-core history as a detail view, not as the icon.
   - Avoid: the "beautiful mini graphs" wording is itself the cliché. Its icon is not described on the page, so no icon claim is made here.

4. **ActivityBar** (App Store) — https://apps.apple.com/us/app/activitybar-menu-bar-stats/id6447080018?mt=12
   - Works: lets the user pick a percentage readout OR a custom bar icon for CPU. A real choice of how the metric looks.
   - Steal: an optional, low-noise readout the user can turn down to a glyph.
   - Avoid: it still assumes the metric must be shown as a number at all times.

5. **Amphetamine** (App Store, keep-awake utility) — https://apps.apple.com/us/app/amphetamine/id937984704
   - Works: "Powerful keep-awake utility". A small utility that does one job; the icon is updated in v5.3 and rebuilt in v5.0 per the version history.
   - Steal: a utility that is judged by one state change (awake or not). The CPU guard can be judged the same way (waiting or clear).
   - Avoid: icon shape and colour NOT verified: the App Store page shows placeholder icon images only. Do not cite its art as a look to copy until checked on a real screenshot.

## The psychology

- A thumb is pulled toward a mark that promises control with a small reward: a calm glow that turns on only when something is actually happening (the door opening, a job let in). Anticipation, not alarm.
- It repels when it looks like a generic gauge or a "boost" button, because those promise a speed-up the user already distrusts. Protective > exciting: the icon should say "someone is watching the door", not "faster!".
- AI-slop tells lower trust fast. The builtin.com "AI design slop" article (https://builtin.com/articles/ai-design-slop-era) names these clichés (interface-level, not icon-level; no statistics cited): the gradient blob, the donut-chart dashboard card, the "floating" hero illustration and the progress dots. Those are the tells a sophisticated Mac user spots in a second.

## Three rough icon ideas from this lens

1. A dark squircle with a single amber (#ffb020) door-arch silhouette; inside it, a small amber dot that glows only when a lane is open. Dark = off, glow = active.
2. A thin amber ring around a dark disc, the ring broken into 8 segments (one per core in the pool), with 6 segments lit to show "6/8" at a glance. The glow is only on the lit segments.
3. A solid amber guard-shield with a notch cut where a tiny queue of three bars enters; no gradient, no sparkle, one flat colour on near-black.

## Three hard rules and pitfalls

1. No gradient blob, no glossy sparkle, no stock gear, no generic "robot" or play triangle. If the mark could be a different app with the name swapped, it fails.
2. The glow is lit only when something is active. A constantly glowing icon teaches the thumb to ignore it.
3. Under about 18 px (menu bar), the mark must read as one shape. Test it as a silhouette in both light and dark menu bars before any colour work; no text, no more than two shapes.

## Not verified / gaps

- Apple's App Icon HIG page returned only its title to WebFetch, so no Apple rule is quoted here.
- Amphetamine icon art is unverified (App Store page shows placeholders).
- No real-search render used: per the hard rule, research was WebSearch and WebFetch only.
