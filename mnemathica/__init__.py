"""Mnemathica AI. Deterministic knowledge and evidence reasoning for AI agents.

WorldModel represents one world. Start with WorldModel.from_events(...)
and world.view(allow=...).lookup(...).
For rules or entity-valued relations use WorldModel() and the authoring methods.
Nothing in this module starts a server or imports the optional MCP SDK.
"""

from .events import EventError
from .model import (
    Agent,
    Atom,
    Computer,
    Cosmos,
    Entity,
    Origin,
    Person,
    Position,
    Project,
    Question,
    Receipt,
    Ref,
    Statement,
    local,
)
from .runtime import Answer, Focus, Runtime

__version__ = "2.0.0a3"


def __getattr__(name):
    # Load the authoring layer only on demand. It uses the public records
    # above, so those records must already exist when world.py is imported.
    if name in {"WorldModel", "World"}:
        from .world import WorldModel

        return WorldModel
    raise AttributeError(name)


__all__ = [
    "Agent",
    "Answer",
    "Atom",
    "Computer",
    "Cosmos",
    "Entity",
    "EventError",
    "Focus",
    "Origin",
    "Person",
    "Position",
    "Project",
    "Question",
    "Receipt",
    "Ref",
    "Runtime",
    "Statement",
    "World",
    "WorldModel",
    "local",
]
