"""Plugins: optional integrations, enabled in the `plugins` section of the config.

A plugin can add catalogs, selection file locations, job kinds, API routes and pages.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from ..adapters.files import Locator
from ..application.ports import Catalog

if TYPE_CHECKING:
    from fastapi import APIRouter

    from ..container import Services

REGISTRY = {"stage_repo": "frame_studio.plugins.stage_repo:StageRepoPlugin"}

JobHandler = Callable[..., dict]


class PluginError(RuntimeError):
    pass


class Plugin(Protocol):
    name: str
    label: str  # text in the page header
    nav: list[tuple[str, str]]  # (path, title) of the plugin pages
    exclusive_jobs: set[str]  # job kinds that do not run at the same time
    template_dir: Path
    static_dir: Path

    def catalogs(self) -> list[Catalog]: ...

    def locators(self) -> list[Locator]: ...

    def job_handlers(self, services: Services) -> dict[str, JobHandler]: ...

    def router(self, services: Services, templates: Any) -> APIRouter: ...


def load(config: dict[str, dict]) -> list[Plugin]:
    """One instance per configured plugin. Refuse an unknown name."""
    out = []
    for name, options in config.items():
        if name not in REGISTRY:
            raise PluginError(f"plugin {name!r} is unknown; known: {', '.join(REGISTRY)}")
        module, cls = REGISTRY[name].split(":")
        out.append(getattr(importlib.import_module(module), cls)(options))
    return out
