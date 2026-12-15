"""Configuração central lida de variáveis de ambiente (ou arquivo .env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env = BASE_DIR / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()


@dataclass(frozen=True)
class Settings:
    secret_key: str = os.getenv("SECRET_KEY", "dev-secret-change-me")
    database_url: str = (os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'storage' / 'ecoa.db'}")
                         .replace("postgres://", "postgresql+psycopg://", 1)
                         .replace("postgresql://", "postgresql+psycopg://", 1))
    storage_dir: Path = Path(os.getenv("STORAGE_DIR", str(BASE_DIR / "storage" / "files"))).resolve()
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    ai_model: str = os.getenv("AI_MODEL", "claude-opus-5-5")
    ai_effort: str = os.getenv("AI_EFFORT", "high")
    ig_token: str = os.getenv("IG_GRAPH_TOKEN", "")
    ig_business_id: str = os.getenv("IG_BUSINESS_ACCOUNT_ID", "")
    ig_version: str = os.getenv("IG_GRAPH_VERSION", "v23.0")
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "300"))

    @property
    def ai_enabled(self) -> bool:
        # Também aceita credenciais resolvidas pelo SDK (ANTHROPIC_AUTH_TOKEN / perfil `ant auth login`).
        return bool(self.anthropic_api_key or os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("AI_FORCE_ENABLED"))

    @property
    def instagram_enabled(self) -> bool:
        return bool(self.ig_token and self.ig_business_id)


settings = Settings()
settings.storage_dir.mkdir(parents=True, exist_ok=True)
