# Features I would add, ranked

Cost is relative to this codebase. **Small** touches one screen or one stage. **Medium** adds a stage or a new view with tests. **Large** changes how documents are read or stored.

| | Feature | The problem it solves | Cost |
| --- | --- | --- | --- |
| 1 | **"Is this true of you?"** For each job term the resume lacks, ask yes or no. A no keeps it out and adds it to interview prep. A yes opens a box to write the line yourself. | Honest edits can't add a missing skill. On the sample resume, accepting every edit leaves the keyword score at 45. Only the person can close that gap, and today nothing asks them. | Medium |
| 2 | **Show what was thrown away.** List each rejected suggestion with its reason: added a skill, added a number, claimed more responsibility. | "We never invent" is only a promise until people see it working. The guard already knows the reason but returns just a count. | Small |
| 3 | **Where each new word came from.** Mark every added word as "from your resume", "from the job" or "just grammar". | People will have to defend each line in an interview, so they need to know which words aren't theirs. | Small to medium |
| 4 | **Before and after, side by side.** Show the original and the new file as pages before downloading, with changed lines marked. | "Formatting kept" has to be taken on trust until the file is open in Word. A longer line can push text onto a second page. | Large: pages must be rendered to images |
| 5 | **Pick up where you left off.** Save decisions in the browser after each one, with a clear "delete this" button. | A closed tab or dropped connection on a phone loses the work. Past checks are already kept in the browser, so this fits the current privacy promise. | Small |
| 6 | **Partial results when the pool is busy.** Always show the parts done by code, then say which model steps are waiting and when to retry, with the option to use your own key. | When keys reach their limits, people can't tell slow from broken. The pool already knows how many seconds until a key is ready. | Medium |
| 7 | **One resume, several jobs.** Reuse lines you have already accepted or written when you check the next job, and say so. | Applying to many jobs means repeating the same decisions. | Medium |
| 8 | **A receipt for key lenders.** Paste the removal token to see whether the key is active, resting or paused, and how many requests it has served. | Lenders get no sign that the key works, is safe or helps anyone. | Medium: needs a per-key counter, with no record of who used it |

**Fix this first.** While testing sample edits I found that the guard allows some quiet overstatement. It accepted "loyalty *promotions by* email" where the resume says "loyalty emails", because it checks skills, numbers, job responsibility and credentials but not changes of meaning. I left that edit out of the prototypes. Feature 3 would make cases like this visible.

**Left out on purpose:** an "accept all" button, a predicted chance of getting an interview, and a single overall score. Each would weaken control or claim something the tool can't know.
