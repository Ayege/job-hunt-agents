"""Make every CV easy for HR applicant-tracking software (ATS: Workday, Greenhouse, Lever,
SmartRecruiters, Personio, Taleo...) to parse and rank. Plain Python, no AI:

  normalize_md()      standard section headings and "Title | Company | Location | Dates" role lines,
                      so older drafts match what the tailor now writes
  keyword_report()    the posting's skill keywords: which the CV shows, which the master CV supports
                      but the tailored CV is missing (fix these), and which are real gaps
  parse_check()       extract the text from the PDF the way an ATS does and confirm the name,
                      contact details, section headings and role lines survive
  write_ats_report()  ats.md in each application folder, plus a score for the tracker
  read_report()       the score and missing keywords back from ats.md (ats_score() for the score)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .cv_markdown import EMAIL
from .folder import find

HEADINGS = {   # anything on the left becomes the standard heading on the right
    r"summary|profile|professional summary|about( me)?": "Professional Summary",
    r"(core |key |technical )?skills|skills( and tools)?|competencies": "Skills",
    r"(work |professional )?experience|employment( history)?": "Work Experience",
    r"open source.*|projects.*|community.*|open-source.*|volunteering.*": "Projects and Open Source",
    r"certifications?|licen[cs]es( and certifications)?": "Certifications",
    r"education": "Education",
    r"languages?": "Languages",
    r"scope at a glance": "Scope at a Glance",
}

# Skill and tool vocabulary checked against postings. Lower-case; aliases map to one label.
VOCAB: dict[str, str] = {
    # cloud and platforms
    "aws": "AWS", "amazon web services": "AWS", "gcp": "GCP", "google cloud": "GCP", "azure": "Azure",
    "kubernetes": "Kubernetes", "k8s": "Kubernetes", "docker": "Docker", "containers": "containers",
    "openshift": "OpenShift", "helm": "Helm", "terraform": "Terraform", "pulumi": "Pulumi",
    "ansible": "Ansible", "infrastructure as code": "Infrastructure as Code", "iac": "Infrastructure as Code",
    "gitops": "GitOps", "argo cd": "Argo CD", "argocd": "Argo CD", "flux": "Flux",
    "ci/cd": "CI/CD", "github actions": "GitHub Actions", "gitlab ci": "GitLab CI", "jenkins": "Jenkins",
    "azure devops": "Azure DevOps", "linux": "Linux", "serverless": "serverless", "microservices": "microservices",
    "service mesh": "service mesh", "istio": "Istio", "envoy": "Envoy", "cilium": "Cilium",
    # security
    "cloud security": "cloud security", "cnapp": "CNAPP", "cspm": "CSPM", "cwpp": "CWPP",
    "prisma cloud": "Prisma Cloud", "cortex": "Cortex", "wiz": "Wiz", "zero trust": "zero trust",
    "iam": "IAM", "identity and access management": "IAM", "least privilege": "least privilege",
    "devsecops": "DevSecOps", "policy as code": "policy-as-code", "policy-as-code": "policy-as-code",
    "opa": "OPA", "kyverno": "Kyverno", "sast": "SAST", "dast": "DAST", "sca": "SCA",
    "vulnerability management": "vulnerability management", "threat modeling": "threat modelling",
    "threat modelling": "threat modelling", "penetration testing": "penetration testing",
    "incident response": "incident response", "siem": "SIEM", "soc": "SOC", "xdr": "XDR", "edr": "EDR",
    "owasp": "OWASP", "sonarqube": "SonarQube", "secrets management": "secrets management",
    "vault": "Vault", "pki": "PKI", "encryption": "encryption", "network security": "network security",
    "soc 2": "SOC 2", "soc2": "SOC 2", "iso 27001": "ISO 27001", "gdpr": "GDPR", "nis2": "NIS2",
    "compliance": "compliance", "risk assessment": "risk assessment", "posture management": "posture management",
    "supply chain security": "supply-chain security", "sbom": "SBOM", "container security": "container security",
    "runtime protection": "runtime protection", "segmentation": "segmentation",
    # reliability and observability
    "sre": "SRE", "site reliability": "SRE", "observability": "observability", "monitoring": "monitoring",
    "prometheus": "Prometheus", "grafana": "Grafana", "opentelemetry": "OpenTelemetry", "slo": "SLO",
    "on-call": "on-call", "on call": "on-call", "high availability": "high availability",
    # languages and frameworks
    "python": "Python", "golang": "Go", " go ": "Go", "rust": "Rust", "java": "Java", "c#": "C#",
    ".net": ".NET", "node.js": "Node.js", "typescript": "TypeScript", "javascript": "JavaScript",
    "react": "React", "bash": "Bash", "powershell": "PowerShell", "grpc": "gRPC", "graphql": "GraphQL",
    "rest api": "REST APIs", "rest apis": "REST APIs", "sql": "SQL",
    # data
    "postgresql": "PostgreSQL", "postgres": "PostgreSQL", "redis": "Redis", "mysql": "MySQL",
    "mongodb": "MongoDB", "kafka": "Kafka", "elasticsearch": "Elasticsearch", "clickhouse": "ClickHouse",
    "spark": "Spark", "databricks": "Databricks", "snowflake": "Snowflake",
    # AI
    "llm": "LLM", "large language model": "LLM", "generative ai": "generative AI", "genai": "generative AI",
    "rag": "RAG", "retrieval-augmented": "RAG", "agentic": "agentic AI", "ai agents": "agentic AI",
    "machine learning": "machine learning", "mlops": "MLOps", "vertex ai": "Vertex AI",
    "azure openai": "Azure OpenAI", "langchain": "LangChain", "prompt injection": "prompt injection",
    "ai security": "AI security", "ai governance": "AI governance",
    # ways of working
    "agile": "Agile", "scrum": "Scrum", "stakeholder": "stakeholder management", "mentoring": "mentoring",
    "architecture": "architecture", "solution design": "solution design", "automation": "automation",
}


@dataclass
class KeywordReport:
    in_posting: list[str] = field(default_factory=list)
    matched: list[str] = field(default_factory=list)          # in posting and in the tailored CV
    missing_supported: list[str] = field(default_factory=list)  # in posting and master CV, not tailored: fix
    gaps: list[str] = field(default_factory=list)             # in posting, not in master CV: honest gaps

    @property
    def score(self) -> int:
        supported = len(self.matched) + len(self.missing_supported)
        return round(100 * len(self.matched) / supported) if supported else 100


def _terms(text: str) -> set[str]:
    """Whole-term matches only ("sca" must not match "scale")."""
    low = f" {text.lower()} "
    return {label for alias, label in VOCAB.items()
            if re.search(rf"(?<![a-z0-9]){re.escape(alias.strip())}(?![a-z0-9])", low)}


def keyword_report(cv_text: str, posting_text: str, master_cv: str) -> KeywordReport:
    posting, cv, master = _terms(posting_text), _terms(cv_text), _terms(master_cv)
    return KeywordReport(
        in_posting=sorted(posting),
        matched=sorted(posting & cv),
        missing_supported=sorted((posting & master) - cv),
        gaps=sorted(posting - master - cv),
    )


# ---------------------------------------------------------------- normalise older drafts

_DATES = re.compile(r"(\d{2}/\d{4})\s*[–-]\s*(\d{2}/\d{4}|present)", re.I)


def employers(master_cv: str) -> list[str]:
    """Company names from the master CV's role headings ("### Company — Title ..." or the
    normalised "### Title | Company | ...")."""
    names = []
    for line in master_cv.splitlines():
        if not line.startswith("### "):
            continue
        body = line[4:]
        if "|" in body:
            parts = [p.strip() for p in body.split("|")]
            if len(parts) > 1:
                names.append(parts[1])
        elif "—" in body:
            names.append(body.split("—")[0].strip())
    return [n for n in names if n]


def _role_line(line: str, known: list[str]) -> str | None:
    """'### Company — Title (Location) · 01/2026–present' or '### Title, Company (...) · ...' ->
    '### Title | Company | Location | 01/2026 – Present'. None if the line isn't a role heading."""
    body = re.sub(r"^###\s+(concurrent:\s*)?", "", line, flags=re.I).strip()
    if "|" in body:
        return None                                   # already normalised
    d = _DATES.search(body)
    if not d:
        return None
    end = "Present" if d.group(2).lower() == "present" else d.group(2)
    dates = f"{d.group(1)} – {end}"
    head = body[:d.start()].rstrip(" ·,–-")
    loc = ""
    m = re.search(r"\(([^)]*)\)\s*$", head)
    if m:
        loc, head = m.group(1).strip(), head[:m.start()].strip()
    company = next((k for k in sorted(known, key=len, reverse=True) if k and k.lower() in head.lower()), None)
    if company:
        title = re.sub(re.escape(company), "", head, flags=re.I).strip(" ,—–-")
    else:
        parts = re.split(r"\s+[—–]\s+|,\s+", head, maxsplit=1)
        company, title = (parts[0], parts[1]) if len(parts) == 2 else ("", head)
    parts = [title or company, company] + ([loc] if loc else []) + [dates]
    return "### " + " | ".join(p for p in parts if p)


