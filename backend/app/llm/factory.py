import os

from dotenv import load_dotenv

from .base import LLMProvider
from .openai_compatible_api import OpenAICompatibleProvider
from .providers import NvidiaNimProvider, OllamaProvider

# To add a provider: write a class, then add one line here.
BUILDERS = {
    "nvidia": lambda: NvidiaNimProvider(
        api_key=os.environ["LLM_API_KEY"],
        model=os.environ["LLM_MODEL"],
        requests_per_minute=int(os.getenv("NVIDIA_REQUESTS_PER_MINUTE", "0")) or None,
    ),
    "ollama": lambda: OllamaProvider(model=os.environ["LLM_MODEL"]),
    "openai_compatible": lambda: OpenAICompatibleProvider(
        os.environ["LLM_BASE_URL"], os.environ["LLM_API_KEY"], os.environ["LLM_MODEL"]
    ),
}


def get_provider(name: str | None = None) -> LLMProvider:
    load_dotenv()
    name = (name or os.getenv("LLM_PROVIDER", "nvidia")).lower()
    if name not in BUILDERS:
        raise ValueError(f"Unknown LLM_PROVIDER '{name}'. Options: {list(BUILDERS)}")
    return BUILDERS[name]()


def get_vision_provider() -> LLMProvider | None:
    model = os.getenv("VISION_MODEL", "").strip()
    if not model:
        return None
    key = os.getenv("VISION_API_KEY")
    if not key and os.getenv("LLM_PROVIDER", "nvidia").lower() == "nvidia":
        key = os.getenv("LLM_API_KEY")
    if not key:
        raise RuntimeError("Set VISION_API_KEY to an NVIDIA key when using a separate text provider.")
    return NvidiaNimProvider(
        api_key=key,
        model=model,
        requests_per_minute=int(os.getenv("NVIDIA_REQUESTS_PER_MINUTE", "0")) or None,
    )
