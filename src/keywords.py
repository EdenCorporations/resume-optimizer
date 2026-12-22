"""Keyword extraction and coverage, without a model.

Terms come from a list of known skills plus tokens that look technical (such as
``CI/CD`` or ``OAuth2``). Each term matches its aliases and simple plurals.
"""

from __future__ import annotations

import re
from functools import lru_cache

# One skill per entry. Alternatives after "|" count as the same skill.
_SKILLS = """
python; java; javascript|js|ecmascript; typescript|ts; golang|go lang; rust; ruby; php; swift; kotlin; scala; c++; c#|csharp; matlab; perl; bash|shell scripting; powershell; sql; nosql; html|html5; css|css3; sass; graphql; rest|restful|rest api|rest apis; grpc; websockets|websocket; soap; json; xml
react|react.js|reactjs; next.js|nextjs; vue|vue.js|vuejs; angular|angularjs; svelte; node.js|nodejs|node; express|express.js; django; flask; fastapi; spring|spring boot; rails|ruby on rails; laravel; .net|dotnet|asp.net; jquery; tailwind|tailwind css; react native; flutter; ios; android
aws|amazon web services; azure|microsoft azure; gcp|google cloud|google cloud platform; lambda|aws lambda; ec2; s3; docker|containerization|containers; kubernetes|k8s; terraform; ansible; helm; jenkins; github actions; gitlab ci; ci/cd|cicd|continuous integration|continuous delivery|continuous deployment; git|version control; linux|unix; serverless; microservices|microservice; distributed systems; observability; monitoring; prometheus; grafana; datadog; splunk; nginx; infrastructure as code|iac; site reliability|sre; devops
postgresql|postgres; mysql; mongodb|mongo; redis; elasticsearch; dynamodb; cassandra; oracle; sql server|mssql; snowflake; bigquery; redshift; databricks; kafka|apache kafka; rabbitmq; spark|apache spark|pyspark; hadoop; airflow|apache airflow; dbt; etl|elt; data warehouse|data warehousing; data pipelines|data pipeline; data modeling|data modelling
machine learning|ml; deep learning; artificial intelligence|ai; natural language processing|nlp; computer vision; large language models|llm|llms; generative ai|genai; tensorflow; pytorch; scikit-learn|sklearn; pandas; numpy; statistics|statistical analysis; a/b testing|ab testing|split testing; experimentation; forecasting; predictive modeling|predictive modelling; data analysis|data analytics|data analyst; data visualization|data visualisation; tableau; power bi|powerbi; looker; excel|microsoft excel; r programming; sas; spss; google analytics|ga4; mlops
unit testing|unit tests; test automation|automated testing; selenium; cypress; playwright; jest; pytest; quality assurance|qa; tdd|test-driven development; performance testing; api design; system design; software architecture; object-oriented programming|oop; code review|code reviews; debugging; security; penetration testing; cybersecurity|cyber security|information security; oauth|oauth2; encryption; iam|identity and access management; soc 2|soc2; iso 27001; gdpr; hipaa; pci dss|pci
figma; sketch; adobe creative suite|creative suite|creative cloud; photoshop; illustrator; indesign; after effects; premiere pro; user research|ux research; wireframing|wireframes; prototyping|prototypes; design systems|design system; usability testing; accessibility|wcag; interaction design; visual design; typography; branding|brand identity; ux|user experience; ui|user interface; motion design
product management; product strategy; roadmap|roadmapping|roadmaps; user stories; backlog|backlog management; agile; scrum; kanban; jira; confluence; stakeholder management; project management; program management|programme management; change management; risk management; pmp; prince2; six sigma|lean six sigma; process improvement|continuous improvement; business analysis; requirements gathering; go-to-market|gtm; market research; competitive analysis; pricing; okrs|okr; kpis|kpi; budgeting|budget management; resource planning; vendor management|supplier management
seo|search engine optimization|search engine optimisation; sem|search engine marketing; ppc|pay-per-click; google ads|adwords; facebook ads|meta ads; content marketing; content strategy; copywriting; email marketing; social media|social media marketing; marketing automation; hubspot; marketo; salesforce; crm; mailchimp; lead generation; demand generation; conversion rate optimization|cro; brand management; public relations|pr; event management; influencer marketing; wordpress; shopify; e-commerce|ecommerce; analytics; customer acquisition; retention
sales; account management; business development; cold calling; negotiation; b2b; b2c; saas; pipeline management; quota; prospecting; customer success; customer service|customer support; onboarding; upselling; contract negotiation; territory management; zendesk; intercom; call center|call centre; point of sale|pos; merchandising; inventory management; retail
accounting; bookkeeping; accounts payable; accounts receivable; financial analysis; financial modeling|financial modelling; financial reporting; auditing|audit; tax; payroll; quickbooks; xero; sap; netsuite; gaap; ifrs; cpa; cfa; reconciliation|reconciliations; variance analysis; compliance; internal controls; cost analysis; underwriting; investment analysis; valuation; treasury; procurement
recruiting|recruitment|talent acquisition; employee relations; performance management; compensation; benefits administration; workday; hris; learning and development|l&d; training; employee engagement; diversity and inclusion|dei; labor law|labour law|employment law; coaching; mentoring; workforce planning
patient care; electronic health records|ehr|emr; clinical trials|clinical research; medication administration; triage; case management; infection control; care planning; phlebotomy; medical terminology; medical billing; epic; cerner; cpr; bls; acls; registered nurse|rn; pharmacology; public health
curriculum development|curriculum design; lesson planning; classroom management; instructional design; student assessment; special education; e-learning|elearning; tutoring; research; grant writing; academic writing; literature review
supply chain|supply chain management; logistics; warehouse management; lean manufacturing|lean; quality control; production planning; autocad; solidworks; revit; cad; bim; plc|plc programming; preventive maintenance; health and safety|occupational safety|osha; electrical systems; hvac; blueprint reading; construction management; robotics; embedded systems; iot|internet of things; mechanical design; facilities management
legal research; contract management; contract drafting; litigation; due diligence; regulatory affairs; intellectual property; policy analysis; paralegal
communication|communication skills; written communication; verbal communication; public speaking|presentation skills|presentations; leadership; team leadership; people management|line management; teamwork; collaboration; cross-functional|cross-functional teams|cross functional; problem solving|problem-solving; critical thinking; time management; attention to detail; organization|organisational skills|organizational skills; adaptability; decision making|decision-making; conflict resolution; multitasking; microsoft office|ms office; google workspace; report writing; data entry; scheduling; translation; technical writing; documentation
"""

