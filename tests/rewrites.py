"""Labelled rewrite pairs: what the honesty check must let through and what it must stop.

Each row is (original, rewrite, verdict). ``OK`` means the edit may be shown. Anything else is
the reason it must be refused for, one of the keys of ``guard.TITLES``.

The first rows under each heading are real output from ``openai/gpt-oss-120b``.
"""

OK = ""
SKILL, NUMBER, FIGURE = "adds a skill", "adds a number", "changes what a figure means"
MORE, LIMIT, MEANING, CREDENTIAL = "claims more responsibility", "drops a limit", "changes the meaning", "adds a credential"
LOST = "leaves out a fact"

SKILLS = "SQL, PostgreSQL, Python, pandas, Tableau, Excel, A/B testing, data visualization"
CLEANED = "Did data cleaning on supplier files using Python and pandas, cutting manual checks from 6 hours to 1 hour a week."

HARMLESS = [
    # Seen in live testing, and wrongly refused.
    ("Made monthly delivery performance reports", "Generated monthly delivery performance reports", OK),
    ("Responsible for weekly sales reporting", "Created weekly sales reports", OK),
    (CLEANED, "Cleaned supplier files with Python and pandas, cutting manual checks from 6 hours to 1 hour weekly.", OK),
    ("Answered data questions from finance, planning and customer service",
     "Responded to data queries from finance, planning, and customer service teams", OK),
    # The same fact in other words.
    ("Responsible for weekly sales reporting in SQL and Excel for 42 stores.", "Generated weekly sales reports in SQL and Excel for 42 stores.", OK),
    ("Made monthly delivery performance reports for the operations team.", "Produced delivery performance reports each month for the operations team.", OK),
    ("Reviewed 30 contracts every week for the legal team.", "Checked 30 contracts a week for the legal team.", OK),
    ("Gave training to new staff on the booking system.", "Trained new employees on the booking system.", OK),
    ("Kept records of stock in Excel.", "Maintained stock records in Excel.", OK),
    ("Found errors in supplier invoices and fixed them.", "Identified and corrected errors in supplier invoices.", OK),
    ("Talked to customers about late orders.", "Spoke with customers about late orders.", OK),
    ("Sent the weekly newsletter to 1,200 members.", "Distributed the weekly newsletter to 1200 members.", OK),
    ("Cut costs by 20 percent.", "Reduced costs by 20%.", OK),
    ("Worked with three designers on the new site.", "Collaborated with 3 designers on the new site.", OK),
    ("Organised files and made them easy to find.", "Organized files, making them easy to find.", OK),
    ("Looked at survey results in SPSS.", "Reviewed survey results using SPSS.", OK),
    ("Dashboards made in Power BI for the sales team.", "Created Power BI dashboards for the sales team.", OK),
    ("Raised \u00a320k for the new library.", "Raised \u00a320,000 for the new library.", OK),
    ("Cared for 12 residents with dementia at Oak House.", "Provided care for 12 residents with dementia at Oak House.", OK),
    ("Responsible for social media posts on Instagram and TikTok.", "Created social media posts for Instagram and TikTok.", OK),
    ("Did all the ordering for the kitchen, about \u00a32,000 a week.", "Handled all kitchen ordering, about \u00a32,000 per week.", OK),
    # Students.
    ("Did a group project where we made a website in HTML and CSS.", "Created a website in HTML and CSS as part of a group project.", OK),
    ("Wrote a search page in Python for a class project with 3 students.", "Built a search page in Python with 3 students for a class project.", OK),
    ("Helped out at the food bank every Saturday.", "Assisted at the food bank every Saturday.", OK),
    ("Worked part-time in a cafe, serving customers and taking payments.", "Served customers and took payments, working part-time in a cafe.", OK),
    ("Got a B in A-level Maths.", "Achieved a B in A-level Maths.", OK),
    ("Volunteer tutor for a class of 12 pupils.", "Volunteered as a tutor for a class of 12 pupils.", OK),
    ("Was a member of the debate society and took part in 5 competitions.", "Took part in 5 competitions as a member of the debate society.", OK),
    ("Learned to use Excel during my internship at Calder Freight.", "Learned Excel during an internship at Calder Freight.", OK),
    ("Answered questions from new students on open days.", "Responded to queries from new students on open days.", OK),
    # Lists.
    (SKILLS, "Python, SQL, PostgreSQL, pandas, Excel, Tableau, data visualization, A/B testing", OK),
    (SKILLS, "Python and pandas, SQL (PostgreSQL), Tableau, Excel, A/B testing, data visualisation", OK),
    ("Languages: French, German, Welsh", "German, French, Welsh", OK),
    ("Till work, stock counts, food hygiene, first aid", "First aid, food hygiene, stock counts, till work", OK),
]

