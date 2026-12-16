# DocPulse-AI Output Templates

Use these clean, scannable formats when presenting analysis to the user. Always cite `[Page N]` (or `[Chunk N]` for single-page/text files).

---

## Template A: Full Document Intelligence Report

```markdown
## Document Overview
- **File:** `<filename>` (`<doc_type>`, `<page_count>` pages, `<word_count>` words)
- **Executive Summary:** <2-4 concise sentences covering purpose, parties/issuer, scope, and bottom-line takeaway>

## Compliance & Risk Audit
| Severity | Category | Finding & Business Impact | Evidence |
| :--- | :--- | :--- | :--- |
| **HIGH** | <category> | <plain-language risk explanation> | `[Page N]` "<short verbatim quote>" |
| **MEDIUM** | <category> | <plain-language risk explanation> | `[Page N]` "<short verbatim quote>" |

*(If no material risks are found, state: "No material compliance or contractual risks identified in the reviewed text.")*

## Key Entities & Figures
- **Dates:** ...
- **Monetary Amounts / Percentages:** ...
- **Contacts / URLs:** ...
- **Key Parties / Organizations:** ...

## Recommended Action Items
1. **[Priority]** <concrete next step with owner/deadline context if known>
2. **[Priority]** ...
```

---

## Template B: Grounded Document Q&A Response

```markdown
**Answer:**
- <Clear, direct answer grounded strictly in the retrieved document excerpts> `[Page N]`
- <Supporting detail or caveat if applicable> `[Page M]`

**Supporting Evidence:**
> "<short verbatim quote from the document>" — `[Page N]`

*(If the document does not contain the answer, explicitly write: "Not found in the provided document." Do not guess or extrapolate.)*
```
