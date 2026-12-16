"""A tiny ESCO-shaped dataset (same file names and columns as the real CSV
package) for tests: consulting, product, data science and accounting."""
import csv

B = "http://data.europa.eu/esco/"
GROUPS = {  # id: (label, parent)
    "g-s": ("skills", None), "g-s4": ("management skills", "g-s"),
    "g-s4-2": ("developing objectives and strategies", "g-s4"), "g-s2": ("information skills", "g-s"),
    "g-s2-2": ("analysing and evaluating information and data", "g-s2"),
    "g-s1": ("communication, collaboration and creativity", "g-s"), "g-s1-1": ("presenting information", "g-s1"),
    "g-k": ("knowledge", None), "g-k04": ("business, administration and law", "g-k"),
    "g-k041": ("business and administration", "g-k04"), "g-k06": ("information and communication technologies (icts)", "g-k"),
    "g-k061": ("information and communication technologies", "g-k06"),
}
SKILLS = {  # id: (label, alt labels, type, group, description)
    "mr": ("perform market research", ["market research", "conduct market research"], "skill/competence", "g-s2-2",
           "Gather, assess and represent data about target market and customers"),
    "stake": ("manage stakeholder relationships", ["stakeholder management"], "skill/competence", "g-s4-2",
              "Build and maintain relationships with stakeholders"),
    "bc": ("develop business case", ["business case"], "skill/competence", "g-s4-2", "Collate information to produce a business case"),
    "strat": ("strategic planning", ["strategy development"], "knowledge", "g-k041", "Elements defining the foundation of an organisation"),
    "present": ("present reports", ["present findings"], "skill/competence", "g-s1-1", "Display results and statistics transparently"),
    "fin": ("create financial models", ["financial modelling"], "skill/competence", "g-s2-2", "Build financial models"),
    "prod": ("manage product lifecycle", ["product management"], "skill/competence", "g-s4-2", "Manage a product from idea to retirement"),
    "road": ("create product roadmap", ["product roadmap"], "skill/competence", "g-s4-2", "Plan product releases"),
    "ux": ("conduct user research", ["user research"], "skill/competence", "g-s2-2", "Study users of a product"),
    "ml": ("machine learning", [], "knowledge", "g-k061", "Principles and methods of learning from data"),
    "py": ("Python (computer programming)", ["Python"], "knowledge", "g-k061", "Programming in Python"),
    "stats": ("statistics", [], "knowledge", "g-k041", "Study of statistical theory"),
    "sheet": ("use spreadsheets software", ["Microsoft Excel", "spreadsheet software"], "skill/competence", "g-s2-2",
              "Use software to create and edit tabular data"),
    "comm": ("communicate", ["communication skills"], "skill/competence", "g-s1-1", "Exchange information with others"),
}
OCCUPATIONS = {
    "cons": ("management consultant", ["business consultant"],
             {"mr": "essential", "stake": "essential", "bc": "essential", "strat": "essential", "present": "essential",
              "comm": "essential", "fin": "optional", "sheet": "optional"}),
    "pm": ("product manager", [], {"prod": "essential", "road": "essential", "ux": "essential", "stake": "essential",
                                   "comm": "essential", "mr": "optional", "present": "optional"}),
    "ds": ("data scientist", [], {"ml": "essential", "py": "essential", "stats": "essential", "comm": "essential",
                                  "present": "optional", "sheet": "optional"}),
    "acc": ("accountant", [], {"fin": "essential", "sheet": "essential", "comm": "essential"}),
}


def write(folder):
    folder.mkdir(parents=True, exist_ok=True)

    def w(name, header, rows):
        with open(folder / name, "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(header)
            wr.writerows(rows)

    w("skills_en.csv", ["conceptType", "conceptUri", "skillType", "reuseLevel", "preferredLabel", "altLabels",
                        "hiddenLabels", "status", "modifiedDate", "scopeNote", "definition", "inScheme", "description"],
      [["KnowledgeSkillCompetence", f"{B}skill/{k}", t, "cross-sector", lab, "\n".join(alts), "", "released", "",
        "", "", "", desc] for k, (lab, alts, t, _, desc) in SKILLS.items()])
    w("skillGroups_en.csv", ["conceptType", "conceptUri", "preferredLabel", "altLabels", "hiddenLabels", "status",
                             "modifiedDate", "scopeNote", "inScheme", "description", "code"],
      [["SkillGroup", f"{B}skill/{k}", lab, "", "", "released", "", "", "", "", k] for k, (lab, _) in GROUPS.items()])
    w("broaderRelationsSkillPillar_en.csv", ["conceptType", "conceptUri", "broaderType", "broaderUri"],
      [["SkillGroup", f"{B}skill/{k}", "SkillGroup", f"{B}skill/{p}"] for k, (_, p) in GROUPS.items() if p] +
      [["KnowledgeSkillCompetence", f"{B}skill/{k}", "SkillGroup", f"{B}skill/{g}"] for k, (_, _, _, g, _) in SKILLS.items()])
    w("occupations_en.csv", ["conceptType", "conceptUri", "iscoGroup", "preferredLabel", "altLabels", "hiddenLabels",
                             "status", "modifiedDate", "regulatedProfessionNote", "scopeNote", "definition", "inScheme",
                             "description", "code"],
      [["Occupation", f"{B}occupation/{k}", "2421", lab, "\n".join(alts), "", "released", "", "", "", "", "", "", ""]
       for k, (lab, alts, _) in OCCUPATIONS.items()])
    w("occupationSkillRelations_en.csv", ["occupationUri", "relationType", "skillType", "skillUri"],
      [[f"{B}occupation/{o}", rel, "skill/competence", f"{B}skill/{s}"]
       for o, (_, _, links) in OCCUPATIONS.items() for s, rel in links.items()])