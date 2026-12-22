# Design

Resume Optimizer is an editing desk. Two sheets lie side by side, your resume and the job, and
suggestions are marked on the page the way an editor would mark them. The interface stays quiet so the
document can be read.

## Principles

1. **The document is the interface.** Resume text is set as text on a sheet, not summarised in tiles.
2. **One marker.** Highlighter yellow means "this changed" or "this much". It is never decoration.
3. **Say what happened.** Every number has a reason beside it. A failed score says so.
4. **Nothing changes without a decision.** Edits start undecided, and downloads contain only accepted ones.

## Tokens

Defined in `public/static/css/app.css`. Contrast ratios are checked by `tests/test_design.py`.

### Colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `--desk` | `#E4E9E9` | `#0F171C` | Page background |
| `--sheet` | `#FCFDFD` | `#19242B` | Documents, forms, panels |
| `--ink` | `#14212B` | `#E8EEF0` | Text, primary buttons |
| `--ink-soft` | `#43525D` | `#A9B7BF` | Secondary text |
| `--line` | `#C3CCCF` | `#33434D` | Rules between items (decorative) |
| `--edge` | `#66757F` | `#7F909A` | Input and button borders (3:1 or better) |
| `--marker` | `#FFD43B` | `#FFD43B` | Insertions, score fill, current tab, finished stage |
| `--marker-ink` | `#14212B` | `#14212B` | Text on the marker |
| `--alert` | `#A1261A` | `#FF9D8C` | Errors, with an icon or wording as well |

Yellow on white is below 3:1, so the marker never carries meaning alone. Insertions are also underlined,
deletions are struck through, score bars have an ink outline and a printed number, and the current tab is bold.

### Type

| Role | Face | Setting |
|---|---|---|
| Headings, scores | Archivo variable | width 78, weight 700, line height 1.05 |
| Interface | Archivo variable | width 100, weights 400 and 600 |
| Documents | Source Serif 4 variable | weight 400 and 650, line height 1.6 |

Both are self-hosted (SIL Open Font License), 140 KB together. Sizes run
`0.8125 / 0.875 / 1 / 1.125 / 1.375 / 1.75 / clamp(2.25, 5vw, 4)` rem. Reading text is limited to 68 characters.

### Space, shape, depth

- Spacing steps: 4, 8, 12, 16, 24, 32, 48, 72 px.
- Corners are square on sheets and 3 px on controls. Paper has corners; buttons are touched.
- One shadow, under sheets only. Everything else is separated by rules or space.

### Motion

Motion shows a state change and then stops.

| Moment | What moves | Time |
|---|---|---|
| Stage finishes | The marker draws under its name | 320 ms |
| Score arrives | The bar fills from the left. After a re-score it moves from the old value | 700 ms |
| Edit accepted | The struck words fade out and the highlight settles into an underline | 260 ms |
| Edit rejected | The suggestion fades and the strike lifts | 260 ms |

Easing is `cubic-bezier(0.2, 0.7, 0.2, 1)`. With `prefers-reduced-motion: reduce` every change is immediate.

## Layout

- **Start:** heading, then the two-sheet spread (resume left, job right), then one action row.
- **Review:** stage strip, then tabs. The Edits tab puts the marked-up document beside the list of edits.
- **375 px:** one column. The edit list comes before the document, and tabs scroll sideways.
- **768 px:** the spread is side by side. The review stays in one column.
- **1440 px:** document and edit list side by side, 1240 px wide at most.

## Accessibility

Target: WCAG 2.2 AA.

- Everything works from the keyboard. Tabs use arrow keys. With focus inside an edit, `A` accepts, `R` rejects
  and `E` edits; the keys do nothing elsewhere or while typing.
- Focus is a 3 px ink outline with an offset, visible on every surface.
- Targets are at least 24 px, and main actions are 44 px.
- Stage changes, errors and copy confirmations go to a polite live region.
- Inserted and deleted text uses `ins` and `del`, with hidden words for screen readers.

## Writing

Plain and specific. Buttons say what they do ("Download DOCX"). Errors say what happened and what to do next.
No exclamation marks, no emoji, no claims about beating tracking systems.
