from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from app.browser_sessions.models import BrowserLease
from app.browser_sessions.playwright_actor import PlaywrightActor


@dataclass(slots=True)
class RecipeContext:
    run_id: str
    profile_id: str
    session_id: str
    lease: BrowserLease
    actor: PlaywrightActor
    guard: Any
    secure_inputs: dict[str, str]
    artifacts: Any
    transaction_service: Any
    event_emitter: Callable[[str, dict[str, Any]], None]
    inputs: dict[str, Any] = field(default_factory=dict)
    malware_scanner: Any = None
    cdp_url: str = ""


@dataclass(frozen=True, slots=True)
class RecipeResult:
    status: str
    observations: list[Any] = field(default_factory=list)
    action_card_id: str | None = None
    execution_id: str | None = None
    artifact_ids: list[str] = field(default_factory=list)
    next_event: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


class Recipe(Protocol):
    def run(self, context: RecipeContext) -> RecipeResult: ...


class RecipeRegistry:
    def __init__(self) -> None:
        self._recipes: dict[str, Recipe] = {}

    def register(self, task_type: str, recipe: Recipe) -> None:
        self._recipes[task_type] = recipe

    def get(self, task_type: str) -> Recipe:
        if task_type not in self._recipes:
            raise KeyError(task_type)
        return self._recipes[task_type]


registry = RecipeRegistry()
