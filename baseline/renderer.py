"""Template rendering.

Jinja is configured with ``<< >>`` / ``<% %>`` delimiters instead of the usual
braces: the templates are python source that is full of f-strings and dict
literals, and the default delimiters would collide with every one of them.

File names are templated too — ``domain/model.py.j2`` renders straight to
``model.py``, while a path segment like ``__module_name__`` is substituted from
the render context.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

TEMPLATE_ROOT = Path(__file__).parent / "templates"
_SUFFIX = ".j2"


class TargetExistsError(FileExistsError):
    """Raised when rendering would clobber something that is already there."""


@dataclass(frozen=True)
class RenderPlan:
    """The files a render *would* write, resolved before anything touches disk."""

    files: dict[Path, str]

    @property
    def paths(self) -> list[Path]:
        return sorted(self.files)


def _environment(template_dir: Path) -> Environment:
    return Environment(
        loader=FileSystemLoader(template_dir),
        variable_start_string="<<",
        variable_end_string=">>",
        block_start_string="<%",
        block_end_string="%>",
        comment_start_string="<#",
        comment_end_string="#>",
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _resolve_name(segment: str, context: dict[str, Any]) -> str:
    """Substitute ``__key__`` markers in a path segment."""
    for key, value in context.items():
        segment = segment.replace(f"__{key}__", str(value))
    return segment


class TemplateCollisionError(RuntimeError):
    """Two template sets rendered to the same output path."""


def plan(template_sets: Sequence[str], context: dict[str, Any], destination: Path) -> RenderPlan:
    """Render template sets in memory, returning the files they would produce.

    Sets are composed rather than nested: a domain is ``domain-common`` plus one
    style set, so the parts that do not vary by style exist exactly once.
    """
    files: dict[Path, str] = {}
    origin: dict[Path, str] = {}

    for template_set in template_sets:
        template_dir = TEMPLATE_ROOT / template_set
        if not template_dir.is_dir():
            raise FileNotFoundError(f"unknown template set: {template_set}")

        env = _environment(template_dir)
        for source in sorted(template_dir.rglob("*")):
            if not source.is_file():
                continue
            relative = source.relative_to(template_dir)
            parts = [_resolve_name(part, context) for part in relative.parts]
            if parts[-1].endswith(_SUFFIX):
                parts[-1] = parts[-1][: -len(_SUFFIX)]
                content = env.get_template(relative.as_posix()).render(**context)
            else:
                content = source.read_text(encoding="utf-8")

            target = destination.joinpath(*parts)
            if target in files:
                raise TemplateCollisionError(
                    f"{template_set} and {origin[target]} both render {target}"
                )
            files[target] = content
            origin[target] = template_set

    return RenderPlan(files=files)


def commit(render: RenderPlan, *, force: bool = False) -> list[Path]:
    """Write a plan to disk. Refuses to overwrite unless ``force`` is set.

    Writes are all-or-nothing: existing files are checked up front so a partial
    tree is never left behind.
    """
    if not force:
        clashes = [path for path in render.paths if path.exists()]
        if clashes:
            listed = "\n  ".join(str(path) for path in clashes)
            raise TargetExistsError(f"refusing to overwrite:\n  {listed}")

    written: list[Path] = []
    for path in render.paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render.files[path], encoding="utf-8")
        written.append(path)
    return written


def rollback(paths: list[Path], root: Path) -> None:
    """Undo a partial write, pruning directories that end up empty."""
    for path in paths:
        path.unlink(missing_ok=True)
    if root.is_dir() and not any(root.rglob("*")):
        shutil.rmtree(root)
