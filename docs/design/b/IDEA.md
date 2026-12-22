# B: One line at a time

**The idea.** One sentence fills the screen and asks for one decision. The colour of the whole screen says whose words you are reading: **yellow is yours, blue is ours, pink is a question only you can answer.** Switch between the two versions and the words you wrote travel to their new places, while only the changed ones appear or leave.

**Why it suits these people.** It is built for a phone and a thumb, with three large targets at the bottom. Nobody faces a wall of suggestions, and nothing can be accepted by accident in bulk. Waiting becomes useful: while the model works, we ask "Have you used Snowflake?" about terms the job wants and the resume lacks. A no keeps the term out. A yes asks you to write the line.

**Screens.** Start, job, resume, waiting, the lines, scores, finished resume, lend a key. The key page uses the same rhythm: three plain facts, each agreed to on its own, before the key field appears. Cover letter and interview questions would follow the finished resume in the same one-at-a-time form. They are not in the prototype.

**Type.** Sofia Sans Extra Condensed at weight 820 for sentences, sized to fit the screen. The narrow cut lets a full resume bullet run at 38 px or more on a phone. Sofia Sans for the rest. Two variable files, 81 KB. SIL OFL 1.1.

**Colour.** Yellow `#FFCB2E`, blue `#A9BCFF`, pink `#FF9DBB`, ink `#1B1036`, white for lines you write. The Yours and Suggested switch, and reversed blocks on new words, repeat the meaning without colour.

## Motion

| What moves | When and why | How |
| --- | --- | --- |
| Kept words travel | Switching versions; proves most words are still yours | 460 ms, `(.77,0,.175,1)` |
| New words rise in, old ones fall out | Same moment | In 260 ms, 30 ms apart; out 180 ms |
| Blue field rises or drops | Same moment; the author changed | 460 ms, transform only |
| Next line arrives as yours, then changes | After a decision, so you always see your own first | Out 150 ms, in 300 ms, change after 750 ms |
| Bar on the waiting strip | The model is working; real seconds beside it | 1.4 s loop, linear |

Keyboard decisions skip the movement, so repeated presses stay instant.

**Reduced motion.** The suggested version shows at once with changed words marked and removed words listed. Colours switch without sliding, and the bar holds still.

**Riskiest part.** Losing the page. You judge a line without its neighbours, and can't see the layout until the end. Someone with ten edits may also feel marched through them. A "show me the page" button is the likely fix. The loud colour also needs testing with people who want a quieter tool.

**Cost: medium.** The current API already returns everything the line screen needs. Work: a small view switcher, the word-travel code (about 25 lines), text fitting, and storing yes or no answers so they can shape the suggestions. Asking before the suggestion call would help quality but adds a wait, so the prototype asks alongside it.
