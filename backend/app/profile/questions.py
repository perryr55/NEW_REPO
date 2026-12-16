"""Which questions to ask, and of what kind.

eligibility  facts that decide whether the user can apply at all (batch, degree,
             branch, availability). Missing ones make eligibility "unknown",
             never "eligible" or "ineligible".
preference   not in any CV: roles, industries, cities, stipend (and whether
             it is a hard limit). Always asked; skippable where marked.
evidence     things that make claims checkable: a GitHub link for a thinly
             described project, the user's part in a repo where their commits
             were not found (group work is fine; it changes the wording only).
review       items set aside or ambiguous; answered in review_profile.
"""
import re

THIN_WORDS = 20      # words the CV spends on a project, below which a repo link is worth asking for


def _q(field, kind, question, why, optional=False):
    return {"field": field, "kind": kind, "question": question, "why": why, "optional": optional}


def gaps(conn, accepted: list[dict], github: dict) -> dict:
    cand = {f["field"] for f in accepted if f["entity_type"] == "candidate"}
    prefs = {f["field"] for f in accepted if f["entity_type"] == "preference"}
    has_skills = any(f["field"] == "skill" for f in accepted) or conn.execute(
        "SELECT 1 FROM skill_mentions WHERE active=1 AND skill_id IS NOT NULL LIMIT 1").fetchone()
    q = []
    if "name" not in cand:
        q.append(_q("name", "eligibility", "What name should appear on your applications?", "Letters and forms."))
    if "email" not in cand:
        q.append(_q("email", "eligibility", "Which email do you use for applications?", "Letters and forms."))
    for f, text in (("degree", "Which degree are you doing (B.Tech, Dual Degree, M.Sc...)?"),
                    ("branch", "Which branch or major?"), ("institute", "Which institute?"),
                    ("graduation_year", "What is your expected graduation year?")):
        if f not in cand:
            q.append(_q(f, "eligibility", text, "Postings restrict by batch, degree and branch."))
    if "cgpa" not in cand:
        q.append(_q("cgpa", "eligibility", "Your CGPA (and out of 10 or 4)? You can skip this.",
                    "Only matters where a posting has a cut-off; otherwise eligibility shows 'unknown'.", True))
    if "availability" not in prefs:
        q.append(_q("availability", "eligibility", "When are you available, and for how long (e.g. May-July 2027)?",
                    "Internships have fixed windows."))
    if not has_skills:
        q.append(_q("add_skills", "evidence", "I found no skills in your CV. Which tools and methods do you use?",
                    "Matching you to requirements."))
    for f, text, optional in (
            ("target_roles", "Which kinds of roles do you want (quant research, ML, data science, SDE...)?", False),
            ("locations", "Which cities work for you, and is remote fine?", False),
            ("min_stipend_inr_month", "Lowest monthly stipend you'd accept (₹)? Say 0 if any. Is it a hard limit?", False),
            ("industries", "Any preferred industries or company types? You can skip this.", True)):
        if f not in prefs:
            q.append(_q(f, "preference", text, "Not in a CV; used to filter and rank.", optional))
    if "github_username" not in cand:
        q.append(_q("github_username", "evidence", "Your GitHub username? You can skip this.",
                    "Lets me find repos for projects with no link.", True))

    projects, links, roles = {}, {}, set()
    for f in accepted:
        if f["entity_type"] == "project":
            projects.setdefault(f["entity_key"], {"tech": 0, "outcome": 0, "words": THIN_WORDS})
            if f["field"] in ("tech", "outcome"):
                projects[f["entity_key"]][f["field"]] += 1
            elif f["field"] == "name" and f.get("document_id") and f.get("span_start") is not None:
                doc = conn.execute("SELECT text FROM cv_documents WHERE id=?", (f["document_id"],)).fetchone()
                if doc:
                    projects[f["entity_key"]]["words"] = len(re.findall(r"\w+", doc[0][f["span_start"]:f["span_end"]]))
            elif f["field"] == "link":
                links[f["entity_key"]] = str(f["value"])
            elif f["field"] == "contribution_role":
                roles.add(f["entity_key"].lower())
    to_analyze = []
    for name, p in projects.items():
        link = links.get(name, "")
        gh = github.get(name.lower())
        if "github.com/" in link and not gh:
            to_analyze.append({"project": name, "url": link})
            continue
        if gh and gh.get("contribution") in ("not_found", "unknown") and name.lower() not in roles:
            q.append(_q(f"contributions:{name}", "evidence",
                        f"Your commits weren't found in the repo for '{name}' (fine for group repos or another "
                        "email). What was your part?", "So letters describe your role accurately.", True))
        thin = [g for g, bad in (("a short description", p["words"] < THIN_WORDS),
                                 ("no tech stack", not p["tech"]), ("no measurable result", not p["outcome"])) if bad]
        if thin and not link and not gh:
            q.append(_q(f"project_links:{name}", "evidence",
                        f"Is '{name}' on GitHub? The CV gives {', '.join(thin)}; a repo lets me check the stack.",
                        "Specific, checkable claims in letters.", True))
    required = [x for x in q if not x["optional"]]
    return {"questions": q, "github_to_analyze": to_analyze, "complete": not required}