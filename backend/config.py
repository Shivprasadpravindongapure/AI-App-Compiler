"""
config.py — Central configuration loaded from environment variables.

Environment variables
─────────────────────
  LLM_PROVIDER        gemini | openai                        (default: gemini)
  GEMINI_API_KEY      Google Gemini API key
  OPENAI_API_KEY      OpenAI API key
  MODEL_NAME          Override default model name            (optional)
  LLM_TEMPERATURE     Sampling temperature 0.0–1.0           (default: 0.2)
  LLM_MAX_TOKENS      Max output tokens                      (default: 8192)

  DATABASE_URL        SQLite path                            (default: sqlite:///./ai_compiler.db)
  HOST                Bind host                              (default: 0.0.0.0)
  PORT                Bind port                              (default: 8000)
  CORS_ORIGINS        Comma-separated allowed origins
  MAX_REPAIR_ATTEMPTS Max repair iterations per compile      (default: 3)
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ── AI / LLM ──────────────────────────────────────────────────────────────────
LLM_PROVIDER: str      = os.getenv("LLM_PROVIDER", "gemini").lower().strip()
GEMINI_API_KEY: str    = os.getenv("GEMINI_API_KEY", "")
OPENAI_API_KEY: str    = os.getenv("OPENAI_API_KEY", "")
MODEL_NAME: str        = os.getenv("MODEL_NAME", "")       # empty → provider default
LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.2"))
LLM_MAX_TOKENS: int    = int(os.getenv("LLM_MAX_TOKENS", "8192"))

# Backward-compat aliases (used by old pipeline files before rename)
AI_PROVIDER    = LLM_PROVIDER
GEMINI_MODEL   = MODEL_NAME or "gemini-1.5-pro"
OPENAI_MODEL   = MODEL_NAME or "gpt-4o"

# ── Database ──────────────────────────────────────────────────────────────────
DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./ai_compiler.db")

# ── Server ────────────────────────────────────────────────────────────────────
HOST: str  = os.getenv("HOST", "0.0.0.0")
PORT: int  = int(os.getenv("PORT", "8000"))
_cors_env = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000")
CORS_ORIGINS: list[str] = ["*"] if _cors_env.strip() == "*" else [o.strip() for o in _cors_env.split(",")]

# ── Pipeline tuning ───────────────────────────────────────────────────────────
MAX_REPAIR_ATTEMPTS: int = int(os.getenv("MAX_REPAIR_ATTEMPTS", "3"))


def validate_config() -> None:
    """
    Raise early on startup if critical env vars are missing.
    Called from FastAPI lifespan hook in main.py.
    """
    if LLM_PROVIDER == "gemini" and not GEMINI_API_KEY:
        raise EnvironmentError(
            "LLM_PROVIDER is set to 'gemini' but GEMINI_API_KEY is not set. "
            "Add it to your .env file."
        )
    if LLM_PROVIDER == "openai" and not OPENAI_API_KEY:
        raise EnvironmentError(
            "LLM_PROVIDER is set to 'openai' but OPENAI_API_KEY is not set. "
            "Add it to your .env file."
        )
    if LLM_PROVIDER not in ("gemini", "openai"):
        raise EnvironmentError(
            f"LLM_PROVIDER='{LLM_PROVIDER}' is not supported. "
            "Use 'gemini' or 'openai'."
        )
