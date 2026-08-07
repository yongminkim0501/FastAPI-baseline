"""Name derivations shared by every template.

A single domain name like ``document`` fans out into the module name, class
prefix, table name and route prefix used across the generated files.  Keeping
the rules here means a domain can never end up half-pluralised.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_INVALID = re.compile(r"[^a-z0-9_]")
_SPLIT = re.compile(r"[-\s]+")
_PYTHON_KEYWORDS = frozenset(
    {"class", "def", "import", "from", "return", "pass", "type", "lambda", "global"}
)


def to_snake(raw: str) -> str:
    """Normalise user input to a python module name."""
    text = _SPLIT.sub("_", raw.strip())
    # CamelCase -> camel_case, before lowering.
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text)
    text = text.lower()
    text = _INVALID.sub("", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text


def to_pascal(snake: str) -> str:
    return "".join(part.capitalize() for part in snake.split("_") if part)


def pluralise(snake: str) -> str:
    """Good-enough English pluralisation for route prefixes and table names."""
    if snake.endswith("y") and not snake.endswith(("ay", "ey", "iy", "oy", "uy")):
        return snake[:-1] + "ies"
    if snake.endswith(("s", "x", "z", "ch", "sh")):
        return snake + "es"
    return snake + "s"


class InvalidNameError(ValueError):
    """Raised when a requested name cannot become a valid python identifier."""


@dataclass(frozen=True)
class DomainNames:
    module_name: str
    class_name: str
    class_plural: str
    table_name: str
    route_prefix: str

    @classmethod
    def derive(cls, raw: str) -> DomainNames:
        module = to_snake(raw)
        if not module:
            raise InvalidNameError(f"{raw!r} contains no usable characters")
        if module[0].isdigit():
            raise InvalidNameError(f"{raw!r} would start with a digit")
        if module in _PYTHON_KEYWORDS:
            raise InvalidNameError(f"{raw!r} is a python keyword")
        plural = pluralise(module)
        return cls(
            module_name=module,
            class_name=to_pascal(module),
            class_plural=to_pascal(plural),
            table_name=plural,
            route_prefix=plural.replace("_", "-"),
        )


@dataclass(frozen=True)
class ProjectNames:
    project_name: str
    title: str

    @classmethod
    def derive(cls, raw: str) -> ProjectNames:
        slug = to_snake(raw)
        if not slug:
            raise InvalidNameError(f"{raw!r} contains no usable characters")
        if slug[0].isdigit():
            raise InvalidNameError(f"{raw!r} would start with a digit")
        return cls(
            project_name=slug.replace("_", "-"),
            title=" ".join(part.capitalize() for part in slug.split("_")),
        )
