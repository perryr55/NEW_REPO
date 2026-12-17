"""What a CV is for: categories that work for any field, not only engineering.

The user picks the category when filing a CV; Hermes never decides it alone.
To help them choose, the CV is compared with a short description of each
category (bge-m3 cosine, softmax at a low temperature, the same few-shot idea
as the mail classifier). With no embedder, keyword counts stand in.

The same descriptions are reused as "domain prototypes" for the domain-level
views of the candidate (views.py): how much of a CV, or of the whole person,
reads as finance, as research, as design...
"""
import re

import numpy as np

# key, label, description used as the prototype, keywords for the fallback
CATEGORIES = [
    ("research", "Research and academia",
     "Academic research: research interests, publications, papers, conferences, thesis, literature review, "
     "experiments, methodology, research assistant, laboratory, professor, fellowship, PhD applications.",
     ["research", "publication", "paper", "thesis", "conference", "journal", "laboratory", "lab", "professor",
      "hypothesis", "methodology", "literature", "phd", "fellowship"]),
    ("software", "Software engineering",
     "Software development: building applications, backend and frontend systems, APIs, databases, cloud, "
     "testing, code review, version control, system design, DevOps.",
     ["software", "developer", "backend", "frontend", "api", "react", "java", "javascript", "kubernetes",
      "docker", "microservice", "git", "full stack", "deployment"]),
    ("data", "Data science and analytics",
     "Data analysis and data science: statistics, dashboards, SQL, Excel, A/B testing, forecasting, "
     "business intelligence, data visualisation, predictive models, insights for decisions.",
     ["data", "analytics", "analysis", "sql", "dashboard", "tableau", "power bi", "statistics", "forecast",
      "regression", "a/b", "insight", "excel"]),
    ("ai_ml", "AI and machine learning",
     "Machine learning and artificial intelligence: deep learning, neural networks, NLP, computer vision, "
     "large language models, model training and evaluation, MLOps.",
     ["machine learning", "deep learning", "neural", "nlp", "llm", "transformer", "pytorch", "tensorflow",
      "computer vision", "model training", "rag", "embedding"]),
    ("product", "Product management",
     "Product management: user research, roadmaps, requirements, prioritisation, product metrics, launches, "
     "working with engineering and design, go-to-market, customer problems.",
     ["product", "roadmap", "user research", "requirements", "prd", "stakeholder", "launch", "feature",
      "prioritis", "customer", "metrics", "go-to-market"]),
    ("design", "Design and UX",
     "Design: user experience, user interface, visual design, prototyping, Figma, usability testing, "
     "branding, illustration, portfolio, design systems.",
     ["design", "ux", "ui", "figma", "prototype", "usability", "wireframe", "branding", "illustration",
      "portfolio", "typography", "adobe"]),
    ("finance", "Finance and accounting",
     "Finance and accounting: financial modelling, valuation, equity research, investment banking, audit, "
     "taxation, accounting standards, risk, portfolio management, CFA, CA, quantitative finance.",
     ["finance", "financial", "valuation", "equity", "investment", "audit", "tax", "accounting", "cfa", "ca ",
      "portfolio", "risk", "dcf", "trading", "derivative", "quant"]),
    ("consulting", "Consulting and strategy",
     "Consulting and strategy: case studies, market sizing, business strategy, problem structuring, "
     "client engagements, recommendations, operations improvement, presentations to leadership.",
     ["consult", "strategy", "case", "market sizing", "client", "engagement", "recommendation", "framework",
      "business plan", "competitive"]),
    ("marketing", "Marketing and communications",
     "Marketing and communications: campaigns, brand, social media, content, SEO, digital marketing, "
     "public relations, copywriting, audience growth, market research.",
     ["marketing", "campaign", "brand", "social media", "content", "seo", "digital", "copy", "pr ",
      "engagement", "followers", "advertis", "market research"]),
    ("sales", "Sales and business development",
     "Sales and business development: lead generation, client acquisition, negotiation, partnerships, "
     "revenue targets, CRM, account management.",
     ["sales", "business development", "lead", "client acquisition", "negotiat", "partnership", "revenue",
      "crm", "account management", "deal"]),
    ("operations", "Operations and supply chain",
     "Operations and supply chain: logistics, procurement, inventory, process improvement, lean, six sigma, "
     "vendor management, planning and scheduling.",
     ["operations", "supply chain", "logistics", "procurement", "inventory", "process improvement", "lean",
      "six sigma", "vendor", "scheduling"]),
    ("hr", "People and HR",
     "Human resources: recruitment, talent acquisition, onboarding, employee engagement, training, "
     "organisational development, policies.",
     ["recruit", "talent", "hr", "human resource", "onboarding", "employee", "training", "organisational"]),
    ("law", "Law and policy",
     "Law and public policy: legal research, drafting, litigation, moot court, contracts, compliance, "
     "regulation, policy analysis, internships with law firms or chambers.",
     ["law", "legal", "litigation", "moot", "contract", "compliance", "regulation", "policy", "advocate",
      "chamber", "court", "drafting"]),
    ("health", "Healthcare and life sciences",
     "Healthcare and life sciences: clinical work, patients, hospitals, public health, biology, pharmacy, "
     "biotechnology, laboratory techniques, medical research.",
     ["clinical", "patient", "hospital", "health", "medical", "biology", "pharma", "biotech", "nursing",
      "epidemiolog", "wet lab"]),
    ("education", "Education and teaching",
     "Education: teaching, tutoring, curriculum design, mentoring students, classroom management, "
     "educational content, teaching assistant.",
     ["teach", "tutor", "curriculum", "student", "classroom", "mentor", "lesson", "education", "teaching assistant"]),
    ("core_engineering", "Core engineering",
     "Core engineering: mechanical, electrical, electronics, civil, chemical, aerospace and manufacturing "
     "work, circuits, CAD, simulations, plant and site work, signal processing, embedded systems.",
     ["mechanical", "electrical", "electronics", "civil", "chemical", "aerospace", "manufacturing", "cad",
      "circuit", "embedded", "vlsi", "signal processing", "plant", "thermodynamics", "matlab", "solidworks"]),
    ("creative", "Creative, media and writing",
     "Creative and media work: writing, journalism, editing, film, photography, music, theatre, "
     "content creation, storytelling, publishing.",
     ["writing", "journalism", "editor", "film", "photograph", "music", "theatre", "storytelling", "publishing",
      "author", "video"]),
    ("public_social", "Public sector and social impact",
     "Public sector and social impact: NGOs, non-profits, community work, volunteering, development "
     "programmes, government, civil services, fieldwork.",
     ["ngo", "non-profit", "nonprofit", "community", "volunteer", "social impact", "government", "civil services",
      "fieldwork", "development sector"]),
    ("general", "General", "A general CV covering education, experience and skills for many kinds of roles.", []),
]
BY_KEY = {k: {"key": k, "label": label, "description": d, "keywords": kw} for k, label, d, kw in CATEGORIES}
KEYS = [k for k, *_ in CATEGORIES]
TEMPERATURE = 0.05
_PROTO: dict[str, tuple[list[str], np.ndarray]] = {}


