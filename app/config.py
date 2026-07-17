import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{BASE_DIR / 'ct200.db'}")

# "Well-justified JSON store" standing in for MongoDB -- see APPROACH.md
# section "Why a JSON store instead of MongoDB".
NOSQL_STORE_DIR = Path(os.environ.get("NOSQL_STORE_DIR", BASE_DIR / "nosql_store"))
NOSQL_STORE_DIR.mkdir(exist_ok=True)
GENERATIONS_FILE = NOSQL_STORE_DIR / "generations.json"

# LLM provider selection: "groq" (default) | "openai" | "anthropic"
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "groq")

# Groq (free, fast — default)
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")

# OpenAI
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o")

# Anthropic (fallback)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")

LLM_MAX_RETRIES = int(os.environ.get("LLM_MAX_RETRIES", "2"))

DATA_DIR = BASE_DIR / "data"
