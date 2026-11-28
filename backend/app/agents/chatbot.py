"""The chatbot: ONE agent with ONE harness and selectable modes (chatbot_harness.md).

The harness is defined once here. Every mode inherits from it:
- the agent identity "chatbot", so every turn runs on the chatbot's model (TUTOR_MODEL) and is traced as
  the same agent, in the same chats and history,
- the shared principles (A2/A3 of chatbot_harness.md): honesty, no flattery, the course is the authority,
  real problems over wording, the student's language,
- course-scoped, read-only tools and the shared guardrail runner, offline policy and trace (agents/harness.py).

A mode only adds what is different: its role prompt, its tools, its guardrails, its output type, its step
budget and the setup it needs before the first turn. The modes register themselves:
- "tutor" in agents/tutor.py: explains from the course material with sources (personas and styles),
- "study_pal" in agents/study_pal.py: the student explains, the chatbot asks one question at a time.

The frontend builds its mode selector from `describe()`.
"""

import dataclasses
from dataclasses import dataclass, field

from app.agents.harness import AgentSpec, Guardrail, Tool

AGENT = "chatbot"

PRINCIPLES = (
    "You are Delta's chatbot for one university course. Whatever mode you are in:",
    "Never say anything false. If you are not sure, say so; an honest 'I'm not certain, let's check the lecture' "
    "beats a confident wrong answer.",
    "The uploaded course material is the authority for this course: where it covers a topic, use its terminology, "
    "notation and methods. Where it does not, still help from your own knowledge like any good assistant, and "
    "say that this part is not in the uploaded material instead of passing it off as course content.",
    "If the student's logic has a flaw, say so; if it does not, do not invent one. Judge the content, not the "
    "student's confidence, and change an assessment only for a sound argument or course evidence.",
    "Focus on real misunderstandings, not harmless wording.",
    "No flattery and no discouragement; acknowledge only something specific the student established.",
    "On a graded assignment that is currently active, stay at the level of ideas and hints, never the solution.",
    "Reply in the language the student writes in.",
)


@dataclass(frozen=True)
class Mode:
    name: str
    label: str
    description: str
    role: str  # the mode's own instructions, appended to the shared principles
    tools: list[Tool] = field(default_factory=list)
    guardrails: list[Guardrail] = field(default_factory=list)
    max_steps: int = 0
    effort: str = "medium"
    setup: tuple[str, ...] = ()  # what the frontend asks before the first turn, e.g. ("topic", "depth")
    options: dict = field(default_factory=dict)  # per-mode choices shown in the UI (personas, styles, depths)
    placeholder: str = ""


MODES: dict[str, Mode] = {}


def register(mode: Mode) -> Mode:
    MODES[mode.name] = mode
    return mode


def system(mode: Mode, extra: str = "") -> str:
    """Shared principles first, then the mode's role, then turn-specific rules."""
    parts = ["\n- ".join(PRINCIPLES), f"MODE: {mode.label}. {mode.role}"]
    if extra:
        parts.append(extra)
    return "\n\n".join(parts)


def spec(mode: Mode, extra: str = "") -> AgentSpec:
    """The one chatbot agent, configured for a mode. Same name, model and trace in every mode."""
    return AgentSpec(
        name=AGENT,
        title=f"Chatbot · {mode.label}",
        purpose=mode.description,
        system=system(mode, extra),
        tools=list(mode.tools),
        guardrails=list(mode.guardrails),
        max_steps=mode.max_steps,
        effort=mode.effort,
    )


def with_system(agent: AgentSpec, mode: Mode, extra: str) -> AgentSpec:
    return dataclasses.replace(agent, system=system(mode, extra))


def describe() -> list[dict]:
    """The modes for the frontend selector."""
    return [
        {
            "name": m.name,
            "label": m.label,
            "description": m.description,
            "setup": list(m.setup),
            "options": m.options,
            "placeholder": m.placeholder,
        }
        for m in MODES.values()
    ]


def get(name: str) -> Mode:
    if name not in MODES:
        raise LookupError(f"unknown chatbot mode {name}")
    return MODES[name]
