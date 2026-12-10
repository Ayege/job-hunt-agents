# System card: job-hunt-agents

**Purpose.** Help one candidate find relocation/visa-sponsoring roles in Europe and prepare
truthful, tailored applications. Intended user: the candidate themself. Not intended for screening
or ranking other people.

**What it does.** Collects postings from public job APIs, verifies links, scores fit and visa
evidence, drafts a CV and cover letter per job, critiques and rates them, and reports skill gaps.
It never submits an application.

## Agents

| Agent | Role (model set in `llm.models`) | Tools | Writes |
|---|---|---|---|
| visa analyst | triage | web search*, fetch_url, save_visa_assessment | tracker: visa status |
| fit scorer | triage | save_fit_assessment | tracker: score, reasons, gaps |
| tailor | tailor | read_file, write_file | match.md, cv.md, cover_letter.md |
| reviewer | reviewer | read_file, web search*, fetch_url | nothing (report only) |
| review writer | lead | read_file, write_file | review.md |
| evaluator | evaluator | read_file, save_evaluation | tracker: rubric score, verdict |
| improver, humanizer | tailor | read_file, write_file | cv.md, cover_letter.md |

\* web search only on the Claude Agent SDK backend. Backends: Claude Agent SDK or any
OpenAI-compatible model, both routable through Agent Router.

## Data

Inputs: the candidate's master CV and profile (own data), public job postings. Outputs: local
files and a local SQLite tracker. Prompts, including the CV, are sent to the configured model
provider. Family details in the profile are never sent to drafting agents.

## Evaluation and known limitations

- **Score noise:** re-scoring the same 307 jobs with the same model moved individual fit scores by
  about ±8 points. Treat the 60-70 band as one group.
- **Fabrication risk:** mitigated by the honesty rule, reviewer, evaluator (fabrication forces
  "don't send"), the deterministic claims scanner, and human review. Not zero.
- **Sponsorship evidence** is often third-party; confirm with the recruiter.
- **Model dependence:** smaller or non-Claude models may follow long drafting instructions less
  reliably; the evaluator and guardrails still check every draft.
- **Transparency:** documents are AI-assisted drafts reviewed and sent by the candidate.
