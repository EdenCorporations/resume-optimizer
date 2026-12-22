# A: Threads

**The idea.** The job sits on the left and your resume on the right. Every requirement is tied to the line that shows it. A thread is **tight** (the line shows it plainly), **slack** (it's there, but weakly worded) or **loose** (nothing in your resume shows it). Accepting an edit pulls its thread tight. We never tie a loose thread for you: you write the line yourself, or cut it.

**Why it suits these people.** Students tend to ask "why didn't I match?", and this answers with a picture of evidence instead of a number. "Never invents" becomes visible, because a gap stays a gap. On the key page the pool is a rope: a lent key is one strand, and returning it pulls the strand out.

**Screens.** Start, waiting and review (one board that fills in), and lend a key. Cover letter and interview questions would be two more views of the same board: which threads the letter uses, and which loose threads they may ask about. They are not in the prototype.

**Type.** Commissioner, one variable file (48 KB). Its flare axis tapers the strokes of the headings like a needle; body text stays nearly plain. SIL OFL 1.1.

**Colour.** Bottle green `#12382F` cloth, pale sheets `#ECF3ED`, marigold thread `#FFB930`, coral loose ends `#FF9F8A`, white for lines you wrote. State is always written out too, never colour alone.

## Motion

| What moves | When and why | How |
| --- | --- | --- |
| Threads draw in | Matches come back, so you see what was found | 560 ms, 55 ms apart, `(.77,0,.175,1)` |
| Slack thread pulls tight | You accept an edit; shows what the choice did | Spring, stiffness 260, damping 15, slight twang |
| Loose thread drops | You say "not true of me" | 520 ms fall and fade |
| Start thread tightens | Both sides are filled in | Same spring |
| Shuttle on the current step | The model is working; no percentage, only elapsed seconds | 1.5 s back and forth |
| Your strand joins or leaves the rope | Key lent or returned | 1100 ms in, 700 ms out |

**Reduced motion.** Threads jump to their final shape, the shuttle becomes a still bar, and nothing else moves.

**Riskiest part.** Matching a requirement to a line. The app finds keywords today, not pairs. A wrong thread is worse than none, so pairs need a quote check like the one the guard already does for evidence. Two smaller risks: many crossing threads get hard to read, and the big picture doesn't fit a phone, where each pair stacks with a short still thread.

**Performance.** The board animates SVG paths on the main thread. With the CPU slowed 4x in headless Chromium the median frame was 33 ms, so it misses 60 fps there. Phones never run it. Test on a real tablet before choosing this.

**Cost: large.** New model output (requirement to line pairs) with validation and tests, a thread layer of about 60 lines of plain JavaScript, two layouts for the review screen, and all templates restyled. No library needed.
