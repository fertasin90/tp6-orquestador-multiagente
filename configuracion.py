"""Configuración privada del TP6, sin heredar claves de otros proyectos."""

from pathlib import Path
import re

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseModel):
    """Contrato de configuración; la clave se excluye de repr y de model_dump."""

    model_config = ConfigDict(extra="forbid")

    api_key: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    model: str = "gpt-4o-mini"
    checkpoints_db: str = "data/checkpoints.db"
    max_supervisor_rounds: int = Field(default=6, ge=1, le=12)
    max_refinements_per_agent: int = Field(default=1, ge=0, le=2)
    recursion_limit: int = Field(default=20, ge=1, le=60)
    max_specialist_context_chars: int = Field(default=12000, ge=1000, le=30000)

    @field_validator("model")
    @classmethod
    def comprobar_modelo(cls, valor: str) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,80}", valor) or valor.startswith("sk-"):
            raise ValueError("El nombre del modelo no es válido.")
        return valor

    @property
    def checkpoint_path(self) -> Path:
        """Las rutas relativas parten de TP6, aunque la terminal esté en otra carpeta."""
        return (BASE_DIR / self.checkpoints_db).resolve()

    @model_validator(mode="after")
    def comprobar_ruta_memoria(self):
        ruta = self.checkpoint_path
        if not ruta.is_relative_to(BASE_DIR) or ruta.suffix not in {".db", ".sqlite", ".sqlite3"}:
            raise ValueError("CHECKPOINTS_DB debe ser una base SQLite dentro de TP6.")
        return self


def load_settings() -> Settings:
    """Lee solo TP6/.env. No imprime secretos ni realiza llamadas a servicios."""
    valores = dotenv_values(BASE_DIR / ".env", interpolate=False)
    return Settings(
        api_key=valores.get("OPENAI_API_KEY") or "",
        model=valores.get("OPENAI_MODEL") or "gpt-4o-mini",
        checkpoints_db=valores.get("CHECKPOINTS_DB") or "data/checkpoints.db",
        max_supervisor_rounds=valores.get("MAX_SUPERVISOR_ROUNDS") or 6,
        max_refinements_per_agent=valores.get("MAX_REFINEMENTS_PER_AGENT") or 1,
        recursion_limit=valores.get("RECURSION_LIMIT") or 20,
        max_specialist_context_chars=valores.get("MAX_SPECIALIST_CONTEXT_CHARS") or 12000,
    )
