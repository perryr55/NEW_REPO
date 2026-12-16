"""What a public GitHub repository shows about a project.

Facts come from the repository, not from its README's claims:
  - languages (bytes per language, from GitHub);
  - frameworks, from dependency files (requirements.txt, pyproject.toml,
    environment.yml, package.json), each with the file it came from;
  - tests, CI, notebooks, recent activity;
  - contribution, which never blocks anything: group repos, a teammate's
    account or commits under another email are normal. It only changes how
    strongly the repo counts and how a claim may be worded:
      owner        the repo is under the user's account and not a fork
      committer    the user's login (or CV email) has commits; share of commits given
      not_found    no commits found under the user's login/email (may be a group
                   repo or another email); the user is asked what their part was
      unknown      no GitHub username known yet
The README is returned as untrusted text (it may contain instructions aimed at an
AI); its claims are reported as "the README says", never as verified.
Uses the public REST API with urllib (no extra dependency): 60 requests/hour
without a token, about 6 per repository. Set GITHUB_TOKEN for 5000/hour.
"""
import difflib
import json
import re
import urllib.error
import urllib.request

from app.core import config
from app.ingestion.safety import injection_flags

PACKAGE_SKILLS = {
    "torch": "PyTorch", "pytorch-lightning": "PyTorch Lightning", "lightning": "PyTorch Lightning",
    "tensorflow": "TensorFlow", "keras": "Keras", "jax": "JAX", "scikit-learn": "scikit-learn",
    "sklearn": "scikit-learn", "xgboost": "XGBoost", "lightgbm": "LightGBM", "catboost": "CatBoost",
    "pandas": "pandas", "numpy": "NumPy", "scipy": "SciPy", "statsmodels": "statsmodels",
    "matplotlib": "Matplotlib", "seaborn": "seaborn", "plotly": "Plotly", "polars": "Polars",
    "transformers": "Hugging Face Transformers", "sentence-transformers": "Sentence Transformers",
    "datasets": "Hugging Face Datasets", "peft": "PEFT", "langchain": "LangChain", "llama-index": "LlamaIndex",
    "openai": "OpenAI API", "google-genai": "Gemini API", "anthropic": "Anthropic API",
    "faiss-cpu": "FAISS", "faiss-gpu": "FAISS", "chromadb": "Chroma", "pinecone": "Pinecone",
    "opencv-python": "OpenCV", "opencv-python-headless": "OpenCV", "pillow": "Pillow",
    "nltk": "NLTK", "spacy": "spaCy", "gensim": "Gensim",
    "fastapi": "FastAPI", "flask": "Flask", "django": "Django", "streamlit": "Streamlit", "gradio": "Gradio",
    "sqlalchemy": "SQLAlchemy", "psycopg2": "PostgreSQL", "pymongo": "MongoDB", "redis": "Redis",
    "yfinance": "yfinance", "backtrader": "Backtrader", "quantlib": "QuantLib", "zipline": "Zipline",
    "ta": "technical analysis (ta)", "arch": "arch (GARCH models)", "cvxpy": "CVXPY", "pyportfolioopt": "PyPortfolioOpt",
    "pywavelets": "PyWavelets", "librosa": "librosa", "mne": "MNE", "pyserial": "pySerial",
    "pytest": "pytest", "docker": "Docker", "mlflow": "MLflow", "wandb": "Weights & Biases",
    "react": "React", "next": "Next.js", "vue": "Vue", "express": "Express", "typescript": "TypeScript",
    "tailwindcss": "Tailwind CSS", "mongoose": "MongoDB", "@tensorflow/tfjs": "TensorFlow.js",
}
DEP_FILES = ("requirements.txt", "pyproject.toml", "environment.yml", "package.json", "setup.py")


class GitHubError(RuntimeError):
    pass


def parse_repo_url(url: str) -> tuple[str, str]:
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/.*)?$",
                 url.strip())
    if not m:
        raise GitHubError(f"Not a GitHub repository link: {url}")
    return m.group(1), m.group(2)


