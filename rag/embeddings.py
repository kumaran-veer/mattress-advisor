from openai import OpenAI
from rag.config import Settings

class Embedder:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = OpenAI()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        result = self.client.embeddings.create(
            model=self.settings.embedding_model,
            dimensions=self.settings.embedding_dimensions,
            input=texts,
        )
        return [item.embedding for item in sorted(result.data, key=lambda item: item.index)]
