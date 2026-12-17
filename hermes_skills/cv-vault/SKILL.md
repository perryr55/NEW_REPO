---
name: cv-vault
description: Keep several CVs (research, finance, marketing, any field) with versions; find evidence across them; choose which CV to send and what it misses
version: 1.0.0
metadata:
  hermes:
    tags: [cv, resume, versions, evidence, applications, research]
    category: productivity
    requires_toolsets: [mcp-email_intelligence]
---

# CV vault

## When to Use
"Here is my research CV", "I updated my finance CV", "which CV should I send to
<company>?", "what do I have that shows <skill>?", "what did my old CV say?",
"use my older version", "this CV is only for research applications".

## Tools (email_intelligence MCP server)
- `cvs`: categories, list, file, update, set_active (rollback), archive, compare,
  project (one project across all CVs), map (knowledge graph summary).
- `load_cv` / `submit_cv_extraction`: add or update a CV (see candidate-profile).
- `review_cvs`: questions only the user can answer, in a direct prompt.
- `candidate_evidence`: search bullets across all CVs (keyword, meaning, project,
  knowledge graph), with the CVs each bullet appears in.
- `recommend_cv`: which CV to send for an opening, representation gaps, genuine
  gaps and the best bullets from other CVs to add.
- `letter_pack`, `check_letter`, `save_letter`: pass `cv_document_id` to write from
  the CV being sent. `applications(action="set", stage="applied",
  cv_document_id=...)` records which CV went.

## Which tool for which question
| Question | Do |
| --- | --- |
| "Which CV for this?" | `recommend_cv(opportunity_id)` |
| "Do I have experience in X?" | `candidate_evidence("X")` |
| "What changed in my new CV?" | `cvs(action="compare", document_id=...)` |
| "What did my old CV say about Y?" | `candidate_evidence("Y", include_history=true)` |
| "What CV did I send to Z?" | `applications(action="prep", opportunity_id=...)` -> `cv_you_sent` |
| A simple fact (graduation year) | `get_profile`, no search |

## Filing a CV
1. Ask whether it is a new CV or a new version of one listed in `filing.may_update`.
2. Ask what it is for. Offer `filing.suggested_categories`; any field is fine, and
   "other" takes their words (`custom_category`). Ask if it should only be used for
   some tasks (`use_for`: jobs, research, outreach, letters).
3. `cvs(action="file", document_id, category, cv_name)` or `(document_id, variant_id)`.

## Choosing a CV for an application
1. `recommend_cv(opportunity_id)`. Say: candidate fit vs this CV's fit, why this CV.
2. Representation gaps are things they HAVE (shown in another CV): suggest adding
   the `suggested_additions` bullets, quoted exactly, with the CV they come from.
   Genuine gaps are things no CV shows: say so plainly, never paper over them.
3. The user edits their CV themselves. Then `letter_pack(..., cv_document_id)`.

## Rules
- Quote only `quote` fields. `context_written_by_code` explains where a bullet sits
  and is never a quote.
- A graph result with `inferred: true` is related evidence ("you have done
  calibration, which is part of model evaluation"), not proof of the asked skill.
- Never file, merge projects, keep or withdraw anything, or pick between two numbers
  on your own: those are `review_cvs` questions.
- A project left out of a newer CV is still true unless the user withdraws it.
