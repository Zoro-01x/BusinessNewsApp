"""Central configuration loader for Wordds."""

from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "config.yaml"
DATA_DIR = BASE_DIR / "data"
FRONTEND_DIR = BASE_DIR / "frontend"
PROMPTS_DIR = BASE_DIR / "prompts"

DEFAULT_CONFIG: Dict[str, Any] = {
    "app": {
        "name": "Wordds",
        "version": "0.1.0",
        "description": "Business news in 60 wordds. Updated automatically for busy people.",
        "host": "0.0.0.0",
        "port": 8000,
    },
    "database": {
        "path": "data/businessnews.db",
    },
    "ingestion": {
        "poll_interval_minutes": 10,
        "request_timeout": 15,
        "user_agent": "BusinessNewsApp/0.1 (contact@businessnewsapp.local)",
    },
    "summarization": {
        "provider": "mock",
        "model_path": "",
        "llm_binary": "llama-cli",
        "max_words": 60,
        "temperature": 0.3,
    },
    "moderation": {
        "auto_approve": True,
        "require_review": True,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config() -> Dict[str, Any]:
    """Load config/config.yaml merged over safe defaults."""
    if not CONFIG_PATH.exists():
        return _deep_merge(DEFAULT_CONFIG, {})
    try:
        import yaml

        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            return _deep_merge(DEFAULT_CONFIG, {})
        return _deep_merge(DEFAULT_CONFIG, raw)
    except Exception:
        return _deep_merge(DEFAULT_CONFIG, {})


def get_section(name: str) -> Dict[str, Any]:
    """Return one top-level configuration section."""
    return dict(load_config().get(name) or {})
