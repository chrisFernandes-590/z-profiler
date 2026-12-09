from app.rate_limiter.algorithms.token_bucket import TokenBucket

from .openai_compatible_api import OpenAICompatibleProvider


class NvidiaNimProvider(OpenAICompatibleProvider):
    DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str | None = None,
        *,
        requests_per_minute: int | None = None,
        **kw,
    ):
        rate_limiter = (
            TokenBucket(requests_per_minute)
            if requests_per_minute is not None
            else None
        )
        super().__init__(
            base_url or self.DEFAULT_BASE_URL,
            api_key,
            model,
            rate_limiter=rate_limiter,
            **kw,
        )


class OllamaProvider(OpenAICompatibleProvider):
    """Local models: nothing leaves your PC."""

    def __init__(self, model: str, base_url: str = "http://localhost:11434/v1", **kw):
        super().__init__(base_url, "ollama", model, **kw)  # key is ignored by Ollama
