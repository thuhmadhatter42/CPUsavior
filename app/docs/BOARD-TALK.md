# Board Talk

The house voice for hover tips and one-line help (J, 2026-11-18, first written for Beat Key).
Named for the scribble strip on a console: a few words, in the user's own language, readable at a glance mid-session.

J's complaint that started it: the old tips read "psychotic, very verbose"; "it shouldn't be a pop-up that's ten words where it could be three."

Model: Pro Tools hover tooltips. A short title, at most one short line under it.
(Still open from Beat Key's copy: the length rule has not been checked against real Pro Tools tooltips.)

## The rules

1. **Title + one short line.** The title is the control's legend (what is printed on it). The body is a phrase, not a sentence. No second sentence unless it is two words ("Click to unpin.").
2. **Length.** Body target 3-8 words, **60 characters max**. The cap is in code (`HouseTip.maxBody`, `HouseTips.MAX`) and is checked by the tests and again at launch.
3. **The user's words for things.** Use the word J says out loud. "Get", "read", "pin", not "detect", "analyze", "manual selection".
4. **Concrete verbs, first.** Get, send, pin, click, drag, pick, open, reveal, set. Say what the click does ("Click to pin"), not what the control "allows".
5. **Never:** please, you can, allows you to, lets you, simply, easily, in order to, "this will". No explaining why. No marketing. (These eight are checked by code.)
6. **Facts only the control can tell.** What it does, what a click does, the unit ("Semitones", "Cents"). Drop anything the screen already shows.
7. **Shortcut last, in parentheses**, read from its Quick Keys row, never typed twice: `Send key to Auto-Tune (⌃⌥⌘A)`.
8. **Symbols over words** where the screen uses them: `=`, `·`, `›`, `←`, `→`, `%`.
9. **Titles stay as the control's legend**, uppercase as printed, and stay unique.

Sheets follow the same voice (Artemis' rule): a headline, one line, the buttons.

## Before / after (from Beat Key)

| Tip | Before | After |
|---|---|---|
| BPM | The tempo in beats per minute: the whole number to type into your DAW, decimals smaller. Click to switch normal, double and half time. | Click: normal, double or half time. |
| KEY | The key Beat Key hears; the ring and the % under it show how sure it is. | Key heard. Ring and % show how sure. |
| LISTEN | Reads BPM and key live from whatever is playing. Nothing is recorded or saved. | Live BPM and key. Nothing recorded or saved. |
| OPEN AUDIO | Choose audio files on your Mac, then press FIND KEY/BPM. You can also drop files on the window. | Choose or drop audio files, any number. |
| HOLD | Freezes the reading on screen while listening carries on. Press again to follow the music. | Freeze the reading. Click again to follow. |

## Checking a new tip

- Over 60 characters? Cut. The test fails and the launch check logs it.
- Could a word go without changing what the click does? Cut it.
- Would J say it out loud that way? If not, use his word.
- Does it match what the code does today (read the code, not the old tip)?
