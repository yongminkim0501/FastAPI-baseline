"""``baseline`` command line interface.

* ``new``         — the infrastructure a project always needs, zero domains.
* ``add-domain``  — one domain folder in the style of your choice.
* ``add-auth``    — the auth domain, built on fastapi-users.

No command edits an existing file.  Discovery in the generated project does the
mounting, which is what makes them idempotent, conflict-free between branches,
and undoable by deleting a folder.

The three generated unit kinds map onto template sets like this::

    new                     project
    add-domain --style X    domain-common + domain-X
    add-auth                integrations/auth

``domain-common`` holds everything that does not vary by style — model, schema,
repository, exceptions, public surface and the domain's tests.  Both styles are
therefore checked against the *same* test file, which is what lets them be
swapped without the API changing.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer

from baseline import renderer
from baseline.naming import DomainNames, InvalidNameError, ProjectNames

API_PREFIX = "/api/v1"

app = typer.Typer(
    name="baseline",
    help="Scaffolding for domain-oriented FastAPI projects.",
    no_args_is_help=True,
    add_completion=False,
)


class Database(StrEnum):
    SQLITE = "sqlite"
    POSTGRES = "postgres"


class Style(StrEnum):
    """How a domain's business logic is arranged.

    ``service`` — one class holding every operation. Fewer files.
    ``usecase`` — one class per operation, each with ``execute``. Dependencies
    per operation are explicit, and use cases compose with each other.
    """

    SERVICE = "service"
    USECASE = "usecase"


def _database_url(database: Database, project_name: str) -> str:
    if database is Database.POSTGRES:
        return f"postgresql+asyncpg://postgres:postgres@localhost:5432/{project_name}"
    return "sqlite+aiosqlite:///./app.db"


def _fail(message: str) -> None:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


def _require_project(project: Path) -> Path:
    root = project.expanduser().resolve()
    if not (root / "app" / "domains").is_dir():
        _fail(
            f"{root} does not look like a baseline project (no app/domains). "
            f"Run `baseline new` first."
        )
    return root


def _report(paths: list[Path], root: Path, *, dry_run: bool) -> None:
    verb = "would create" if dry_run else "created"
    for path in paths:
        typer.echo(f"  {verb}  {path.relative_to(root)}")


def _write(
    template_sets: list[str],
    context: dict[str, Any],
    destination: Path,
    root: Path,
    *,
    force: bool,
    dry_run: bool,
) -> list[Path]:
    try:
        plan = renderer.plan(template_sets, context, destination)
    except InvalidNameError as exc:
        _fail(str(exc))

    if dry_run:
        _report(plan.paths, root, dry_run=True)
        return plan.paths

    written: list[Path] = []
    try:
        written = renderer.commit(plan, force=force)
    except renderer.TargetExistsError as exc:
        _fail(f"{exc}\n\nre-run with --force to overwrite")
    except Exception:
        renderer.rollback(written, destination)
        raise

    _report(written, root, dry_run=False)
    return written


@app.command()
def new(
    name: Annotated[str, typer.Argument(help="Project name, e.g. show-gy-backend")],
    database: Annotated[Database, typer.Option("--db", help="Database driver")] = Database.SQLITE,
    auth: Annotated[
        bool, typer.Option("--auth", help="Include the fastapi-users auth domain")
    ] = False,
    directory: Annotated[
        Path, typer.Option("--dir", help="Where to create the project folder")
    ] = Path(),
    force: Annotated[bool, typer.Option("--force", help="Overwrite existing files")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="List files without writing")] = False,
) -> None:
    """Create a new project: infrastructure only, no domains."""
    try:
        names = ProjectNames.derive(name)
    except InvalidNameError as exc:
        _fail(str(exc))

    destination = directory.expanduser().resolve() / names.project_name
    context: dict[str, Any] = {
        "project_name": names.project_name,
        "title": names.title,
        "database": database.value,
        "database_url": _database_url(database, names.project_name),
        "api_prefix": API_PREFIX,
        "auth": auth,
    }

    # Auth is rendered here rather than by shelling out to add-auth so the
    # dependency lands in pyproject.toml as it is written, not after.
    sets = ["project"] + (["integrations/auth"] if auth else [])

    typer.secho(f"creating {names.project_name}", fg=typer.colors.GREEN, bold=True)
    _write(sets, context, destination, destination, force=force, dry_run=dry_run)

    if not dry_run:
        typer.echo(
            f"\nnext:\n"
            f"  cd {names.project_name}\n"
            f"  uv sync && cp .env.example .env\n"
            f"  uv run pytest\n"
            f"  baseline add-domain <name>"
        )
        if auth:
            typer.secho(
                "\nauth mounted at /auth and /users. Set AUTH_SECRET in .env before deploying.",
                fg=typer.colors.YELLOW,
            )


@app.command(name="add-domain")
def add_domain(
    name: Annotated[str, typer.Argument(help="Domain name, singular, e.g. document")],
    style: Annotated[
        Style, typer.Option("--style", help="How business logic is arranged")
    ] = Style.SERVICE,
    project: Annotated[
        Path, typer.Option("--project", help="Project root (defaults to cwd)")
    ] = Path(),
    force: Annotated[bool, typer.Option("--force", help="Overwrite existing files")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="List files without writing")] = False,
) -> None:
    """Add a domain. Creates files only — nothing existing is modified."""
    root = _require_project(project)

    try:
        names = DomainNames.derive(name)
    except InvalidNameError as exc:
        _fail(str(exc))

    context: dict[str, Any] = {
        "module_name": names.module_name,
        "class_name": names.class_name,
        "class_plural": names.class_plural,
        "table_name": names.table_name,
        "route_prefix": names.route_prefix,
    }

    typer.secho(
        f"adding domain {names.module_name} ({style.value} style)",
        fg=typer.colors.GREEN,
        bold=True,
    )
    _write(
        ["domain-common", f"domain-{style.value}"],
        context,
        root,
        root,
        force=force,
        dry_run=dry_run,
    )

    if not dry_run:
        typer.echo(
            f"\nmounted automatically at {API_PREFIX}/{names.route_prefix} — no file was edited.\n"
            f"next:\n"
            f"  uv run pytest tests/domains/test_{names.module_name}.py\n"
            f"  uv run alembic revision --autogenerate -m 'add {names.module_name}'"
        )


@app.command(name="add-auth")
def add_auth(
    project: Annotated[
        Path, typer.Option("--project", help="Project root (defaults to cwd)")
    ] = Path(),
    force: Annotated[bool, typer.Option("--force", help="Overwrite existing files")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="List files without writing")] = False,
) -> None:
    """Add the auth domain, built on fastapi-users.

    This is an integration, not a generated domain: fastapi-users brings its own
    router, manager and user database, so the folder looks nothing like one from
    `add-domain`. It satisfies the same two contracts — `router.py` exposes
    `router`, and `public.py` is the only module other domains may import.
    """
    root = _require_project(project)

    typer.secho("adding auth (fastapi-users)", fg=typer.colors.GREEN, bold=True)
    _write(["integrations/auth"], {}, root, root, force=force, dry_run=dry_run)

    if not dry_run:
        typer.secho(
            "\nthe dependency is the one thing this cannot add for you:",
            fg=typer.colors.YELLOW,
        )
        typer.echo(
            '  uv add "fastapi-users[sqlalchemy]>=15.0"\n'
            "  echo 'AUTH_SECRET=change-me' >> .env\n"
            f"\nthen: uv run alembic revision --autogenerate -m 'add auth'\n"
            f"mounted at {API_PREFIX}/auth and {API_PREFIX}/users."
        )


if __name__ == "__main__":
    app()
