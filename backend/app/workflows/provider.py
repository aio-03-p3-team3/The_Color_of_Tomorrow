"""External agent and embedding requests outside game transactions."""

from openai import AsyncOpenAI

from app.settings import Settings

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536


class GameProvider:
    """Run configured OpenAI calls and keep deterministic text fallbacks available."""

    def __init__(self, settings: Settings) -> None:
        """Create one client for the worker process."""
        self.model = settings.openai_model
        self.embedding_model = settings.openai_embedding_model
        self.client = (
            AsyncOpenAI(
                api_key=settings.openai_api_key.get_secret_value(), timeout=20, max_retries=0
            )
            if settings.openai_api_key
            else None
        )

    @property
    def embeddings_available(self) -> bool:
        """Enable embedding calls when a compatible provider is configured."""
        return self.client is not None and self.embedding_model == EMBEDDING_MODEL

    async def embedding(self, text: str) -> list[float]:
        """Embed one game memory or one recall query."""
        if self.client is None or not self.embeddings_available:
            message = "The embedding provider is unavailable"
            raise ValueError(message)
        result = await self.client.embeddings.create(
            model=EMBEDDING_MODEL,
            dimensions=EMBEDDING_DIMENSIONS,
            input=text,
        )
        return result.data[0].embedding

    async def text(
        self,
        instructions: str,
        content: str,
        fallback: str,
        *,
        max_tokens: int = 450,
    ) -> str:
        """Generate a brief authored-game response from validated context."""
        if self.client is None or not self.model:
            return fallback
        response = await self.client.responses.create(
            model=self.model,
            instructions=instructions,
            input=content,
            max_output_tokens=max_tokens,
        )
        return response.output_text.strip() or fallback

    async def close(self) -> None:
        """Close the HTTP connection pool."""
        if self.client:
            await self.client.close()
