"""Built-in specialist agents.

To add a new specialist: create ``<name>.py`` exporting ``SPEC = AgentSpec(...)``,
add it to ``BUILTIN_SPECS`` below and put its documents in ``data/<name>/``.
"""

from app.agents.base import AgentSpec
from app.agents.specialists.database import SPEC as DATABASE
from app.agents.specialists.docker import SPEC as DOCKER
from app.agents.specialists.java import SPEC as JAVA

BUILTIN_SPECS: list[AgentSpec] = [JAVA, DOCKER, DATABASE]

__all__ = ["BUILTIN_SPECS"]
