# DocPulse-AI Audit Rubrics & Risk Calibration

Use the rubric matching the detected document type (`contract`, `invoice`, `resume`, `report`, or `other`) to evaluate clauses, omissions, and numerical consistency after running `scripts/docpulse.py audit`.

## Severity Scale

| Severity | Meaning | Action Needed |
| :--- | :--- | :--- |
| **HIGH** | Material legal, financial, security, or compliance exposure; missing mandatory safeguards | Escalate / negotiate or verify before signing or paying |
| **MEDIUM** | Ambiguous terms, one-sided operational obligations, or minor compliance gaps | Clarify in writing or monitor |
| **LOW** | Standard boilerplate, formatting quirks, or minor non-blocking gaps | Note for completeness |

---

## 1. Contracts, Agreements & Terms of Service (`contract`)

Check every item below and cite `[Page N]` plus a short verbatim quote for each finding:

1. **Parties, Effective Date & Term**: Are legal entity names, effective dates, and initial term clearly stated? Are signature blocks present?
2. **Liability & Indemnification**: Is liability capped (e.g., 12 months of fees) or uncapped? Is indemnification mutual or one-sided? Are consequential/indirect damages excluded?
3. **Termination & Auto-Renewal**: What are the notice windows (e.g., 30/60/90 days before renewal)? Can either party terminate for convenience, or is there an early termination penalty / lock-in?
4. **Unilateral Changes**: Can the vendor modify pricing, SLAs, or terms at sole discretion without notice or opt-out?
5. **IP & Confidentiality**: Is customer data/IP clearly owned by the customer, or is there a broad perpetual/irrevocable license? Are NDA/confidentiality survival terms bounded?
6. **Data Privacy & Security**: Are subprocessors, cross-border transfers, retention/deletion timelines, and breach notification windows specified (GDPR/CCPA/HIPAA where relevant)?
7. **Governing Law & Dispute Resolution**: Mandatory binding arbitration, class action waiver, or inconvenient foreign jurisdiction?
8. **Payment & Late Penalties**: Payment net terms (Net 15/30/60), late-fee interest rate, and disputed-invoice protection.

---

## 2. Invoices & Financial Documents (`invoice`)

1. **Header & Tax Metadata**: Invoice number, issue date, due date, vendor legal name, buyer billing details, tax/GST/VAT IDs.
2. **Line-Item & Math Reconciliation**: Verify `quantity * unit_price == line_total`, `sum(line_totals) + tax - discounts == total_due`. Flag any arithmetic mismatch as **HIGH**.
3. **Payment Terms & Fees**: Currency, bank/payment instructions, late-payment penalties, unexpected surcharges or recurring charges.
4. **Anomalies**: Duplicate line items, vague descriptions ("miscellaneous consulting"), dates outside contract period.

---

## 3. Resumes & Candidate Profiles (`resume`)

1. **Identity & Contact Completeness**: Name, email, phone, portfolio/GitHub/LinkedIn links.
2. **Chronology & Gaps**: Check employment/education timelines for overlapping dates or unexplained gaps.
3. **Evidence & Impact**: Distinguish concrete, quantified achievements from generic buzzwords.
4. **Role Fit** (if the user provided a job description): Map required vs. demonstrated skills explicitly without fabricating experience.

---

## 4. Technical, Operational & Compliance Reports (`report` / `other`)

1. **Scope & Grounding**: Are claims backed by data, dates, and sources inside the document?
2. **Internal Consistency**: Do executive summary numbers match body tables and conclusions?
3. **Open Risks & Unassigned Actions**: Flag recommendations that lack an owner, deadline, or measurable target.
