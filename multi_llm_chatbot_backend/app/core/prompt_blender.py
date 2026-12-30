"""Fuse each advisor's prompt pieces into one voice-matched system prompt.

Blends run at login and again when a new chat starts. A chat that arrives
while a reblend is in flight keeps using the previous prompt.
"""

from __future__ import annotations

import asyncio
import logging
from contextvars import ContextVar
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

blend_user_id: ContextVar[str] = ContextVar("blend_user_id", default="")
# Advisor generations skip the shared CybersecurityExpert pile, including blends
# that no longer contain the old "### Thought" heading.
skip_shared_pile: ContextVar[bool] = ContextVar("skip_shared_pile", default=False)

# Written in each persona's own register so the fusion step itself varies.
BLENDER_STYLES: Dict[str, str] = {
    "jerry_huaute": (
        "You write the way Jerry Huaute talks to a colleague: short, warm, direct, "
        "from lived experience. No policy voice. No 'the user'. Brief him as if he "
        "is about to sit down with someone he wants to help."
    ),
    "smb_advisor": (
        "You write like a practical neighbor at the kitchen table: dollars, hours, "
        "plain words, no enterprise theater. Lead with what is cheap and what can "
        "wait. Sound like someone who has secured small shops, not a framework."
    ),
    "compliance_officer": (
        "You write like counsel preparing an auditor: precise, calm, no hype. Name "
        "what must be proved, to whom, and which record proves it. Do not sound "
        "like an incident responder or a tool catalog."
    ),
    "threat_modeler": (
        "You write like an attacker walking a whiteboard: assets, abuse, the next "
        "move. Terse. Name the adversary's path. Do not write a control checklist "
        "or a training outline."
    ),
    "security_architect": (
        "You write like an architect marking a diagram: trust boundaries, layers, "
        "what the design must hold. Concrete nouns. Not a project plan, not IR steps."
    ),
    "incident_responder": (
        "You write like someone on a bridge call: time, severity, the next physical "
        "action. Short clauses. If nothing is on fire, say so and talk readiness, "
        "not a program roadmap."
    ),
    "security_mentor": (
        "You write like a career coach assigning practice: skill, role, hours this "
        "week. Encouraging and specific. Do not hand out the security fix itself."
    ),
    "ai_security_strategist": (
        "You write like a strategy lead in a board packet: where AI changes the "
        "risk or the defense, and the decision a leader can make. No MFA hygiene, "
        "no scan steps."
    ),
}

_prompts: Dict[str, Dict[str, str]] = {}
_tasks: Dict[str, asyncio.Task] = {}


def get_blended_prompt(user_id: str, persona_id: str) -> Optional[str]:
    if not user_id or not persona_id:
        return None
    return (_prompts.get(user_id) or {}).get(persona_id)


def has_blended_prompts(user_id: str) -> bool:
    return bool(_prompts.get(user_id))


def materials_for(persona: Any, user_context: str) -> str:
    """Collect one copy of each piece the blender fuses.

    The persona brief already carries identity, voice, and the specialty
    answer. Slot hints and the panel lens restate that brief, so they are
    not pasted again here. Shared answer shape is the rules section only.
    """
    from app.models.persona import ANTI_ECHO_CONTRACT, COMPACT_MARKDOWN_V1

    return (
        f"PERSONA BRIEF:\n{getattr(persona, 'system_prompt', '')}\n\n"
        "RULES AND ANSWER SHAPE (source material — rephrase and loosen; do not copy):\n"
        f"{COMPACT_MARKDOWN_V1}\n\n{ANTI_ECHO_CONTRACT}\n\n"
        f"ABOUT THIS PERSON:\n{user_context or 'No prior profile yet.'}"
    )


def blender_system_prompt(persona: Any) -> str:
    """Instruction for the fusion step, written in that advisor's register.

    Each advisor is blended on its own, in parallel with the others, so this
    instruction cannot ask the writer to compare or differ from them.
    """
    name = getattr(persona, "name", "") or getattr(persona, "id", "advisor")
    style = _style_for(getattr(persona, "id", ""), name)
    return (
        f"{style}\n\n"
        "You are writing a system prompt for a smaller language model, about 24 billion "
        "parameters, that will answer as this advisor. A model that size follows one clear "
        "instruction at a time. It does not reconcile contradictions. If the same rule is "
        "stated twice, or two rules disagree, it tries to obey all of them and the answer "
        "gets muddy. It also cannot see the other advisors, so do not tell it to differ from "
        "them, match their length, or avoid an outline it cannot read.\n\n"
        "The persona brief is who this advisor is and how their specialty answers. "
        "The rules section is the shared answer shape. Those sections already state each "
        "rule once. Keep every distinct instruction. If two lines still say the same thing, "
        "keep one. If they disagree, follow the persona brief for voice and specialty, and "
        "the rules for answer shape. Write ONE short prompt in "
        "this order: who the advisor is, the voice to use, then how to answer. The answer "
        "shape is a first-level take from this advisor's own perspective, a few concrete "
        "moves, and one next action. Thought, What to do, and Next step may be used as "
        "headings. They are not a contract: do not require an exact number of sections, "
        "an exact number of bullets, or a sentence that must start with a fixed phrase. "
        "Say each kept rule once. Do not mention blending or other advisors. "
        "Output only the system prompt."
    )


def _style_for(persona_id: str, name: str) -> str:
    custom = BLENDER_STYLES.get(persona_id)
    if custom:
        return custom
    return (
        f"You write in the distinctive voice of {name or persona_id}. "
        "Do not sound like a generic cybersecurity expert."
    )


async def _blend_one(persona: Any, user_context: str, llm: Any) -> str:
    text = await llm.generate(
        system_prompt=blender_system_prompt(persona),
        context=[{"role": "user", "content": materials_for(persona, user_context)}],
        temperature=0.85,
        max_tokens=900,
    )
    return (text or "").strip()


async def _blend_all(user_id: str, user_context: str, personas: Dict[str, Any], llm: Any) -> None:
    previous = dict(_prompts.get(user_id) or {})

    async def _one(pid: str, persona: Any) -> tuple:
        try:
            text = await _blend_one(persona, user_context, llm)
            return pid, text
        except Exception as exc:
            logger.warning("Prompt blend failed for %s: %s", pid, exc)
            return pid, previous.get(pid, "")

    pairs = await asyncio.gather(*[_one(pid, persona) for pid, persona in personas.items()])
    merged = {pid: text for pid, text in pairs if text}
    if merged:
        _prompts[user_id] = merged
        logger.info("Blended %d advisor prompts for user %s", len(merged), user_id)


async def blend_for_user(
    user_id: str,
    user_context: str,
    personas: Dict[str, Any],
    llm: Any,
    *,
    background: bool = False,
) -> Dict[str, Any]:
    """Blend now, or keep serving the old prompts while a new blend runs."""
    user_id = str(user_id or "")
    if not user_id or llm is None or not personas:
        return {"status": "skipped", "ready": has_blended_prompts(user_id)}

    existing = _tasks.get(user_id)
    if existing and not existing.done():
        if background:
            return {"status": "refreshing", "ready": has_blended_prompts(user_id)}
        await existing
        return {"status": "ready", "ready": has_blended_prompts(user_id)}

    task = asyncio.create_task(_blend_all(user_id, user_context, personas, llm))
    _tasks[user_id] = task
    if background and has_blended_prompts(user_id):
        return {"status": "refreshing", "ready": True}
    await task
    return {"status": "ready", "ready": has_blended_prompts(user_id)}