_SOFT = {
    "communication", "leadership", "teamwork", "collaboration", "problem solving", "critical thinking",
    "time management", "attention to detail", "organization", "adaptability", "decision making",
    "multitasking", "documentation", "training", "research", "security", "sales", "scheduling",
}
_DISPLAY = {
    "aws": "AWS", "gcp": "GCP", "sql": "SQL", "nosql": "NoSQL", "html": "HTML", "css": "CSS", "ci/cd": "CI/CD",
    "javascript": "JavaScript", "typescript": "TypeScript", "postgresql": "PostgreSQL", "mysql": "MySQL",
    "mongodb": "MongoDB", "graphql": "GraphQL", "rest": "REST", "grpc": "gRPC", "seo": "SEO", "sem": "SEM",
    "ppc": "PPC", "crm": "CRM", "ux": "UX", "ui": "UI", "ios": "iOS", "php": "PHP", "etl": "ETL", "dbt": "dbt",
    "saas": "SaaS", "b2b": "B2B", "b2c": "B2C", "gaap": "GAAP", "ifrs": "IFRS", "gdpr": "GDPR", "hipaa": "HIPAA",
    "power bi": "Power BI", "fastapi": "FastAPI", "pytorch": "PyTorch", "tensorflow": "TensorFlow",
    "github actions": "GitHub Actions", "gitlab ci": "GitLab CI", "node.js": "Node.js", "next.js": "Next.js",
    "tdd": "TDD", "sap": "SAP", "hris": "HRIS", "cad": "CAD", "bim": "BIM", "plc": "PLC", "iot": "IoT", "json": "JSON",
    "xml": "XML", "iam": "IAM", "okrs": "OKRs", "kpis": "KPIs", "pmp": "PMP", "cpa": "CPA", "cfa": "CFA", "ec2": "EC2",
    "s3": "S3", "sre": "SRE", "mlops": "MLOps", "devops": "DevOps", "bigquery": "BigQuery", "dynamodb": "DynamoDB",
    "rabbitmq": "RabbitMQ", "e-commerce": "E-commerce", "oauth": "OAuth", "hvac": "HVAC", "soc 2": "SOC 2",
    "iso 27001": "ISO 27001", "pci dss": "PCI DSS", "autocad": "AutoCAD", "solidworks": "SolidWorks", ".net": ".NET",
    "hubspot": "HubSpot", "cpr": "CPR", "bls": "BLS", "acls": "ACLS", "sas": "SAS", "spss": "SPSS", "jquery": "jQuery",
    "a/b testing": "A/B testing", "pandas": "pandas", "scikit-learn": "scikit-learn", "wordpress": "WordPress", "quickbooks": "QuickBooks", "netsuite": "NetSuite", "numpy": "NumPy",
}
_NOT_TERMS = {
    "a", "i", "us", "usa", "uk", "eu", "ok", "etc", "eeo", "faq", "hr", "it", "id", "am", "pm", "est", "pst", "gmt",
    "ceo", "cto", "cfo", "coo", "vp", "llc", "inc", "ltd", "plc.", "usd", "gbp", "eur", "401k", "pto", "jd", "cv",
    "n/a", "and/or", "he/she", "his/her", "s/he", "w/o", "b.a", "b.s", "ba", "bs", "ma", "ms", "mba", "phd", "bsc",
    "msc", "asap", "rsvp", "nda", "covid", "lgbtq", "lgbtq+", "our", "we", "you", "the", "and", "or", "about",
    "24/7", "ii", "iii", "iv", "new", "not", "all", "to", "of", "in", "on", "for", "with", "must", "nice", "plus",
}
_TOKEN = re.compile(r"(?<![\w@/.])[A-Za-z][A-Za-z0-9]*(?:[+#]+|(?:[./&-][A-Za-z0-9]+)*)(?![\w@])")