class GitHubClient:
    def __init__(self, token: str | None = None, timeout: int = 10):
        self.token = config.GITHUB_TOKEN if token is None else token
        self.timeout = timeout

    def get(self, path: str, raw: bool = False):
        req = urllib.request.Request(f"{config.GITHUB_API}{path}", headers={
            "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
            "User-Agent": "hermes-personal-agent", "X-GitHub-Api-Version": "2022-11-28",
            **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read(2_000_000).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise GitHubError("Not found (the repository may be private or the link wrong).") from e
            if e.code in (403, 429):
                raise GitHubError("GitHub rate limit reached; try later or set GITHUB_TOKEN.") from e
            raise GitHubError(f"GitHub returned {e.code}.") from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise GitHubError(f"Could not reach GitHub: {e}") from e
        return body if raw else json.loads(body)


def _deps(name: str, text: str) -> set[str]:
    pkgs = set()
    if name == "package.json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return pkgs
        for section in ("dependencies", "devDependencies"):
            pkgs |= {k.lower() for k in (data.get(section) or {})}
        return pkgs
    for line in text.splitlines():
        line = line.split("#")[0].strip().strip("-").strip().strip('",\'')
        m = re.match(r"^([A-Za-z0-9_.@/-]+)", line)
        if m:
            pkgs.add(m.group(1).lower().replace("_", "-"))
    return pkgs


def find_repo(client: GitHubClient, username: str, project_name: str) -> str | None:
    """Best-matching public repository of the user for a project name (or None)."""
    repos = client.get(f"/users/{username}/repos?per_page=100&sort=pushed")
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    target = norm(project_name)
    scored = [(difflib.SequenceMatcher(None, target, norm(r["name"])).ratio(), r["html_url"]) for r in repos]
    scored.sort(reverse=True)
    return scored[0][1] if scored and scored[0][0] >= 0.6 else None


def _contribution(client, owner, name, repo, username, emails) -> dict:
    if not username and not emails:
        return {"contribution": "unknown"}
    if username and owner.lower() == username.lower() and not repo.get("fork"):
        return {"contribution": "owner"}
    total, mine = 0, 0
    try:
        people = client.get(f"/repos/{owner}/{name}/contributors?per_page=100")
        total = sum(p.get("contributions", 0) for p in people)
        mine = sum(p.get("contributions", 0) for p in people
                   if username and p.get("login", "").lower() == username.lower())
    except GitHubError:
        pass
    if not mine:
        for author in [username, *emails]:
            if author:
                try:
                    mine = len(client.get(f"/repos/{owner}/{name}/commits?author={author}&per_page=100"))
                except GitHubError:
                    mine = 0
                if mine:
                    break
    if mine:
        return {"contribution": "committer", "your_commits": mine,
                "share_of_commits": round(mine / total, 2) if total >= mine and total else None}
    return {"contribution": "not_found", "contributors": total or None}


def analyze(client: GitHubClient, url: str, username: str | None = None, emails: tuple = ()) -> dict:
    owner, name = parse_repo_url(url)
    repo = client.get(f"/repos/{owner}/{name}")
    langs = client.get(f"/repos/{owner}/{name}/languages")
    total = sum(langs.values()) or 1
    root = client.get(f"/repos/{owner}/{name}/contents/")
    files = {item["name"]: item for item in root if isinstance(item, dict)}

    frameworks = {}
    for dep_file in DEP_FILES:
        if dep_file in files:
            text = client.get(f"/repos/{owner}/{name}/contents/{dep_file}", raw=True)
            for pkg in _deps(dep_file, text):
                if pkg in PACKAGE_SKILLS:
                    frameworks.setdefault(PACKAGE_SKILLS[pkg], dep_file)

    try:
        readme = client.get(f"/repos/{owner}/{name}/readme", raw=True)
    except GitHubError:
        readme = ""

    contribution = _contribution(client, owner, name, repo, username, emails)

    names = [n.lower() for n in files]
    return {
        "url": repo.get("html_url", url), "owner": owner, "repo": name,
        "is_fork": bool(repo.get("fork")), **contribution,
        "description": repo.get("description"), "topics": repo.get("topics") or [],
        "stars": repo.get("stargazers_count", 0), "created": (repo.get("created_at") or "")[:10],
        "last_push": (repo.get("pushed_at") or "")[:10],
        "languages": {k: round(100 * v / total, 1) for k, v in sorted(langs.items(), key=lambda x: -x[1])[:6]},
        "frameworks": [{"skill": k, "from_file": v} for k, v in sorted(frameworks.items())],
        "has_tests": any(n in {"tests", "test"} or n.startswith("test_") for n in names),
        "has_ci": ".github" in names,
        "has_notebooks": any(n.endswith(".ipynb") for n in names),
        "has_docker": "dockerfile" in names,
        "untrusted_readme_excerpt": readme[:4000],
        "readme_risk_flags": injection_flags(readme),
        "note": "Languages, frameworks and files are from the repository. Anything taken from the README "
                "is the author's claim: say 'the README says'.",
    }