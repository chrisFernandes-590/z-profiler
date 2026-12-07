from .openai_compatible_api import OpenAICompatibleProvider


class NvidiaNimProvider(OpenAICompatibleProvider):
    DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"

    def __init__(self, api_key: str, model: str, base_url: str | None = None, **kw):
        super().__init__(base_url or self.DEFAULT_BASE_URL, api_key, model, **kw)


class OllamaProvider(OpenAICompatibleProvider):
    """Local models: nothing leaves your PC."""

    def __init__(self, model: str, base_url: str = "http://localhost:11434/v1", **kw):
        super().__init__(base_url, "ollama", model, **kw)  # key is ignored by Ollama