def normalize_md(md: str, master_cv: str = "") -> str:
    known = employers(master_cv) if master_cv else []
    contact = next((ln for ln in master_cv.splitlines() if "@" in ln and "|" in ln), "") if master_cv else ""
    out = [_normalize_line(line, known, contact) for line in md.splitlines()]
    return "\n".join(out) + ("\n" if md.endswith("\n") else "")


def _normalize_line(line: str, known: list[str], master_contact: str) -> str:
    """Standard section heading, normalised role line, or a contact line aligned with the master CV."""
    m = re.match(r"^##\s+(.+?)\s*$", line)
    if m and not line.startswith("###"):
        name = m.group(1).strip().lower()
        return next((f"## {std}" for pat, std in HEADINGS.items() if re.fullmatch(pat, name)), line)
    if line.startswith("### "):
        return _role_line(line, known) or line
    if line.startswith(("-", "*", "#")):
        return line
    if master_contact and "@" in line and not re.search(r"\+\d", line):
        line = master_contact                         # older drafts lacked the phone: use the master's line
    line = line.replace(" · ", " | ")               # contact and location lines
    city = master_contact.split("|")[0].strip() if master_contact else ""
    if city and line != master_contact and line.startswith(city + " |"):
        line = line[len(city) + 2:].strip()           # city is already on the contact line
    return line


