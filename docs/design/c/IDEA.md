# C: Pencil and pen

**The idea.** An exercise book. Your resume is stuck in the middle of a squared page. Suggestions are written on it **in pencil**, and only you can go over them **in ink**. One rule covers the whole product: *pencil never goes into your file.*

**Why it suits these people.** Students already know what pencil means: not final, easy to rub out. The resume stays whole and looks like itself, so "formatting kept" is something you can see. The file check becomes marks in the margin beside the thing they judge (contact details 20 / 20, length 4 / 15), so the score explains itself. The start form is the label on the cover.

**Screens.** Cover, the book (waiting and review are one page: marks appear first, pencil last), and lend a key. The key page is a loan slip with a tear-off stub, and the stub is the removal token. Cover letter and interview questions would be the next pages of the book. They are not in the prototype.

**Type.** Besley, a Clarendon in the style of printed school stationery, for headings and marks. Cabin for the interface and for pencil. Carlito for the resume, because it matches Calibri's widths; the real tool would use the file's own font. 127 KB. All SIL OFL 1.1.

**Colour.** Cover red `#B51F2E`, squared-paper blue `#D5E4F4`, graphite `#565C69`, ink blue `#1C3FB7`, printed black `#1B1C20`. Black came with your file, grey is ours, blue is what you decided. Changed words are also underlined and removed words struck through.

## Motion

| What moves | When and why | How |
| --- | --- | --- |
| Cover opens | You submit the label; moves you from form to work | 760 ms, `(.6,0,.2,1)`, once per check |
| Pencil appears word by word | Suggestions have passed the check | 120 ms a word, lines 110 ms apart |
| Ink writes over a line | You accept; the change is now yours | Left to right, about 90 to 150 ms a word, overlapping |
| Pencil is rubbed out | You reject | 300 ms, three short strokes |
| Stub tears off | Groq accepts the key; this part is yours to keep | 520 ms, `(.77,0,.175,1)` |

While waiting, nothing loops. Finished steps get a tick and their real time, and the current one counts up.

**Reduced motion.** The book is simply open, pencil and ink switch at once, and the stub sits apart without sliding.

**Riskiest part.** Tone. Red marks beside someone's work can feel like being graded. The marks judge the file, never the person, and there is no overall grade for the match, but this needs testing with real applicants. If it stings, make the marks graphite. The next risk is length on a phone: seven open suggestions make a long page.

**Cost: medium.** The current API returns almost everything. New work: tying each file check to a place on the page, showing the parsed resume as rows (it is plain text today), and the ink and rub-out effects (about 15 lines). Showing the real DOCX or PDF layout instead of a clean copy would raise this to large.
