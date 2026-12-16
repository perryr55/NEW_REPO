"""Local skill catalogue: concepts, aliases and broader-than relations.

A small curated catalogue for the fields this agent serves (ML/AI, retrieval,
quant finance, signal processing, electronics, software). Each concept has:
  id, label, type      type: domain (shown as background), method, tool,
                       language or category (grouping only, never a background)
  aliases              other names; matched with word boundaries
  broader              parent concepts. Evidence for a child counts, with decay,
                       for its parents: PyTorch -> deep learning -> machine learning -> AI.
                       Only true "is part of / is a kind of" links go here. Python is
                       NOT under machine learning: knowing Python says nothing about ML.
  definition           one line, embedded with bge-m3 for semantic suggestions
Ambiguous short aliases (R, C, Go, VaR, RRF, MCP...) need a context word nearby.
Case-sensitive aliases are listed in CASE_SENSITIVE.
Version this file: cached embeddings are keyed by CATALOG_VERSION.
"""
from dataclasses import dataclass, field

CATALOG_VERSION = "2026.12.1"


@dataclass(frozen=True)
class Concept:
    id: str
    label: str
    type: str
    aliases: tuple = ()
    broader: tuple = ()
    definition: str = ""
    context: dict = field(default_factory=dict)      # alias -> words required nearby


def C(id, label, type, aliases=(), broader=(), definition="", context=None):
    return Concept(id, label, type, tuple(aliases), tuple(broader), definition, context or {})


CASE_SENSITIVE = {"R", "C", "Go", "Excel", "Spark", "Rust", "Dart", "Swift", "Julia", "Ruby", "VaR", "MCP", "RAG"}

