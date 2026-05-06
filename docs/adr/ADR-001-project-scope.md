# ADR-001 — Project Scope: CitiCompli AI

**Status:** Accepted  
**Date:** 2026-05-01  
**Author:** Mahendra Nali  

---

## Context

During my 2023 engagement at Citibank (Palantir-to-AWS migration, Newt Global),
the compliance team managed regulatory change management entirely manually.
Each quarter brought 50–80 regulatory updates from global bodies — RBI, Fed,
ECB, BIS, FinCEN, OCC. Every update required:

1. Identifying which of 3,000+ internal policies were affected
2. Assessing compliance gaps against current controls
3. Drafting updated SOPs and policy language
4. Filing regulatory responses before hard deadlines

A single major regulatory change consumed 3–4 analyst-weeks. The keyword
search tools in place couldn't traverse entity relationships — knowing that
a Fed capital adequacy rule change affects Policy A, which enforces Control B,
which mitigates Risk C, which is owned by Team D, requires graph traversal,
not keyword matching.

A missed compliance deadline at this scale is not a process failure.
It is a material regulatory violation with nine-figure fine exposure.

---

## Decision

Build **CitiCompli AI** — an autonomous multi-agent regulatory intelligence
and compliance orchestration platform — covering the complete workflow from
regulatory feed ingestion through to auditable regulatory filing.

---

## Scope (in)

- Regulatory document ingestion from public sources (Fed, ECB, RBI, BIS)
- Knowledge graph construction: Regulation → Policy → Control → Risk → Process
- Hybrid semantic + keyword search over the policy corpus
- Multi-agent crew for: analysis, impact assessment, gap analysis, SOP drafting, report generation
- Durable long-running workflow execution (hours, not seconds)
- Human-in-the-loop approval gate before any regulatory submission
- Automated evaluation pipeline (RAGAS + DeepEval)
- JWT authentication with 4-role RBAC
- Full LangSmith observability

---

## Scope (out)

- Real-time market data or trading compliance (separate domain)
- KYC / AML screening (separate identity domain)
- Integration with specific filing portals (stub only — not live submission)
- Legal advice (model outputs are analysis aids, not legal opinion)

---

## Consequences

- All architectural decisions downstream must support human-in-loop for filing
- Regulatory outputs must carry citations — no hallucinated references
- Audit trail is not optional — it is a regulatory requirement
- The system handles sensitive financial documents — IAM least-privilege is mandatory
