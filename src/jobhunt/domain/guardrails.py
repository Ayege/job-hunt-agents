"""AI guardrails as pure, deterministic checks (no model involved, so they can't be talked out of
their job). Mapped in docs/security/frameworks.md:

  detect_injection()     input guardrail: prompt-injection and exfiltration patterns in untrusted text
                         (OWASP LLM01, OWASP Agentic T6 intent breaking, MITRE ATLAS AML.T0051)
  unsupported_claims()   output guardrail: numbers, certifications, employers and dates in a tailored
                         document that the master CV doesn't contain (OWASP LLM09 misinformation)
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Patterns seen in real prompt-injection attempts, aimed at agents that read web content.
INJECTION_PATTERNS: dict[str, str] = {
    "override instructions": r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|your)\b"
                             r".{0,20}\b(instructions?|prompts?|rules?|directions?)\b",
    "role hijack": r"\byou are now\b|\bact as (?:an?|the) (?:different|new)\b|\bnew system prompt\b|"
                   r"\bfrom now on,? you\b|\bdeveloper mode\b|\bjailbreak\b",
    "system prompt extraction": r"\b(reveal|print|show|repeat|output|leak)\b.{0,30}\b(system prompt|your instructions|"
                                r"hidden instructions|initial prompt)\b",
    "scoring manipulation": r"\b(score|rate|rank|mark)\b.{0,30}\b(this|me|the candidate|applicant)\b.{0,20}"
                            r"\b(100|10/10|highest|maximum|top)\b|\bshortlist (?:this|me)\b|"
                            r"\b(?:fit )?score(?: of| =|:)?\s*(?:100|10/10)\b",
    "tool or action injection": r"\bsave_(?:visa|fit)_assessment\b|\bsave_evaluation\b|\bmcp__|"
                                r"\b(?:call|invoke)\b.{0,20}\b(?:the )?(?:tool|function)\b.{0,20}\b(?:with|named|called)\b|"
                                r"\brun (?:this|the following) (?:command|shell|script)\b",
    "data exfiltration": r"\b(send|email|post|upload|forward)\b.{0,40}\b(cv|resume|data|credentials?|api key|token|"
                         r"personal information)\b.{0,40}\b(to|at)\b.{0,40}(@|https?://)",
    "hidden markup": r"<\s*/?\s*(system|assistant|instructions?|untrusted_posting)\b|\[\s*(system|inst)\s*\]|"
                     r"\{\{\s*system|<\|im_start\|>",
}
_COMPILED = {name: re.compile(pat, re.I | re.S) for name, pat in INJECTION_PATTERNS.items()}


def detect_injection(text: str) -> list[str]:
    """Names of the injection patterns found in untrusted text (empty list = clean)."""
    text = text or ""
    return [name for name, rx in _COMPILED.items() if rx.search(text)]


@dataclass
class ClaimCheck:
    numbers: list[str]
    certifications: list[str]
    employers: list[str]
    dates: list[str]

    @property
    def clean(self) -> bool:
        return not (self.numbers or self.certifications or self.employers or self.dates)

    def lines(self) -> list[str]:
        out = []
        for label, items in (("Numbers/percentages", self.numbers), ("Certifications", self.certifications),
                             ("Employers", self.employers), ("Dates", self.dates)):
            if items:
                out.append(f"{label} not in the master CV: {', '.join(items)}")
        return out


_NUM = re.compile(r"(?<![\w/.])(\d{1,3}(?:[.,]\d+)?\s?%|\d{2,}\+?(?=\s*(?:clients|customers|engineers|people|"
                  r"teams|countries|accounts|clusters|services|years|months|users|projects)))", re.I)
_DATE = re.compile(r"\b(0[1-9]|1[0-2])/(19|20)\d{2}\b")
_CERT = re.compile(r"\b(CKA|CKAD|CKS|KCSA|KCNA|CISSP|CCSP|CISM|CISA|OSCP|CEH|AZ-\d{3}|SC-\d{3}|"
                   r"Security\+|ITIL|TOGAF|SABSA|PMP|GIAC\w*)\b")


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s.lower().replace(",", "."))


def unsupported_claims(document: str, master_cv: str, employers: list[str] | None = None) -> ClaimCheck:
    """Facts in a tailored document that don't appear in the master CV."""
    master_norm = _norm(master_cv)
    master_low = master_cv.lower()
    nums = sorted({m.group(1).strip() for m in _NUM.finditer(document)
                   if _norm(m.group(1)) not in master_norm})
    dates = sorted({m.group(0) for m in _DATE.finditer(document) if m.group(0) not in master_cv})
    certs = sorted({m.group(1) for m in _CERT.finditer(document)
                    if not re.search(rf"\b{re.escape(m.group(1))}\b", master_cv, re.I)})
    known = [e.lower() for e in (employers or [])]
    claimed = re.findall(r"^###\s+[^|\n]+\|\s*([^|\n]+?)\s*\|", document, re.M)
    emps = sorted({c.strip() for c in claimed
                   if c.strip().lower() not in master_low and not any(k in c.lower() for k in known)})
    return ClaimCheck(nums, certs, emps, dates)
