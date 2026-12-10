"""External agent requests outside game transactions."""

from openai import AsyncOpenAI

from app.settings import Settings


class GameProvider:
    """Run configured OpenAI calls and keep deterministic text fallbacks available."""

    def __init__(self, settings: Settings) -> None:
        """Create one client for the worker process."""
        self.model = settings.openai_model
        self.client = (
            AsyncOpenAI(
                api_key=settings.openai_api_key.get_secret_value(), timeout=20, max_retries=0
            )
            if settings.openai_api_key
            else None
        )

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
