"""What to learn next: the skills and certifications that keep coming up as gaps across the
roles you match. Plain Python over data the agents already produced (no extra AI cost):

  skills          the fit scorer's "gaps" for every scored job, grouped into named themes and
                  counted once per job
  certifications  certs named in the postings themselves (and in the gaps) that are not on your CV

Only roles where you are a plausible candidate (fit >= MIN_FIT) count, so a wrong-field job
doesn't push its niche requirements up your list. Visa, location and language gaps are counted
separately: they are logistics, not something a course fixes.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field

from ..infra import db, paths
from ..infra.config import Settings

MIN_FIT = 45

# theme -> (regex over a gap sentence, how to close it). Order matters only for display ties.
SKILL_THEMES: dict[str, tuple[str, str]] = {
    "On-call and incident response ownership": (
        r"on-?call|incident[- ]response|incident ownership|post-?incident|postmortem|escalation|"
        r"led an incident|incident command|\bsev\b",
        "Run or shadow an on-call rotation; write up one incident you handled end to end (STAR) for interviews."),
    "SOC 2 / ISO 27001 audits and compliance programmes": (
        r"soc ?2|iso ?27001|audit|compliance programme|compliance program|assurance|gdpr|nis2|dora|pci",
        "ISO/IEC 27001 Lead Implementer, or document compliance work you already do."),
    "SLOs, SLIs, error budgets and observability design": (
        r"\bslo|\bsli|error budget|observability|opentelemetry|tracing|monitoring stack|reliability engineering",
        "Define SLOs for one service you run and write it up."),
    "Deep Kubernetes platform operations (internals, multi-cluster, operators)": (
        r"kubernetes (?:internals|operators?|controllers?|scheduling|at scale|platform)|multi-cluster|"
        r"node pools?|autoscal|cluster api|crds?|helm charts? at|deep kubernetes|production kubernetes|"
        r"kubernetes (?:administration|operations)",
        "CKA, then CKS."),
    "Software supply-chain security (SBOM, signing, SLSA)": (
        r"supply[- ]chain|sbom|sigstore|cosign|slsa|provenance|image signing|artifact signing",
        "Add Sigstore/cosign signing and an SBOM to one of your repos' CI; CKS covers supply-chain security."),
    "Threat modelling, pen-testing and vulnerability management": (
        r"threat model|penetration|pen[- ]?test|red team|vulnerability management|bug bounty|appsec|"
        r"application security|secure code review|sast|dast",
        "Threat-model one system publicly (STRIDE); an offensive certification only if you want offensive roles."),
    "SOC, detection engineering and SIEM": (
        r"\bsoc\b(?! ?2)|detection engineering|detection rules|siem|splunk|sentinel|threat hunting|forensic|edr\b",
        "Build a small detection-as-code project (Sigma rules) to show hands-on work."),
    "Identity and access management depth (Okta, Entra ID, IAM at scale)": (
        r"\biam\b|identity (?:and access|provider|governance)|okta|entra|azure ad|active directory|sso|saml|"
        r"oauth|oidc|privileged access|pam\b",
        "Document the identity-control reviews you run; consider SC-300 (Entra ID) or Okta certification."),
    "Azure security depth": (
        r"azure (?:security|policy|defender|sentinel|landing zone)|defender for cloud|key vault|entra id|az-?500|az-?104",
        "AZ-500 (Azure Security Engineer)."),
    "AWS production depth": (
        r"aws (?:production|operations|security|networking|depth|at scale)|production aws|hands-on aws|"
        r"aws (?:organizations|guardduty|security hub|iam)",
        "AWS Certified Security - Specialty."),
    "Terraform / IaC at scale and platform tooling": (
        r"terraform (?:modules|at scale|enterprise)|pulumi|crossplane|terragrunt|gitops|argo ?cd|flux|"
        r"infrastructure as code at|iac at scale",
        "HashiCorp Terraform Associate; publish a reusable module."),
    "Networking depth (service mesh, VPC design, CDN)": (
        r"istio|linkerd|service mesh|bgp|vpc design|network security|firewall|cdn|dns|tcp/ip|load balanc",
        "A small Istio or Cilium service-mesh lab would close it."),
    "Python / Go production engineering depth": (
        r"python (?:production|development|depth)|production python|professional python|years of python|"
        r"python appears only|production go|professional go|go service|golang (?:production|service)",
        "Ship one production-grade Python or Go service (tests, CI, packaging) and link it from your CV."),
    "Java / TypeScript / other language stacks": (
        r"\bjava\b|typescript|kotlin|scala|ruby|\bc\+\+|rust (?:production|service)|\.net core",
        "Only worth closing for a specific target employer."),
    "LLM evaluation, MLOps and AI platform operations": (
        r"\bevals?\b|evaluation|mlops|ml platform|model serving|fine-?tun|inference|vector (?:database|search)|"
        r"langchain|llamaindex|mlflow|kubeflow|gpu|ray\b|prompt caching",
        "Add an eval suite to an LLM app you built and write up the results."),
    "AI security and governance (model risk, AI policy)": (
        r"ai (?:security|governance|risk|policy)|model risk|prompt injection|owasp (?:llm|top 10 for llm)|"
        r"responsible ai|ai act|red[- ]teaming (?:llm|models)",
        "Write up prompt-injection and data-exfiltration controls for your agentic apps (OWASP Top 10 for LLMs)."),
    "People leadership (managing engineers, hiring)": (
        r"people management|managing (?:a )?team|direct reports|line management|hiring|headcount|"
        r"performance reviews|led (?:a|an) (?:sre|engineering|security) team|leading (?:two )?teams",
        "Highlight team size and hiring you have done, if accurate."),
    "Seniority / years of experience": (
        r"\d+\+? years|years of (?:professional|production|hands-on|experience)|seniority|staff[- ]level|"
        r"principal[- ]level|too junior|borderline",
        "Lead with scope and outcomes rather than years; target Senior (not Staff/Principal) titles."),
    "Customer-facing / pre-sales / consulting delivery": (
        r"pre-?sales|customer-facing|client-facing|solutions? engineering|sales engineer|enterprise customers|"
        r"partner enablement|technical account|quota|deal cycles?",
        "Make client workshops, scoping sessions and speaking explicit on the CV."),
    "Databases and data platforms": (
        r"postgres|mysql|clickhouse|kafka|spark|databricks|snowflake|elasticsearch|data platform|redis cluster",
        "Only for data-platform roles: pick one engine your target employers use."),
}

LOGISTICS = {
    "Visa sponsorship not stated or excluded": r"visa|sponsor|right to work|work permit",
    "On-site / office requirement": r"on-?site|in-?office|office days|days (?:a|per) week in|must be based|"
                                    r"not remote|travel \d+",
    "Local language required": r"(?:german|dutch|swedish|danish|norwegian|finnish)(?: language| at| is| fluency|"
                               r" required| c1| b2|\))|fluent (?:german|dutch|swedish|danish|norwegian|finnish)",
}

# Certifications we look for in postings. Value: regex. The candidate's own certs are skipped.
CERTS: dict[str, str] = {
    "CISSP": r"\bcissp\b",
    "CCSP": r"\bccsp\b",
    "CISM": r"\bcism\b",
    "CISA": r"\bcisa\b(?! act)",
    "CompTIA Security+": r"security\+",
    "OSCP": r"\boscp\b",
    "GIAC (GCIH/GCIA/GPEN/GCSA)": r"\bgiac\b|\bgcih\b|\bgcia\b|\bgpen\b|\bgcsa\b|\bgcld\b",
    "CKA (Certified Kubernetes Administrator)": r"\bcka\b|certified kubernetes administrator",
    "CKS (Certified Kubernetes Security Specialist)": r"\bcks\b|kubernetes security specialist",
    "CKAD": r"\bckad\b",
    "AWS Certified Security - Specialty": r"aws (?:certified )?security[- ]specialty|security specialty",
    "AWS Solutions Architect (Associate/Professional)": r"aws (?:certified )?solutions architect|saa-c0|sap-c0",
    "AWS DevOps Engineer - Professional": r"aws (?:certified )?devops engineer",
    "Azure AZ-500 (Security Engineer)": r"az-?500|azure security engineer",
    "Azure AZ-104 (Administrator)": r"az-?104|azure administrator",
    "Azure AZ-305 (Solutions Architect)": r"az-?305|azure solutions architect",
    "Microsoft SC-100 (Cybersecurity Architect)": r"sc-?100|cybersecurity architect expert",
    "Google Professional Cloud Security Engineer": r"professional cloud security engineer|gcp security engineer",
    "HashiCorp Terraform Associate": r"terraform associate|hashicorp certified",
    "ISO/IEC 27001 Lead Implementer/Auditor": r"27001 lead|lead implementer|lead auditor",
    "TOGAF": r"\btogaf\b",
    "SABSA": r"\bsabsa\b",
    "ITIL": r"\bitil\b",
    "CEH": r"\bceh\b|certified ethical hacker",
    "Red Hat (RHCSA/RHCE)": r"\brhcsa\b|\brhce\b",
}
@dataclass
class Gap:
    name: str
    jobs: int
    share: float
    how: str
    examples: list[str] = field(default_factory=list)


@dataclass
class GapReport:
    roles: int
    skills: list[Gap]
    certs: list[Gap]
    logistics: list[Gap]
    min_fit: int = 45


def analyse(settings: Settings, min_fit: int | None = None) -> GapReport:
    """Skill and certification gaps across roles scored at or above min_fit."""
    min_fit = min_fit if min_fit is not None else settings.hunt["thresholds"]["gap_min_fit"]
    conn = db.connect(settings.db_path)
    rows = conn.execute(
        "SELECT id, title, company, description, fit_score, fit_gaps FROM jobs "
        "WHERE fit_score >= ? AND fit_gaps IS NOT NULL", (min_fit,)).fetchall()
    n = len(rows) or 1
    cv = settings.cv_text.lower()

    skill_hits: dict[str, list] = defaultdict(list)
    logi_hits: dict[str, list] = defaultdict(list)
    cert_hits: dict[str, list] = defaultdict(list)
    for r in rows:
        gaps = " || ".join(json.loads(r["fit_gaps"] or "[]")).lower()
        label = f"{r['title']} — {r['company']} (fit {r['fit_score']})"
        for theme, (pat, _) in SKILL_THEMES.items():
            if re.search(pat, gaps):
                skill_hits[theme].append(label)
        for name, pat in LOGISTICS.items():
            if re.search(pat, gaps):
                logi_hits[name].append(label)
        text = f"{gaps} {(r['description'] or '').lower()}"
        for cert, pat in CERTS.items():
            if re.search(pat, text) and not re.search(pat, cv):
                cert_hits[cert].append(label)

    def build(hits, how_of) -> list[Gap]:
        out = [Gap(k, len(v), len(v) / n, how_of(k), v[:3]) for k, v in hits.items()]
        return sorted(out, key=lambda g: -g.jobs)

    return GapReport(
        roles=len(rows),
        skills=build(skill_hits, lambda k: SKILL_THEMES[k][1]),
        certs=build(cert_hits, lambda k: ""),
        logistics=build(logi_hits, lambda k: ""),
        min_fit=min_fit,
    )


def to_markdown(rep: GapReport, top: int = 15) -> str:
    lines = ["# Skill and certification gaps", "",
             f"Across **{rep.roles}** roles where you scored fit ≥ {rep.min_fit}. A gap counts once per role.", "",
             "## Skills that come up most", "",
             "| # | Gap | Roles | Share | How to close it |", "|---|---|---|---|---|"]
    for i, g in enumerate(rep.skills[:top], 1):
        lines.append(f"| {i} | {g.name} | {g.jobs} | {g.share:.0%} | {g.how} |")
    lines += ["", "## Certifications postings ask for that you don't hold", ""]
    if rep.certs:
        lines += ["| Certification | Roles mentioning it | Share |", "|---|---|---|"]
        lines += [f"| {g.name} | {g.jobs} | {g.share:.0%} |" for g in rep.certs[:top]]
    else:
        lines.append("_None of the matched postings name a certification you lack._")
    lines += ["", "## Not skills: logistics that blocked roles", "",
              "| Blocker | Roles |", "|---|---|"]
    lines += [f"| {g.name} | {g.jobs} |" for g in rep.logistics]
    lines += ["", "## Examples", ""]
    for g in rep.skills[:6]:
        lines.append(f"**{g.name}**")
        lines += [f"- {e}" for e in g.examples]
        lines.append("")
    return "\n".join(lines) + "\n"


def write(settings: Settings) -> tuple:
    rep = analyse(settings)
    path = settings.output_dir / "skill_gaps.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_markdown(rep))
    return path, rep


# ---------------------------------------------------------------- one report per improvable blocker

# Hand-written plans: what you already have (from data/cv.md) and what to do. Keep them honest:
# "evidence" lists only things on the master CV.
def _plan(steps: list[str], time: str) -> dict:
    return {"evidence": [], "steps": steps, "time": time}


# Generic plans: no personal details. Put your own evidence and tailored steps in
# config/gap_plans.yaml (git-ignored); it overrides these per theme.
PLANS: dict[str, dict] = {
    "Seniority / years of experience": _plan([
        "Target the seniority your CV dates support; filter higher titles with search.exclude_title_words.",
        "Lead the CV with scope (clients, environments, teams, budgets) rather than years.",
        "In letters, name one decision you owned end to end and its outcome.",
        "Make sure scoring.priorities states years computed from your CV dates."], "1-2 hours"),
    "On-call and incident response ownership": _plan([
        "Write one real incident story in STAR form (detection, triage, fix, follow-up).",
        "Join or shadow an on-call or escalation rotation, then add it to the CV.",
        "Run a game day on a personal cluster and publish the postmortem.",
        "Learn the vocabulary: severity levels, incident commander, blameless postmortems."], "2-4 weeks"),
    "LLM evaluation, MLOps and AI platform operations": _plan([
        "Add an evaluation suite to one LLM app: fixed test set, graded answers, regression runs in CI.",
        "Track latency, cost and quality per release and publish a short write-up.",
        "Deploy one model-serving path and document it."], "2-3 weekends"),
    "SLOs, SLIs, error budgets and observability design": _plan([
        "Define 2-3 SLOs for a service you run; add burn-rate alerts.",
        "Write a one-page SLO doc with an error-budget policy and link it from the CV.",
        "Instrument it with OpenTelemetry so you can talk about traces, not only metrics."], "1-2 weekends"),
    "Identity and access management depth (Okta, Entra ID, IAM at scale)": _plan([
        "Name the identity controls you've designed or reviewed on the CV (only if true).",
        "Lab: workload identity federation plus OIDC from CI, no long-lived keys.",
        "Optional: an identity certification if those roles keep appearing."], "1-3 weeks"),
    "AWS production depth": _plan([
        "Describe concrete AWS services you ran, if accurate.",
        "AWS Certified Security - Specialty for security roles.",
        "Lab: Organizations + SCPs, GuardDuty, Security Hub, IAM Access Analyzer."], "4-6 weeks"),
    "Deep Kubernetes platform operations (internals, multi-cluster, operators)": _plan([
        "CKA (operations), then CKS (security).",
        "Write or extend a small operator/controller.",
        "Run a multi-cluster GitOps lab and document failure drills."], "CKA ~6 weeks, CKS ~4 more"),
    "Python / Go production engineering depth": _plan([
        "Make one project production-grade: tests, CI, releases, packaging, docs.",
        "Mention the language per project in CV bullets."], "2-4 weekends"),
    "Threat modelling, pen-testing and vulnerability management": _plan([
        "Publish a STRIDE threat model of a system you know.",
        "Describe how you triage and prioritise scanner findings.",
        "Optional: an offensive certification only if you want offensive roles."], "1 weekend+"),
    "Networking depth (service mesh, VPC design, CDN)": _plan([
        "Lab: a service mesh with mTLS and network policies; write it up.",
        "Document a hub-and-spoke VPC design with private endpoints."], "1-2 weekends"),
    "AI security and governance (model risk, AI policy)": _plan([
        "Document prompt-injection, data-exfiltration and tool-permission controls for an AI app you built.",
        "Map it against the OWASP Top 10 for LLM / Agentic Applications and NIST AI RMF.",
        "Give a short talk or write-up on what you learned."], "1-2 weekends"),
    "SOC 2 / ISO 27001 audits and compliance programmes": _plan([
        "Name the control frameworks your compliance work mapped to (if accurate).",
        "ISO/IEC 27001 Lead Implementer is the most requested route.",
        "Map controls you've built to the SOC 2 Trust Services Criteria for interviews."], "1 week+"),
    "SOC, detection engineering and SIEM": _plan([
        "Build a detection-as-code repo (Sigma rules + tests) against cloud audit logs.",
        "Separate hands-on detection work from certifications on the CV."], "1-2 weekends"),
    "Software supply-chain security (SBOM, signing, SLSA)": _plan([
        "Add signing, an SBOM and provenance to one repo's release pipeline.",
        "Enforce signature verification with an admission policy."], "1 weekend"),
    "Customer-facing / pre-sales / consulting delivery": _plan([
        "Make client-facing work explicit in CV bullets: clients, workshops, demos.",
        "Prepare a 10-minute demo story for solutions interviews."], "A few hours"),
    "Terraform / IaC at scale and platform tooling": _plan([
        "HashiCorp Terraform Associate (quick win).", "Publish one reusable, tested module."], "2-3 weeks"),
    "Azure security depth": _plan([
        "AZ-500 (Azure Security Engineer).", "Lab: Defender for Cloud, Azure Policy and Key Vault."], "4-6 weeks"),
    "Databases and data platforms": _plan([
        "Surface any database work you have in a dedicated skills line.",
        "If data-platform roles keep appearing, run the engine they name most in a lab and write it up."],
        "1-2 weekends"),
    "People leadership (managing engineers, hiring)": _plan([
        "State team size and any hiring you did (only if accurate).",
        "Prepare two leadership stories: a hard conversation and a delivery you unblocked."], "A few hours"),
}

LOGISTICS_PLANS: dict[str, dict] = {
    "Local language required": _plan([
        "Set a dated goal for the local language and put it on the CV.",
        "Prioritise countries and employers where English is the working language.",
        "Keep search.languages_you_cannot_work_in_yet current; the pipeline skips those postings for free."],
        "Months"),
    "Visa sponsorship not stated or excluded": _plan([
        "Lean on company boards with sponsorship evidence; they're scored first.",
        "Ask about sponsorship in the first recruiter message.",
        "Check official sponsor registers where they exist (e.g. the Dutch IND register)."], "Ongoing"),
    "On-site / office requirement": _plan([
        "If you're relocating anyway, treat on-site roles in target cities as fine.",
        "Adjust scoring.priorities if remote work isn't actually a requirement."], "Config change"),
}


def load_plans(settings) -> tuple[dict, dict]:
    """Generic plans, overridden per theme by config/gap_plans.yaml (personal, git-ignored)."""
    import yaml

    from ..infra.config import ROOT
    path = ROOT / (settings.hunt.get("gap_plans_file") or "config/gap_plans.yaml")
    plans, logistics = dict(PLANS), dict(LOGISTICS_PLANS)
    if path.exists():
        data = yaml.safe_load(path.read_text()) or {}
        plans.update(data.get("plans") or {})
        logistics.update(data.get("logistics_plans") or {})
    return plans, logistics


def blocker_reports(settings: Settings, min_fit: int | None = None) -> list[dict]:
    """One dict per improvable blocker: counts, near-misses, quotes, roles with links, plan."""
    min_fit = min_fit if min_fit is not None else settings.hunt["thresholds"]["gap_min_fit"]
    plans, logistics = load_plans(settings)
    conn = db.connect(settings.db_path)
    rows = conn.execute(
        "SELECT * FROM jobs WHERE fit_score >= ? AND fit_gaps IS NOT NULL ORDER BY fit_score DESC",
        (min_fit,)).fetchall()
    themes = {**{k: v[0] for k, v in SKILL_THEMES.items()}, **LOGISTICS}
    reports = []
    for name, pat in themes.items():
        plan = plans.get(name) or logistics.get(name)
        if not plan:
            continue
        hits = []
        for r in rows:
            for g in json.loads(r["fit_gaps"] or "[]"):
                if re.search(pat, g.lower()):
                    hits.append((r, g))
                    break
        if not hits:
            continue
        near = [r for r, _ in hits if 55 <= (r["fit_score"] or 0) < 70]
        reports.append(dict(
            name=name, slug=paths.slug(name, 60).lower(), roles=len(hits), share=len(hits) / (len(rows) or 1), min_fit=min_fit,
            near=len(near), logistics=name in LOGISTICS, plan=plan,
            quotes=[g for _, g in hits[:5]],
            jobs=[dict(id=r["id"], title=r["title"], company=r["company"], location=r["location"],
                       fit=r["fit_score"], visa=r["visa_status"],
                       url=(r["apply_url"] if r["link_status"] == "open" and r["apply_url"] else r["url"]),
                       gap=g) for r, g in hits[:25]],
        ))
    # Order: what unlocks the most near-misses first; logistics at the end.
    reports.sort(key=lambda d: (d["logistics"], -d["near"], -d["roles"]))
    return reports


def report_md(d: dict) -> str:
    p = d["plan"]
    lines = [f"# {d['name']}", "",
             f"**{d['roles']} roles** where you scored fit ≥ {d['min_fit']} list this as a gap ({d['share']:.0%}). "
             f"**{d['near']}** of them are near-misses (fit 55-69) that closing it could push over the bar.", "",
             f"**Time to close:** {p['time']}", "", "## What you already have", ""]
    lines += [f"- {e}" for e in p["evidence"]] or ["- (add your own evidence in config/gap_plans.yaml)"]
    lines += ["", "## Plan", ""] + [f"{i}. {s}" for i, s in enumerate(p["steps"], 1)]
    lines += ["", "## What the roles said (the fit scorer's words)", ""] + [f"> {q}" for q in d["quotes"]]
    lines += ["", "## Roles held back by this", "", "| Fit | Visa | Role | Company | Location | Link |",
              "|---|---|---|---|---|---|"]
    lines += [f"| {j['fit']} | {j['visa'] or ''} | {j['title']} | {j['company']} | {j['location']} | "
              f"[open]({j['url']}) |" for j in d["jobs"]]
    return "\n".join(lines) + "\n"
