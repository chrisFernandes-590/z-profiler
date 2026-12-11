import re

from .chat_search import finalize_document_answer, needs_citation_retry
from .web_search import WEB_CITATION, web_sources

_MARKDOWN_WEB_CITATION = re.compile(r"(?<!!)\[(W[0-9]+)\]\([^\n)]*\)")


def needs_source_retry(answer: str, evidence: list[dict]) -> bool:
    sources = web_sources(evidence)
    if sources:
        return not any(identifier in sources for identifier in WEB_CITATION.findall(answer))
    return needs_citation_retry(answer, evidence)


def finalize_answer(answer: str, evidence: list[dict]) -> tuple[str, list[dict]]:
    available = web_sources(evidence)
    cited: dict[str, dict] = {}

    def resolve(match: re.Match[str]) -> str:
        identifier = match.group(1)
        if identifier not in available:
            return ""
        cited[identifier] = available[identifier]
        return match.group()

    answer = _MARKDOWN_WEB_CITATION.sub(r"[\1]", answer)
    answer = WEB_CITATION.sub(resolve, answer)
    if available and not cited:
        return "I found web results, but couldn’t produce a cited answer from them.", []

    answer, documents = finalize_document_answer(answer, evidence, has_web_citations=bool(cited))
    return answer, [*documents, *cited.values()]
