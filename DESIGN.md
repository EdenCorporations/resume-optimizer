# Design

An exercise book. Your resume is stuck in the middle of a squared page. Suggestions are written on it in
pencil, and only you can go over them in ink. One rule covers the whole product: **pencil never goes into
your file.**

The approved direction and its prototype are in [docs/design/APPROVED.md](docs/design/APPROVED.md).

## Principles

1. **Pencil is ours, ink is yours.** Anything a model wrote is graphite until someone inks it. Only ink can be downloaded.
2. **Judge a line where it lives.** The resume stays whole, and marks, reasons and choices sit beside the line they are about.
3. **Marks help, they don't grade.** Margin marks are graphite, and each lost mark says what to fix. Red is for the cover and for real errors.
4. **Say what happened.** Refused suggestions are listed with their reason. A step that failed says so and offers a way on.
   "Nothing left to decide" appears only when there was something to decide.
5. **No shortcuts past a decision.** There is no "accept all", no predicted interview chance and no single match score.

## Tokens

Defined in `public/static/css/app.css`. Contrast is checked by `tests/test_design.py`.

### Colour

Black came with your file, grey is ours, blue is what you decided.

| Token | Value | Use |
|---|---|---|
| `--cover` | `#B51F2E` | The cover and the keys page |
| `--spine` | `#8D1522` | Header, footer, spine, current page tab |
| `--cover-line` | `#DC7B86` | Rules on the cover (decorative) |
| `--paper` | `#FFFFFF` | Paper, panels, text on red and blue |
| `--rule` | `#D5E4F4` | The squares (decorative) |
| `--line` | `#A9B8C9` | Rules between items and paper edges (decorative) |
| `--field` | `#F3F7FC` | Inputs, which also have a 2 px black base line |
| `--print` | `#1B1C20` | Text, button outlines |
| `--soft` | `#50545F` | Secondary text |
| `--pencil` | `#565C69` | Suggestions and margin marks |
| `--ink` | `#1C3FB7` | Decisions, main buttons, focus outline |
| `--ink-deep` | `#142F8C` | Typed text, main button hover |
| `--heading` | `#1F4E5F` | Section headings inside the resume |
| `--alert` | `#A3101F` | Errors, blanks to fill, text a parser lost |

Colour never works alone. New words are underlined and removed words struck through. Words that came from the job
have a double underline and are named in the note. Blanks and parser problems have a wavy underline and a sentence.

There is one theme. A dark version would need its own paper, pencil and ink, so it is left out until it is designed.

### Type

| Role | Face | Setting |
|---|---|---|
| Headings, marks, big choices | Besley variable | weight 680, tracking -0.018em |
| Interface and pencil | Cabin variable | weights 400 and 650 |
| Resume and letters | Carlito | 400 and 700. It has Calibri's widths |

All self-hosted under the SIL Open Font License, 127 KB together. The base line is 28 px, the size of one square.

### Shape

- Paper has square corners. Labels and slips are cut round (10 to 16 px). Buttons are pills.
- A solid outline is a choice of yours. A dashed outline is pencil: "Rub it out", "Not me".
- No shadows. Paper is separated by lines and by the squares showing through.

## Pages

| Page | What is on it |
|---|---|
| Cover | The label (job, resume, career stage), then a shelf: last check, versions, past checks |
| Compare | Up to three jobs side by side, then the words each one asks for |
| Resume | The book. Marks left, resume centre, notes right, working at the back |
| Parser | Your file beside the text our parser reads, in its order |
| Letter | A draft in pencil. Inking it unlocks the download |
| Interview | Questions, and the terms you ruled out |
| Versions | Named copies kept in this browser |
| Keys | Your own key for this session, and the companies we take keys from. The loan slip and stub appear only when `DONATIONS_ENABLED` is on |

### When there are no suggestions

| What happened | What the bar says | Way on |
|---|---|---|
| Still running | "Reading and marking. You can read along." | |
| Waiting for a limit | "The suggestions are waiting for the limit to clear. They try again by themselves." | Your own key |
| Limit reached, too many requests, connection lost, page closed | "No suggestions yet:" and which one | Try again |
| Failed | "The suggestions step failed, so there are none to show." | Try again |
| All refused | "All 5 suggestions failed our honesty check, so there is nothing to show." They are listed below | Ask again |
| None offered | "The model suggested no changes to this resume." | Ask again |

### The department question

It comes right under the report of a download: people are looking there, and they already have their file. It says why we ask.
Closing the report closes it. A browser that has answered is not asked again.

### The loan slip

The order is fixed: what lending means, the key, what this company costs and does with prompts, the daily limit, the warning
about the donor's account, consent. A company that bills clears any tick made before its costs were on the page.

Pages live in the address after `#`, so Back works and a reload returns to the same page.

### Widths

- **375 px:** suggestions come one line at a time, with three choices at the thumb: "Keep mine", "Use this", "Write my own".
  "Show me the page" is always there. The parser page shows one side at a time.
- **768 px:** the page view. Marks sit above their line and notes below it.
- **1440 px:** three columns: marks, resume (680 px at most), notes. The resume sets the spacing. Marks and notes are placed beside
  their line and never stretch it. Each note is one line: "Ink it", "Rub it out", "Why". Only the active one unfolds, starting with
  the first and moving on after each decision. Notes it covers step aside until it folds.

## Motion

Everything is in `public/static/js/motion.js` and animates only `transform`, `opacity` and `clip-path`.

| What moves | When and why | How |
|---|---|---|
| Cover opens | You submit the label; it moves you from form to work | 760 ms, `(.6,0,.2,1)`, once per check |
| Pencil appears word by word | Suggestions have passed the check | 120 ms a word, lines 110 ms apart |
| Ink writes over a line | You accept; the change is now yours | Left to right, about 90 to 150 ms a word, overlapping. 480 ms a line on phones |
| Pencil is rubbed out | You reject | 300 ms, three short strokes |
| Kept words travel | You compare your line with ours | 460 ms, `(.77,0,.175,1)`. New words rise in 260 ms, old ones leave in 180 ms |
| Next line | A decision on a phone | Out 150 ms, in 260 ms |
| Stub tears off | A lent key passes its test | 520 ms, `(.77,0,.175,1)` |
| Buttons give | Press | 140 ms, scale 0.97 |

While waiting, nothing loops. Finished steps show a tick and their real time, and running ones count up.

Keyboard decisions skip the movement, so repeated presses stay instant. With `prefers-reduced-motion: reduce` the book is
simply open, pencil and ink switch at once, and the stub sits apart without sliding.

## Accessibility

Target: WCAG 2.2 AA.

- Everything works from the keyboard. With focus inside a pencilled line, `A` inks it, `R` rubs it out and `E` opens it for
  writing. The keys do nothing elsewhere or while typing.
- Focus is a 3 px outline: ink on paper, white on red. After a decision, focus moves to that line's Undo.
- Focus never lands on a note that is covered: reaching one folds the note above it.
- Main targets are 44 px. Links beside a line are at least 24 px. The three phone choices are 84 px.
- Steps, decisions and errors go to a polite live region. Suggested, removed and blank text has hidden words for screen readers.
- The parser page describes each problem in words beside the line. The boxes on the picture only repeat it.

## Writing

Plain and specific. Buttons say what they do ("Ink it", "Download the ink"). Errors say what happened and what to do next.
Quotes from the job are exact or absent. No exclamation marks, no emoji, no claims about beating hiring software, and no
vendor names beside our own parser's results.
