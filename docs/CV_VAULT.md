# CV vault: several CVs, one verified profile

A CV is a view of a person, not the person. Students keep a research CV, a
finance CV, a marketing CV; each emphasises different parts of the same
experience. Hermes Desk keeps every CV and its versions, and underneath them
one canonical, evidence-backed profile. Code: `backend/app/candidate/`.

## Flow

```
load_cv ──► the user picks: new CV + category, or new version of an existing CV
   │
submit_cv_extraction (facts checked against the CV text, as before)
   │
pipeline.refresh
   1 contextual chunks     document > section > entity > claim
   2 claim vectors         bge-m3, cached by text: unchanged bullets are reused
   3 entity resolution     Fellegi-Sunter over name, meaning, shared things, numbers, dates
   4 version diff          added / modified (with number changes) / removed
   5 facts in use          active versions + left-out-but-not-withdrawn entities
   6 multi-view vectors    entity, document, domain (attention pooling), candidate
   7 conflicts             same metric, different value; stronger wording without evidence
   8 knowledge graph       typed nodes and edges in SQLite, retract instead of delete
```

## Categories (any field)

Research, software, data, AI/ML, product, design, finance, consulting,
marketing, sales, operations, HR, law and policy, health, education, core
engineering, creative, public sector and social impact, general, or other (the
user's own words). The user always chooses; Hermes only suggests, from bge-m3
similarity to each category's description (softmax, T = 0.05), or keywords
without Ollama.

## Contextual chunking

Chunks follow the CV's own structure. A claim (one bullet or sentence) keeps
its exact span (`original_text`, the only thing ever quoted) and a header
written by code (`context_text`: CV, section, project or role, claim kind). The
header is embedded and indexed with the claim (contextual retrieval) but never
cited. Wrapped lines are rejoined; claim kinds (outcome, method,
responsibility, tool, credential, publication) use verbs from any field.

## Multi-view representation

| View | Built from | Used for |
| --- | --- | --- |
| claim | bge-m3 of context + text | search, coverage, redundancy |
| entity | mean of the entity's distinct claims across CVs | resolution, project search |
| document | mean of one version's claims | what this CV emphasises |
| domain | attention pooling over all claims with each field's description as the query | "you, field by field" |
| candidate | mean of entities and loose claims | overall emphasis |

Domain view: a_i = softmax(cos(c_i, p_d) / 0.05), v_d = Σ a_i c_i; strength =
mean of the five highest cosines, so weak fields are not inflated.

## Cross-CV entity resolution

Each project or role in each version links to one canonical entity. Features:
title similarity (RapidFuzz), description cosine, shared skills and proper
nouns (datasets, organisations, clients), a shared distinctive number, and
overlapping dates. Weights w = log2(m/u) on agreement and log2((1-m)/(1-u)) on
disagreement move prior odds (0.3) to a posterior. ≥ 0.90 links automatically,
≤ 0.20 keeps apart, between asks the user. Disjoint dates block an automatic
merge. Two entities inside one CV are never merged. Answers are stored as
labelled pairs for later fitting of m and u.

## Versions

Variants are like Git branches, versions like commits (`parent_id` =
wasRevisionOf). Filing a new version archives the previous one; its facts are
parked, so a rollback restores exactly what it said. A project left out of a
new version stays in the profile ("omission is not deletion") until the user
says it is no longer true; then it is withdrawn everywhere. Applications record
the exact version and hash sent.

## Conflicts, by code

- Metric: same canonical entity, same metric words, same unit, different value
  (ROC-AUC 0.82 vs 0.87). Both values are held out of letters until the user
  picks one or says they are separate experiments. The higher is never picked.
- Proficiency: "familiar with SQL" becoming "advanced SQL" with no new project
  showing SQL is flagged as an unsupported increase.

## Knowledge graph (SQLite)

Nodes: Candidate, CV, CVVersion, Project, Role, Claim, Skill, Organisation,
Domain, Application. Edges: HAS_CV, HAS_VERSION, REVISION_OF, DESCRIBES,
HAS_CLAIM, DERIVED_FROM (with character span), SUPPORTS, USES, AT_ORG, BROADER
(taxonomy), FOR_DOMAIN (user), EMPHASISES and IN_DOMAIN (inferred, weighted),
CONFLICTS_WITH, SUPERSEDES, USED_VERSION. Every edge has a derivation, evidence,
valid_from / valid_to (world time) and recorded_at / retracted_at (system time).

Multi-hop evidence: a requirement skill → narrower skills you have (BROADER,
0.7 per hop) or siblings (0.3) → claims. Inferred paths are labelled
"related, not the same".

Why not Microsoft GraphRAG or Graphiti here: GraphRAG's distinctive strength is
global summaries over large corpora, and both build the graph with an LLM. CV
facts must be quotes checked by code, and a few CVs fit easily in SQLite.

## Search: candidate_evidence

Routes: BM25 over claims + context (FTS5), claim vectors, entity vectors (best
claim of the closest projects), and graph paths from skills in the question.
Reciprocal Rank Fusion (k = 60), collapse of the same bullet across CVs,
MMR (λ = 0.7), parent expansion (claim → project → CVs), and a confidence that
is high only when routes agree.

## Which CV to send: recommend_cv

Candidate fit (all verified experience) vs document fit (one CV's facts only),
using the same matching code. Representation gaps: requirements another CV of
yours shows but this one does not. Genuine gaps: no CV shows them. Suggested
additions: greedy facility-location coverage F(S) = Σ_i w_i max_{c∈CV∪S} cov(c,i),
monotone submodular, so greedy is within (1 − 1/e) of the best set of that
size; a redundancy penalty and a length budget apply. Only bullets from your
own CVs are suggested.

## Tools and screens

MCP: `load_cv` (category, cv_name, update_of), `cvs`, `review_cvs`,
`candidate_evidence`, `recommend_cv`; `letter_pack` / `check_letter` /
`save_letter` take `cv_document_id`; `applications(set, applied,
cv_document_id)` snapshots the CV sent. Skill: `hermes_skills/cv-vault`.

Dashboard: You page → the CV cabinet (drawers per CV, version stamps with
diffs and rollback, use-for chips, questions only you can answer, fields,
knowledge map, evidence search). Opportunity dossier → "Which CV should I send?".

## Evaluation plan

Labelled queries with expected claim ids (Recall@K, MRR, NDCG) for search
routes and their ablations; precision / recall / F1 of entity resolution on
labelled pairs; conflict detection F1; top-1 accuracy of CV recommendation
against the user's choices; re-embeddings avoided per new version.