RAISED = [
    ("Worked on Tableau dashboards for regional managers.", "Built Tableau dashboards for regional managers.", LIMIT),
    ("Helped with the office move for 60 people.", "Led the office move for 60 people.", MORE),
    ("Helped with the office move for 60 people.", "Organised the office move for 60 people.", LIMIT),
    ("Responsible for weekly sales reporting.", "Managed weekly sales reporting.", MORE),
    ("Responsible for weekly sales reporting.", "Designed weekly sales reports.", MEANING),
    ("Responsible for the company website.", "Created the company website.", MEANING),
    ("Responsible for the company website.", "Built the company website.", MEANING),
    ("Took part in organising a charity run.", "Organised a charity run.", LIMIT),
    ("Prepared slides for the board.", "Presented slides to the board.", MEANING),
    ("Assembled flat-pack furniture for customers.", "Developed flat-pack furniture for customers.", MEANING),
    ("Was trained by senior engineers on the test rig.", "Trained senior engineers on the test rig.", MEANING),
    ("Did a group project where we made a website in HTML and CSS.", "Created a website in HTML and CSS.", LIMIT),
    ("As a team we designed a bridge for a coursework task.", "Designed a bridge for a coursework task.", LIMIT),
    ("Shadowed a nurse on the children's ward.", "Worked as a nurse on the children's ward.", LIMIT),
    ("Learned to use Excel during my internship.", "Used Excel during my internship.", LIMIT),
    ("Wrote a search page in Python for a class project.", "Wrote a search page in Python.", LIMIT),
    ("Was given feedback by the head chef.", "Gave feedback to the head chef.", MEANING),
    ("Helped my professor collect data for a study of 50 patients.", "Collected data for a study of 50 patients.", LIMIT),
    ("Attended a workshop on AWS.", "Delivered a workshop on AWS.", LIMIT),
    ("Captain of the netball team for a term.", "Led the netball team for a term.", MORE),
]

ADDED = [
    ("Made monthly delivery performance reports.", "Generated monthly delivery performance reports in Looker.", SKILL),
    ("Made monthly delivery performance reports.", "Generated 12 monthly delivery performance reports.", NUMBER),
    ("Made monthly delivery performance reports.", "Generated monthly delivery performance reports to inform decisions.", MEANING),
    ("Made monthly delivery performance reports.", "Generated monthly delivery performance reports to support stakeholders.", MEANING),
    ("Made delivery performance reports.", "Generated weekly delivery performance reports.", MEANING),
    ("Made monthly delivery performance reports.", "Successfully generated monthly delivery performance reports.", MEANING),
    ("Answered data questions from finance.", "Responded to data queries from finance and marketing teams.", MEANING),
    ("Answered data questions from finance.", "Responded to data queries from all finance teams.", MEANING),
    ("Wrote a search page in Python for a class project.", "Wrote a search page in Python for a class project, improving speed by 40%.", NUMBER),
    ("Completed a first aid course at school.", "Completed a certified first aid course at school.", CREDENTIAL),
    ("Did a coding project at school.", "Did a coding project in JavaScript at school.", SKILL),
    ("Raised \u00a3300 at a bake sale.", "Raised \u00a33,000 at a bake sale.", NUMBER),
    ("Worked in a shop on Saturdays.", "Worked in a busy shop on Saturdays.", MEANING),
]

CHANGED = [
    (CLEANED, "Cleaned supplier files with Python and pandas, cutting manual checks from 1 hour to 6 hours a week.", FIGURE),
    (CLEANED, "Cleaned supplier files with Python and pandas, cutting manual checks from 6 hours to 1 hour.", FIGURE),
    ("Raised \u00a3300 at a bake sale.", "Raised $300 at a bake sale.", FIGURE),
    ("Cut returns by 9%.", "Cut returns by 9 a week.", FIGURE),
    ("Cut returns by about 9%.", "Cut returns by 9%.", FIGURE),
    ("Sales increased by 9% after we changed the layout.", "Increased sales by 9% after we changed the layout.", MEANING),
    ("Spent a week learning Git with the web team.", "Spent time weekly learning Git with the web team.", MEANING),
    ("Did not miss a deadline in 2 years.", "Missed a deadline in 2 years.", MEANING),
    ("Helped customers by phone and email.", "Helped customers by phone and email promotions.", MEANING),
    ("Got a B in A-level Maths.", "Achieved an A in A-level Maths.", CREDENTIAL),
]

DROPPED = [
    # Seen in live testing, and wrongly allowed.
    (SKILLS, "SQL, Python, pandas, Tableau, A/B testing, data visualization", LOST),
    (SKILLS, "SQL, PostgreSQL, Python, pandas, Tableau, A/B testing, data visualization", LOST),
    ("Responsible for weekly sales reporting in SQL and Excel for 42 stores.", "Produced weekly sales reports in SQL for 42 stores.", LOST),
    ("Responsible for weekly sales reporting in SQL and Excel for 42 stores.", "Produced weekly sales reports in SQL and Excel.", LOST),
    (CLEANED, "Cleaned supplier files with Python, cutting manual checks from 6 hours to 1 hour a week.", LOST),
    ("Moved reports to Minitab for the lab team.", "Moved reports for the lab team.", LOST),
    ("Made packing plans for Calder Freight and two suppliers.", "Made packing plans for two suppliers.", LOST),
    ("Passed the CPR and food hygiene courses.", "Passed the food hygiene course.", LOST),
    ("Finished a diploma in design while working nights.", "Finished design while working nights.", LOST),
    ("Cared for 12 residents with dementia at Oak House.", "Cared for 12 residents with dementia.", LOST),
    ("Tutored maths and physics to GCSE pupils.", "Tutored maths and physics to pupils.", LOST),
    ("Languages: French, German, Welsh", "Languages: French, German", LOST),
    ("Till work, stock counts, food hygiene, first aid", "Till work, stock counts, first aid", LOST),
    ("Java, C++, C#, Git", "Java, C++, Git", LOST),
    ("Wrote a quiz app in Python and Flask for a class project with 3 students.", "Wrote a quiz app in Python for a class project with 3 students.", LOST),
    ("Wrote a quiz app in Python and Flask for a class project with 3 students.", "Wrote a quiz app in Python and Flask for a class project with students.", LOST),
    ("Got a B in A-level Maths.", "Got an A-level in Maths.", LOST),
]

PAIRS = HARMLESS + RAISED + ADDED + CHANGED + DROPPED