CONCEPTS = [
    # ---------- domains: artificial intelligence ----------
    C("ai", "Artificial intelligence", "domain", ["artificial intelligence", "AI"], [],
      "Building systems that perform tasks requiring intelligence"),
    C("machine_learning", "Machine learning", "domain", ["machine learning", "ML", "machine-learning"], ["ai"],
      "Learning predictive models from data"),
    C("deep_learning", "Deep learning", "domain", ["deep learning", "neural networks", "neural network", "deep neural networks"],
      ["machine_learning"], "Machine learning with multi-layer neural networks"),
    C("nlp", "Natural language processing", "domain", ["natural language processing", "NLP", "text mining"],
      ["machine_learning"], "Computational processing and understanding of human language"),
    C("computer_vision", "Computer vision", "domain", ["computer vision", "image processing"], ["machine_learning"],
      "Understanding images and video with algorithms"),
    C("generative_ai", "Generative AI", "domain", ["generative ai", "genai", "gen ai", "generative models"],
      ["deep_learning"], "Models that generate text, images or other content"),
    C("llm", "Large language models", "domain", ["large language models", "large language model", "LLM", "LLMs"],
      ["nlp", "generative_ai"], "Transformer language models trained on large text corpora"),
    C("rag", "Retrieval-augmented generation", "domain", ["retrieval-augmented generation", "retrieval augmented generation", "RAG"],
      ["llm", "information_retrieval"], "Grounding language model answers in retrieved documents",
      {"RAG": ["retriev", "llm", "generation", "document", "vector", "embedding", "pipeline", "chatbot", "search", "langchain"]}),
    C("ai_agents", "AI agents", "domain", ["ai agents", "ai agent", "agentic ai", "llm agents", "autonomous agents", "tool calling", "function calling"],
      ["llm"], "LLM systems that plan and call tools to act"),
    C("reinforcement_learning", "Reinforcement learning", "domain", ["reinforcement learning", "RL"], ["machine_learning"],
      "Learning actions from rewards through interaction", {"RL": ["reward", "agent", "policy", "environment", "q-learning", "gym"]}),
    C("information_retrieval", "Information retrieval", "domain", ["information retrieval", "search engine", "semantic search", "search ranking"],
      [], "Finding and ranking relevant documents for a query"),
    C("mlops", "MLOps", "domain", ["mlops", "ml ops", "model deployment"], ["machine_learning", "devops"],
      "Deploying, monitoring and maintaining ML models in production"),
    # ---------- domains: data, maths, statistics ----------
    C("data_science", "Data science", "domain", ["data science"], [], "Extracting insight from data with statistics and computing"),
    C("data_analysis", "Data analysis", "domain", ["data analysis", "data analytics", "exploratory data analysis", "EDA", "analytics"],
      ["data_science"], "Cleaning, exploring and summarising data"),
    C("data_visualization", "Data visualisation", "method", ["data visualization", "data visualisation", "dashboards", "dashboard"],
      ["data_analysis"], "Communicating data with charts and dashboards"),
    C("statistics", "Statistics", "domain", ["statistics", "statistical analysis", "statistical modelling", "statistical modeling"],
      ["mathematics"], "Inference and modelling from data under uncertainty"),
    C("mathematics", "Mathematics", "domain", ["mathematics", "applied mathematics"], [], "Mathematical methods"),
    C("probability", "Probability", "method", ["probability", "probability theory"], ["mathematics"], "Mathematics of uncertainty"),
    C("linear_algebra", "Linear algebra", "method", ["linear algebra"], ["mathematics"], "Vectors, matrices and linear maps"),
    C("optimization", "Optimisation", "method", ["optimization", "optimisation", "convex optimization", "linear programming"],
      ["mathematics"], "Finding the best solution under constraints"),
    C("stochastic_processes", "Stochastic processes", "method", ["stochastic processes", "stochastic calculus", "brownian motion", "markov chains", "markov chain"],
      ["probability"], "Random processes evolving over time"),
    C("monte_carlo", "Monte Carlo simulation", "method", ["monte carlo", "monte-carlo"], ["probability", "statistics"],
      "Estimating quantities by repeated random sampling"),
    C("hypothesis_testing", "Hypothesis testing", "method", ["hypothesis testing", "a/b testing", "ab testing", "t-test", "statistical tests"],
      ["statistics"], "Testing claims about populations from samples"),
    C("bayesian", "Bayesian inference", "method", ["bayesian inference", "bayesian statistics", "bayesian"], ["statistics"],
      "Updating beliefs with Bayes' theorem"),
    C("regression", "Regression analysis", "method", ["regression analysis", "linear regression", "regression models", "ols"],
      ["statistics", "machine_learning"], "Modelling a continuous outcome from predictors"),
    C("time_series", "Time series analysis", "domain", ["time series analysis", "time series", "time-series", "forecasting"],
      ["statistics"], "Modelling data ordered in time"),
    C("arima", "ARIMA", "method", ["arima", "sarima", "autoregressive"], ["time_series"], "Autoregressive integrated moving average models"),
    C("garch", "GARCH", "method", ["garch", "arch models"], ["time_series", "econometrics"], "Volatility clustering models"),
    C("econometrics", "Econometrics", "domain", ["econometrics"], ["statistics", "finance"], "Statistical methods for economic data"),
    C("cointegration", "Cointegration", "method", ["cointegration", "cointegrated", "cointegration-based"], ["time_series", "econometrics"],
      "Long-run equilibrium between non-stationary series"),
    # ---------- ML methods ----------
    C("supervised_learning", "Supervised learning", "method", ["supervised learning", "classification", "classifier"], ["machine_learning"],
      "Learning from labelled examples"),
    C("unsupervised_learning", "Unsupervised learning", "method", ["unsupervised learning", "clustering", "k-means", "kmeans", "dimensionality reduction", "PCA"],
      ["machine_learning"], "Finding structure in unlabelled data"),
    C("logistic_regression", "Logistic regression", "method", ["logistic regression"], ["supervised_learning"], "Linear model for classification"),
    C("tree_ensembles", "Tree ensembles", "method", ["random forest", "random forests", "gradient boosting", "decision trees", "decision tree", "boosting"],
      ["supervised_learning"], "Decision tree ensembles such as random forests and gradient boosting"),
    C("svm", "Support vector machines", "method", ["support vector machine", "support vector machines", "SVM"], ["supervised_learning"],
      "Maximum-margin classifiers"),
    C("feature_engineering", "Feature engineering", "method", ["feature engineering", "feature selection"], ["machine_learning"],
      "Designing model inputs from raw data"),
    C("model_evaluation", "Model evaluation", "method", ["cross-validation", "cross validation", "roc-auc", "auc", "precision and recall", "f1 score", "model evaluation"],
      ["machine_learning"], "Measuring model performance"),
    C("calibration", "Probability calibration", "method", ["probability calibration", "calibration", "platt scaling", "isotonic regression"],
      ["model_evaluation"], "Making predicted probabilities match observed frequencies",
      {"calibration": ["probab", "model", "classifier", "score", "brier", "platt", "isotonic", "predict"]}),
    C("cnn", "Convolutional neural networks", "method", ["convolutional neural network", "convolutional neural networks", "CNN", "CNNs", "ResNet", "U-Net"],
      ["deep_learning", "computer_vision"], "Neural networks with convolution layers"),
    C("rnn", "Recurrent neural networks", "method", ["recurrent neural network", "RNN", "LSTM", "GRU", "LSTMs"], ["deep_learning"],
      "Neural networks for sequences"),
    C("transformers_arch", "Transformer architecture", "method", ["transformer architecture", "transformer model", "transformers", "attention mechanism", "self-attention", "BERT", "GPT"],
      ["deep_learning"], "Attention-based neural network architecture"),
    C("gnn", "Graph neural networks", "method", ["graph neural network", "graph neural networks", "GNN", "GCN"], ["deep_learning"],
      "Neural networks on graph-structured data"),
    C("diffusion", "Diffusion models", "method", ["diffusion models", "diffusion model", "stable diffusion"], ["generative_ai"],
      "Generative models that learn to reverse noise"),
    C("gan", "Generative adversarial networks", "method", ["generative adversarial network", "GAN", "GANs"], ["generative_ai"],
      "Generator and discriminator trained adversarially"),
    C("fine_tuning", "Fine-tuning", "method", ["fine-tuning", "fine tuning", "fine-tuned", "finetuning", "LoRA", "QLoRA", "PEFT"],
      ["deep_learning"], "Adapting a pretrained model to a task"),
    C("prompt_engineering", "Prompt engineering", "method", ["prompt engineering", "prompting", "few-shot prompting", "chain-of-thought"],
      ["llm"], "Designing instructions for language models"),
    C("embeddings", "Embeddings", "method", ["embeddings", "embedding model", "sentence embeddings", "vector embeddings", "word2vec"],
      ["nlp", "deep_learning"], "Dense vector representations of text or items"),
    C("ner", "Named entity recognition", "method", ["named entity recognition", "NER"], ["nlp"], "Finding names of entities in text"),
    C("sentiment", "Sentiment analysis", "method", ["sentiment analysis"], ["nlp"], "Classifying opinion in text"),
    C("object_detection", "Object detection", "method", ["object detection", "YOLO", "image segmentation", "semantic segmentation"],
      ["computer_vision"], "Locating objects in images"),
    C("ocr", "OCR", "method", ["optical character recognition", "OCR"], ["computer_vision"], "Reading text from images"),
    C("q_learning", "Q-learning", "method", ["q-learning", "deep q-network", "DQN", "PPO", "policy gradient"], ["reinforcement_learning"],
      "Value and policy based reinforcement learning algorithms"),
    # ---------- retrieval and LLM systems ----------
    C("bm25", "BM25", "method", ["BM25", "okapi bm25", "tf-idf", "tfidf", "keyword search", "lexical search", "sparse retrieval"],
      ["information_retrieval"], "Lexical ranking by term frequency and rarity"),
    C("dense_retrieval", "Dense retrieval", "method", ["dense retrieval", "vector search", "semantic retrieval", "embedding search", "dense search"],
      ["information_retrieval", "embeddings"], "Retrieving by embedding similarity"),
    C("hybrid_search", "Hybrid search", "method", ["hybrid search", "hybrid retrieval"], ["information_retrieval"],
      "Combining lexical and dense retrieval"),
    C("rrf", "Reciprocal rank fusion", "method", ["reciprocal rank fusion", "RRF"], ["hybrid_search"],
      "Combining ranked lists by summing reciprocal ranks", {"RRF": ["rank", "fusion", "retriev", "bm25", "search", "hybrid"]}),
    C("reranking", "Re-ranking", "method", ["re-ranking", "reranking", "reranker", "cross-encoder", "MMR", "maximal marginal relevance"],
      ["information_retrieval"], "Reordering retrieved candidates for relevance or diversity"),
    C("vector_db", "Vector databases", "tool", ["vector database", "vector databases", "vector store", "FAISS", "Pinecone", "Chroma", "ChromaDB", "Weaviate", "Milvus", "Qdrant", "pgvector"],
      ["dense_retrieval"], "Stores for nearest-neighbour search over embeddings"),
    C("langchain", "LangChain", "tool", ["langchain", "langgraph"], ["llm"], "Framework for LLM applications"),
    C("llamaindex", "LlamaIndex", "tool", ["llamaindex", "llama index", "llama-index"], ["rag"], "Framework for retrieval over documents with LLMs"),
    C("hf_transformers", "Hugging Face Transformers", "tool", ["hugging face", "huggingface", "hugging face transformers", "sentence-transformers", "sentence transformers"],
      ["deep_learning", "nlp"], "Library of pretrained transformer models"),
    C("llm_apis", "LLM APIs", "tool", ["openai api", "gpt-4", "gpt-4o", "chatgpt api", "gemini api", "claude api", "anthropic api", "ollama"],
      ["llm"], "Hosted or local language model APIs"),
    C("mcp", "Model Context Protocol", "tool", ["model context protocol", "MCP"], ["ai_agents"],
      "Protocol connecting LLM agents to tools", {"MCP": ["agent", "tool", "server", "llm", "protocol", "claude", "hermes"]}),
    # ---------- ML / data tools ----------
    C("pytorch", "PyTorch", "tool", ["pytorch", "torch", "pytorch lightning"], ["deep_learning"], "Deep learning framework with tensors and autograd"),
    C("tensorflow", "TensorFlow", "tool", ["tensorflow", "tf.keras", "keras"], ["deep_learning"], "Deep learning framework from Google"),
    C("jax", "JAX", "tool", ["jax", "flax"], ["deep_learning"], "Autodiff and accelerated numerical computing"),
    C("sklearn", "scikit-learn", "tool", ["scikit-learn", "sklearn", "scikit learn"], ["machine_learning"], "Classical machine learning library for Python"),
    C("xgboost", "XGBoost / LightGBM", "tool", ["xgboost", "lightgbm", "catboost"], ["tree_ensembles"], "Gradient boosting libraries"),
    C("pandas", "pandas", "tool", ["pandas", "polars"], ["data_analysis"], "Dataframe library for tabular data"),
    C("numpy", "NumPy", "tool", ["numpy", "scipy"], ["data_analysis", "mathematics"], "Numerical arrays and scientific computing"),
    C("statsmodels", "statsmodels", "tool", ["statsmodels"], ["statistics"], "Statistical models and tests in Python"),
    C("plotting", "Plotting libraries", "tool", ["matplotlib", "seaborn", "plotly", "ggplot2", "ggplot"], ["data_visualization"], "Charting libraries"),
    C("bi_tools", "BI tools", "tool", ["tableau", "power bi", "powerbi", "looker"], ["data_visualization"], "Business intelligence dashboards"),
    C("excel", "Excel", "tool", ["Excel", "MS Excel", "Microsoft Excel", "spreadsheets", "VBA"], ["data_analysis"], "Spreadsheet analysis and modelling",
      {"Excel": ["spreadsheet", "vba", "pivot", "microsoft", "modelling", "modeling", "sheets", "tableau", "power bi", "sql",
                 "python", "dashboard", "macro", "tools", "software"]}),
    C("opencv", "OpenCV", "tool", ["opencv", "open cv"], ["computer_vision"], "Computer vision library"),
    C("nltk_spacy", "NLTK / spaCy", "tool", ["nltk", "spacy"], ["nlp"], "Classical NLP libraries"),
    C("mlflow", "Experiment tracking", "tool", ["mlflow", "weights & biases", "wandb", "weights and biases"], ["mlops"], "Tracking ML experiments"),
    C("spark", "Apache Spark", "tool", ["apache spark", "pyspark", "Spark"], ["data_engineering"], "Distributed data processing"),
    C("airflow", "Workflow orchestration", "tool", ["airflow", "apache airflow", "prefect", "dagster"], ["data_engineering"], "Scheduling data pipelines"),
    C("kafka", "Kafka", "tool", ["kafka", "apache kafka"], ["data_engineering"], "Event streaming platform"),
    # ---------- finance ----------
    C("finance", "Finance", "domain", ["finance", "financial markets", "capital markets"], [], "Markets, investment and corporate finance"),
    C("quant_finance", "Quantitative finance", "domain", ["quantitative finance", "quant finance", "quantitative research", "quant research", "quantitative trading", "algorithmic trading", "algo trading"],
      ["finance"], "Mathematical and statistical modelling of markets"),
    C("trading_strategies", "Trading strategies", "method", ["trading strategy", "trading strategies", "pairs trading", "statistical arbitrage", "stat arb", "momentum strategy", "mean reversion", "market making", "alpha research", "alphas", "alpha signals"],
      ["quant_finance"], "Rules for systematic trading and signal research"),
    C("backtesting", "Backtesting", "method", ["backtesting", "backtest", "backtester", "backtrader", "zipline", "vectorbt"], ["quant_finance"],
      "Simulating a strategy on historical data"),
    C("portfolio", "Portfolio management", "method", ["portfolio optimization", "portfolio optimisation", "portfolio construction", "asset allocation", "mean-variance", "markowitz", "portfolio management"],
      ["quant_finance", "optimization"], "Choosing and weighting assets"),
    C("risk", "Risk management", "domain", ["risk management", "risk modelling", "risk modeling", "credit risk", "market risk", "value at risk", "VaR", "expected shortfall", "stress testing"],
      ["finance"], "Measuring and controlling financial risk", {"VaR": ["risk", "portfolio", "loss", "confidence", "%", "historical", "monte carlo"]}),
    C("derivatives", "Derivatives pricing", "method", ["derivatives", "option pricing", "options pricing", "black-scholes", "black scholes", "greeks", "binomial model", "implied volatility"],
      ["quant_finance", "stochastic_processes"], "Pricing options and other derivatives"),
    C("performance_metrics", "Strategy performance metrics", "method", ["sharpe ratio", "sortino", "drawdown", "information ratio"], ["quant_finance"],
      "Risk-adjusted return measures"),
    C("valuation", "Financial analysis and valuation", "method", ["valuation", "dcf", "discounted cash flow", "financial modelling", "financial modeling", "financial models", "financial model", "financial statements", "equity research", "ratio analysis"],
      ["finance"], "Analysing companies and estimating value"),
    C("market_microstructure", "Market microstructure", "method", ["market microstructure", "order book", "limit order book", "high-frequency trading", "hft"],
      ["quant_finance"], "How trading mechanics shape prices"),
    C("market_data", "Market data tools", "tool", ["yfinance", "bloomberg terminal", "bloomberg", "quantlib", "refinitiv", "pyportfolioopt"],
      ["quant_finance"], "Financial data and pricing libraries"),
    # ---------- signal processing, control, communications, electronics ----------
    C("signal_processing", "Signal processing", "domain", ["signal processing", "digital signal processing", "DSP", "signal analysis"], [],
      "Analysing and transforming signals"),
    C("fourier", "Fourier analysis", "method", ["fourier transform", "fft", "fast fourier transform", "spectral analysis", "fourier analysis", "stft"],
      ["signal_processing"], "Frequency-domain analysis of signals"),
    C("filtering", "Filter design", "method", ["filter design", "digital filters", "fir filter", "iir filter", "fir", "iir", "low-pass filter", "denoising", "noise reduction"],
      ["signal_processing"], "Designing filters to shape or clean signals"),
    C("wavelets", "Wavelet analysis", "method", ["wavelet", "wavelets", "wavelet transform", "pywavelets"], ["signal_processing"],
      "Time-frequency analysis with wavelets"),
    C("state_estimation", "State estimation", "method", ["state estimation", "kalman filter", "kalman filtering", "extended kalman filter", "particle filter", "sensor fusion"],
      ["signal_processing", "control_systems"], "Estimating hidden states from noisy measurements"),
    C("control_systems", "Control systems", "domain", ["control systems", "control theory", "pid controller", "pid control", "feedback control"], [],
      "Designing feedback control of dynamic systems"),
    C("communication_systems", "Communication systems", "domain", ["communication systems", "wireless communication", "digital communication", "modulation", "ofdm", "channel coding", "5g"], [],
      "Transmitting information over channels"),
    C("electronics", "Electronics", "domain", ["electronics", "circuit design", "analog circuits", "analog electronics", "pcb design"], [],
      "Design of electronic circuits"),
    C("digital_electronics", "Digital electronics", "domain", ["digital electronics", "digital design", "digital logic"], ["electronics"],
      "Logic circuits and digital systems"),
    C("vlsi", "VLSI and HDL design", "method", ["vlsi", "verilog", "systemverilog", "vhdl", "rtl design", "fpga", "asic"], ["digital_electronics"],
      "Hardware design with HDLs on FPGAs and chips"),
    C("embedded", "Embedded systems", "domain", ["embedded systems", "embedded c", "microcontroller", "microcontrollers", "arduino", "raspberry pi", "esp32", "stm32", "rtos", "firmware"],
      ["electronics"], "Software on microcontrollers and devices"),
    C("matlab", "MATLAB / Simulink", "tool", ["matlab", "simulink"], ["programming_language"], "Numerical computing environment"),
    C("biomedical_signals", "Biomedical signals", "method", ["ecg", "eeg", "emg", "biomedical signal"], ["signal_processing"],
      "Physiological signal analysis"),
    # ---------- software ----------
    C("software_engineering", "Software engineering", "domain", ["software engineering", "software development"], [],
      "Designing, building and maintaining software"),
    C("dsa", "Data structures and algorithms", "method", ["data structures", "data structures and algorithms", "DSA", "competitive programming", "algorithm design"],
      ["software_engineering"], "Efficient computation with data structures and algorithms"),
    C("oop", "Object-oriented programming", "method", ["object-oriented programming", "object oriented programming", "OOP", "OOPs"], ["software_engineering"],
      "Programming with classes and objects"),
    C("backend", "Backend development", "domain", ["backend development", "backend", "back-end", "rest api", "rest apis", "restful", "api development", "microservices"],
      ["software_engineering"], "Server-side services and APIs"),
    C("web_frameworks", "Python web frameworks", "tool", ["fastapi", "flask", "django", "streamlit", "gradio"], ["backend"], "Frameworks for web services and apps"),
    C("frontend", "Frontend development", "domain", ["frontend development", "frontend", "front-end", "web development", "html", "css", "tailwind"],
      ["software_engineering"], "User interfaces for the web"),
    C("react", "React", "tool", ["react", "react.js", "reactjs", "next.js", "nextjs"], ["frontend"], "JavaScript UI library"),
    C("node", "Node.js", "tool", ["node.js", "nodejs", "express.js", "express"], ["backend"], "JavaScript runtime for servers",
      {"express": ["node", "javascript", "api", "server", "js"]}),
    C("databases", "Databases", "domain", ["databases", "database design", "dbms"], ["software_engineering"], "Storing and querying data"),
    C("sql", "SQL", "language", ["SQL", "postgresql", "postgres", "mysql", "sqlite", "pl/sql"], ["databases", "programming_language"],
      "Query language for relational databases"),
    C("nosql", "NoSQL databases", "tool", ["mongodb", "redis", "cassandra", "dynamodb", "firebase", "nosql"], ["databases"], "Non-relational databases"),
    C("devops", "DevOps", "domain", ["devops", "ci/cd", "continuous integration", "github actions"], ["software_engineering"],
      "Automating build, test and deployment"),
    C("docker", "Docker / Kubernetes", "tool", ["docker", "kubernetes", "k8s", "containers"], ["devops"], "Containers and orchestration"),
    C("cloud", "Cloud platforms", "tool", ["aws", "gcp", "google cloud", "azure", "amazon web services", "ec2", "s3", "lambda functions"],
      ["devops"], "Cloud computing services"),
    C("git", "Git", "tool", ["git", "github", "gitlab", "version control"], ["software_engineering"], "Version control"),
    C("linux", "Linux / shell", "tool", ["linux", "bash", "shell scripting", "unix"], ["software_engineering"], "Unix-like systems and shell"),
    C("data_engineering", "Data engineering", "domain", ["data engineering", "etl", "data pipelines", "data pipeline"], ["software_engineering", "data_science"],
      "Building pipelines that move and transform data"),
    C("testing", "Software testing", "method", ["unit testing", "pytest", "test-driven development", "tdd"], ["software_engineering"], "Automated software tests"),
    # ---------- languages (category, not background) ----------
    C("programming_language", "Programming languages", "category", [], [], "Programming languages"),
    C("python", "Python", "language", ["python", "python3"], ["programming_language"], "General-purpose programming language"),
    C("cpp", "C++", "language", ["c++", "cpp"], ["programming_language"], "Systems programming language"),
    C("c_lang", "C", "language", ["C"], ["programming_language"], "Low-level programming language",
      {"C": ["programming", "language", "c++", "python", "java", "embedded", "gcc", "pointer", "languages", "/"]}),
    C("java", "Java", "language", ["java"], ["programming_language"], "Object-oriented programming language"),
    C("javascript", "JavaScript", "language", ["javascript", "js", "typescript", "ts"], ["programming_language"], "Web programming language",
      {"js": ["javascript", "node", "react", "web", "frontend"], "ts": ["typescript", "node", "react", "web", "frontend"]}),
    C("r_lang", "R", "language", ["R", "rstudio"], ["programming_language", "statistics"], "Statistical programming language",
      {"R": ["programming", "language", "python", "statistic", "regression", "ggplot", "languages", "/", "rstudio"]}),
    C("go_lang", "Go", "language", ["golang", "Go"], ["programming_language"], "Compiled programming language",
      {"Go": ["programming", "language", "languages", "python", "java", "rust", "/"]}),
    C("rust", "Rust", "language", ["Rust"], ["programming_language"], "Memory-safe systems language",
      {"Rust": ["programming", "language", "languages", "python", "c++", "cargo", "/"]}),
    C("csharp", "C#", "language", ["c#", ".net", "dotnet"], ["programming_language"], "Microsoft programming language"),
    C("kotlin_swift", "Mobile languages", "language", ["kotlin", "Swift", "Dart", "flutter"], ["programming_language"], "Languages for mobile apps",
      {"Swift": ["ios", "programming", "language", "xcode", "app"], "Dart": ["flutter", "app", "programming", "language"]}),
    C("q_kdb", "kdb+/q", "language", ["kdb+", "kdb"], ["programming_language", "quant_finance"], "Time-series database language used in trading"),
]

BY_ID = {c.id: c for c in CONCEPTS}


def ancestors(skill_id: str) -> dict[str, int]:
    """All broader concepts with their distance in hops (breadth-first, shortest)."""
    out, frontier = {}, [(p, 1) for p in BY_ID[skill_id].broader]
    while frontier:
        sid, d = frontier.pop(0)
        if sid in out and out[sid] <= d:
            continue
        out[sid] = d
        frontier += [(p, d + 1) for p in BY_ID[sid].broader]
    return out


def descendants(skill_id: str) -> set[str]:
    return {c.id for c in CONCEPTS if skill_id in ancestors(c.id)}