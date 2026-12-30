"""Which configured model powers the orchestrator and each advisor."""

from __future__ import annotations

from typing import Any, Dict, List

from app.config import get_settings
from app.core import bootstrap


def configured_options() -> List[Dict[str, str]]:
    settings = get_settings()
    options: List[Dict[str, str]] = []
    if settings.llm.vllm.model_id or settings.llm.vllm.api_url:
        model = settings.llm.vllm.model_id or "vllm"
        options.append({"provider": "vllm", "model": model, "label": f"vLLM · {model}"})
    qwen = settings.llm.vllm.qwen
    if qwen.model_id or qwen.api_url:
        options.append({
            "provider": "vllm_qwen",
            "model": qwen.model_id,
            "label": qwen.label or "Qwen 3.5 122B on Neon",
        })
    if settings.llm.openai.model:
        options.append({
            "provider": "openai",
            "model": settings.llm.openai.model,
            "label": f"OpenAI · {settings.llm.openai.model}",
        })
    if settings.llm.gemini.model:
        options.append({
            "provider": "gemini",
            "model": settings.llm.gemini.model,
            "label": f"Gemini · {settings.llm.gemini.model}",
        })
    if settings.llm.ollama.model:
        options.append({
            "provider": "ollama",
            "model": settings.llm.ollama.model,
            "label": f"Ollama · {settings.llm.ollama.model}",
        })
    return options


def _option_for(provider: str) -> Dict[str, str]:
    for option in configured_options():
        if option["provider"] == provider:
            return option
    return {"provider": provider, "model": "", "label": provider}


_advisor_providers: Dict[str, str] = {}
_orchestrator_provider: str = "vllm_qwen"


def orchestrator_provider() -> str:
    return _orchestrator_provider or bootstrap.current_provider


def advisor_provider(persona_id: str) -> str:
    return _advisor_providers.get(persona_id) or bootstrap.current_provider


def snapshot(personas: Dict[str, Any]) -> Dict[str, Any]:
    orch = _option_for(orchestrator_provider())
    advisors = []
    for pid, persona in personas.items():
        chosen = _option_for(advisor_provider(pid))
        advisors.append({
            "id": pid,
            "name": getattr(persona, "name", pid),
            "provider": chosen["provider"],
            "model": chosen["model"],
        })
    return {
        "orchestrator": {
            "provider": orch["provider"],
            "model": orch["model"],
            "label": orch["label"],
        },
        "advisors": advisors,
        "options": configured_options(),
    }


def assign_orchestrator(provider: str) -> None:
    global _orchestrator_provider
    if provider not in bootstrap.available_providers:
        raise ValueError(f"Unknown provider: {provider}")
    previous = bootstrap.current_provider
    bootstrap.set_current_provider(provider)
    try:
        client = bootstrap.create_orchestrator_llm(provider)
    except Exception:
        bootstrap.set_current_provider(previous)
        raise
    bootstrap.llm = client
    bootstrap.chat_orchestrator.llm_client = client
    _orchestrator_provider = provider


def assign_advisor(persona_id: str, provider: str, personas: Dict[str, Any]) -> None:
    if provider not in bootstrap.available_providers:
        raise ValueError(f"Unknown provider: {provider}")
    persona = personas.get(persona_id)
    if persona is None:
        raise KeyError(persona_id)
    previous = bootstrap.current_provider
    bootstrap.set_current_provider(provider)
    try:
        if provider in ("vllm", "vllm_qwen"):
            client = bootstrap.create_persona_llm(provider)
        else:
            client = bootstrap.create_llm_client(provider)
    finally:
        bootstrap.set_current_provider(previous)
    persona.llm = client
    _advisor_providers[persona_id] = provider