@lru_cache(maxsize=1)
def _table() -> dict[str, tuple[str, ...]]:
    table = {}
    for entry in re.split(r"[;\n]", _SKILLS):
        names = tuple(name.strip() for name in entry.split("|") if name.strip())
        if names:
            table[names[0]] = names
    return table


@lru_cache(maxsize=4096)
def _pattern(phrase: str) -> re.Pattern:
    body = re.escape(phrase).replace(r"\ ", r"[\s-]+").replace(r"\-", r"[\s-]?")
    plural = "(?:e?s)?" if phrase[-1].isalpha() and len(phrase) > 3 else ""
    # Short names such as "R" or "go" collide with ordinary words, so stay strict.
    return re.compile(rf"(?<![\w+#.]){body}{plural}(?![\w+#])", re.I)


def _count(names: tuple[str, ...], text: str) -> int:
    return sum(len(_pattern(name).findall(text)) for name in names)


def _looks_technical(token: str) -> bool:
    if token.lower() in _NOT_TERMS or len(token) < 2:
        return False
    if any(char.isdigit() for char in token) and any(char.isalpha() for char in token):
        return len(token) <= 14 and not re.fullmatch(r"\d+[a-z]{1,2}", token, re.I)
    inner_capital = any(char.isupper() for char in token[1:])
    if token.isupper():
        return 2 <= len(token) <= 6
    return bool(re.search(r"[+#]", token)) or (inner_capital and token[0].isalpha() and "-" not in token and "/" not in token)


def find_terms(text: str) -> dict[str, tuple[str, ...]]:
    """Skill terms present in ``text``: canonical name -> all accepted names."""
    hits = [
        (match.start(), match.end(), name)
        for name, names in _table().items() for alias in names for match in _pattern(alias).finditer(text)
    ]
    # "Written communication" should not also count as "communication".
    outer = {
        name for start, end, name in hits
        if not any(s <= start and end <= e and e - s > end - start for s, e, _ in hits)
    }
    found = {name: names for name, names in _table().items() if name in outer}
    covered = [text[start:end].lower() for start, end, _ in hits]
    known = {alias for names in _table().values() for alias in names}
    # A line in capitals is a heading, not a list of acronyms.
    prose = "\n".join(line for line in text.split("\n") if not line.strip().isupper())
    for token in dict.fromkeys(_TOKEN.findall(prose)):
        lowered = token.lower()
        if lowered in known or lowered.rstrip("s") in known or not _looks_technical(token):
            continue
        if any(lowered in phrase for phrase in covered):
            continue
        found.setdefault(token, (token,))
    return found


def label(name: str) -> str:
    if name != name.lower():
        return name
    return _DISPLAY.get(name) or name[:1].upper() + name[1:]


def job_sentences(job: str) -> list[str]:
    """The job description as sentences, each an exact piece of it."""
    out = []
    for line in job.split("\n"):
        line = line.strip().lstrip("-*\u2022\u2013\u25cf\u25aa ").strip()
        out.extend(part.strip() for part in re.split(r"(?<=[.!?;])\s+(?=[A-Z])", line))
    return [part for part in out if 4 <= len(part) <= 260]


def coverage(resume: str, job_description: str, limit: int = 30) -> dict:
    """Matched and missing job terms, most important first."""
    sentences = job_sentences(job_description)
    wanted = find_terms(job_description)
    required = re.split(r"nice to have|preferred|bonus|desirable", job_description, maxsplit=1, flags=re.I)[0]
    rows = []
    for name, names in wanted.items():
        mentions = _count(names, job_description)
        weight = 1 if name in _SOFT else 2
        must = bool(_count(names, required))
        if must:
            weight += 1
        rows.append({
            "term": label(name),
            "mentions": mentions,
            "in_resume": _count(names, resume),
            "required": must,
            "quote": next((sentence for sentence in sentences if _count(names, sentence)), ""),
            "weight": weight,
            "position": min(m.start() for n in names if (m := _pattern(n).search(job_description))),
        })
    rows.sort(key=lambda row: (-row["weight"], -row["mentions"], row["position"]))
    rows = rows[:limit]
    total = sum(row["weight"] for row in rows)
    matched = sum(row["weight"] for row in rows if row["in_resume"])

    def public(row: dict) -> dict:
        return {key: row[key] for key in ("term", "mentions", "in_resume", "required", "quote")}

    return {
        "matched": [public(row) for row in rows if row["in_resume"]],
        "missing": [public(row) for row in rows if not row["in_resume"]],
        # Too few recognised terms to be a meaningful percentage.
        "score": round(100 * matched / total) if len(rows) >= 3 else None,
    }
