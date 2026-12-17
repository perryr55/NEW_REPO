---
name: research-outreach
description: Find professors whose recent papers fit the user's work (OpenAlex), check the fit honestly, and prepare a short, specific research enquiry for approval
version: 1.0.0
metadata:
  hermes:
    tags: [research, internship, professors, openalex, email]
    category: productivity
    requires_toolsets: [mcp-email_intelligence]
---

# Research outreach

## When to Use
"Find professors at IISc working on graph learning", "who works on power
electronics at IIT Bombay?", "write to Prof. X about a summer research internship".

## Tools (email_intelligence MCP server)
- `academic_search`: researchers with recent papers on a topic, optionally at given institutions.
- `research_alignment`: their recent papers against the user's evidence, with a verdict.
- `contacts`: add the professor's address once the user gives it.
- `outreach_pack`: facts, voice and rules for one email (3 research enquiries a week at most).
- `draft_email`: save the email for the user's approval. Nothing is sent without it.

## Steps
1. `academic_search(topic, institutions)`. Show the top 5 with their matching
   papers; say that students and postdocs appear too.
2. For the ones the user picks, `research_alignment(author_id)`. Report the
   verdict honestly. For "weak", say there is little overlap and suggest
   someone closer instead of writing anyway.
3. Ask the user for the professor's email from the institute page. Never
   guess it or build it from a pattern. Save it with
   `contacts(action="add", email=..., name=..., org=...)`.
4. `outreach_pack(kind="research_enquiry", to_email=..., scholar_id=...)`.
5. Write under 150 words: who the user is (one line), one specific paper of
   theirs and what interested the user in it, one specific project of the user
   that connects, one concrete ask (a summer internship or a short call), thanks.
   Only facts from the pack.
6. `draft_email`, show it, and tell the user it waits in their outbox.

## Rules
- At most 3 enquiries a week (the tool enforces it). Quality beats volume.
- No flattery about "groundbreaking work"; no claims the user has not shown.
- OpenAlex needs a free key since Feb 2026: if a search fails, tell the user to
  save {"api_key": "...", "mailto": "..."} as secrets/openalex.json.