def label(key: str, custom: str | None = None) -> str:
    if key == "other":
        return custom or "Other"
    return BY_KEY.get(key, {}).get("label", key)


def valid(key: str) -> bool:
    return key in BY_KEY or key == "other"


def prototypes(embedder) -> tuple[list[str], np.ndarray]:
    """Category description vectors, embedded once per model."""
    model = getattr(embedder, "model", "default")
    if model not in _PROTO:
        keys = [k for k in KEYS if k != "general"]
        vecs = np.asarray(embedder.embed([f"{BY_KEY[k]['label']}. {BY_KEY[k]['description']}" for k in keys]),
                          dtype=np.float32)
        _PROTO[model] = (keys, vecs)
    return _PROTO[model]


def softmax(x: np.ndarray, t: float = TEMPERATURE) -> np.ndarray:
    z = (x - x.max()) / t
    e = np.exp(z)
    return e / e.sum()


def distribution(vec, embedder) -> dict[str, float]:
    """How a text (its vector) spreads over the categories, summing to 1."""
    keys, protos = prototypes(embedder)
    p = softmax(protos @ np.asarray(vec, dtype=np.float32))
    return {k: round(float(v), 3) for k, v in zip(keys, p)}


def _keyword_scores(text: str) -> dict[str, float]:
    low = f" {text.lower()} "
    scores = {}
    for k in KEYS:
        n = sum(len(re.findall(rf"\b{re.escape(w.strip())}", low)) for w in BY_KEY[k]["keywords"])
        if n:
            scores[k] = float(n)
    total = sum(scores.values())
    return {k: round(v / total, 3) for k, v in scores.items()} if total else {}


def suggest(text: str, vec=None, embedder=None, k: int = 3) -> list[dict]:
    """Ranked guesses for the user to confirm. Never applied without them."""
    if vec is not None and embedder is not None:
        dist, how = distribution(vec, embedder), "meaning (bge-m3)"
    else:
        dist, how = _keyword_scores(text), "keywords"
    ranked = sorted(dist.items(), key=lambda kv: -kv[1])[:k]
    return [{"category": key, "label": label(key), "share": share, "how": how} for key, share in ranked if share > 0.02]


def menu() -> list[dict]:
    return [{"category": k, "label": BY_KEY[k]["label"]} for k in KEYS] + [
        {"category": "other", "label": "Other (your own words)"}]
