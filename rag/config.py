import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Settings:
    database_url: str
    embedding_model: str
    embedding_dimensions: int
    chunk_target_tokens: int
    chunk_overlap_tokens: int
    top_k: int


def get_settings() -> Settings:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        raise RuntimeError("Set DATABASE_URL in .env")
    return Settings(
        database_url=url,
        embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
        embedding_dimensions=int(os.getenv("EMBEDDING_DIMENSIONS", "1536")),
        chunk_target_tokens=int(os.getenv("CHUNK_TARGET_TOKENS", "500")),
        chunk_overlap_tokens=int(os.getenv("CHUNK_OVERLAP_TOKENS", "60")),
        top_k=int(os.getenv("TOP_K", "4")),
    )