# ---------------------------------------------------------------- what an ATS actually reads

def extract_pdf_text(pdf: Path) -> str:
    from pypdf import PdfReader
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(pdf)).pages)


def parse_check(pdf: Path, master_cv: str) -> list[tuple[str, bool]]:
    text = extract_pdf_text(pdf)
    low = text.lower()
    email = EMAIL.search(master_cv)
    phone = re.search(r"\+\d[\d\s-]{7,}\d", master_cv)
    name = master_cv.strip().splitlines()[0].lstrip("# ").strip()
    return [
        ("Name is readable", name.lower() in low),
        ("Email is readable", email is not None and email.group(0).lower() in low),
        ("Phone is readable", phone is not None and re.sub(r"\D", "", phone.group(0)) in re.sub(r"\D", "", text)),
        ("Section 'Work Experience' found", "work experience" in low),
        ("Section 'Skills' found", "skills" in low),
        ("Section 'Education' found", "education" in low),
        ("Role lines carry MM/YYYY – MM/YYYY dates",
         bool(re.search(r"\d{2}/\d{4}\s*[–-]\s*(\d{2}/\d{4}|present|current)", text, re.I))),
        ("No unreadable characters", "�" not in text),
    ]


def write_ats_report(folder: Path, posting_text: str, master_cv: str) -> int | None:
    """Writes ats.md next to the CV and returns the keyword score (0-100), or None without a CV."""
    cv_md = folder / "cv.md"
    if not cv_md.exists():
        return None
    rep = keyword_report(cv_md.read_text(), posting_text, master_cv)
    pdf = find(folder, "cv_pdf")
    checks = parse_check(pdf, master_cv) if pdf else []
    lines = ["# ATS check", "",
             f"**Keyword score: {rep.score}%** of the posting's skill keywords that your master CV supports "
             f"appear in this CV ({len(rep.matched)} of {len(rep.matched) + len(rep.missing_supported)}).", ""]
    if rep.missing_supported:
        lines += ["## Add these (you have them, the posting asks for them)", "",
                  ", ".join(rep.missing_supported), ""]
    lines += ["## Matched", "", ", ".join(rep.matched) or "_none_", "",
              "## Real gaps (in the posting, not on your CV — don't add them)", "",
              ", ".join(rep.gaps) or "_none_", ""]
    if checks:
        lines += ["## Parse check (text extracted from the PDF, as an ATS reads it)", ""]
        lines += [f"- {'✅' if ok else '❌'} {label}" for label, ok in checks]
    (folder / "ats.md").write_text("\n".join(lines) + "\n")
    return rep.score


def read_report(folder: Path) -> tuple[int | None, str]:
    """(keyword score, supported keywords missing from the CV) from the folder's ats.md."""
    f = folder / "ats.md"
    if not f.exists():
        return None, ""
    text = f.read_text()
    score = re.search(r"Keyword score: (\d+)%", text)
    missing = re.search(r"## Add these[^\n]*\n\n(.+)\n", text)
    return (int(score.group(1)) if score else None), (missing.group(1) if missing else "")


def ats_score(folder: Path) -> int | None:
    return read_report(folder)[0]
