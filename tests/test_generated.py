"""Acceptance tests for the generator.

The claim this project makes is narrow and checkable: `new` produces a project
that passes its own checks, and `add-domain` adds a working domain **without
touching a single existing file**.  Everything here tests one of those two.

The integration test is the real gate — it runs the generated project's own
pytest, ruff and mypy.  It is marked so it can be skipped during quick loops
(`-m "not integration"`), but a green generator means that test passed.
"""

from __future__ import annotations

import ast
import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from baseline.cli import app as cli
from baseline.renderer import TEMPLATE_ROOT

runner = CliRunner()

REPO_ROOT = Path(__file__).resolve().parents[1]

PROJECT = "acme-api"
DOMAINS = ("document", "team")


def _invoke(*args: str) -> None:
    result = runner.invoke(cli, list(args))
    assert result.exit_code == 0, f"`baseline {' '.join(args)}` failed:\n{result.output}"


def _fingerprint(root: Path) -> dict[str, str]:
    """Content hash of every file under root, keyed by relative path."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _run(command: list[str], cwd: Path) -> None:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    assert result.returncode == 0, (
        f"`{' '.join(command)}` failed in {cwd}\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )


@pytest.fixture(scope="session")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A generated project with two domains, built once for the whole session."""
    root = tmp_path_factory.mktemp("workspace")
    _invoke("new", PROJECT, "--dir", str(root))
    destination = root / PROJECT
    for domain in DOMAINS:
        _invoke("add-domain", domain, "--project", str(destination))
    return destination


@pytest.fixture(scope="session")
def usecase_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("usecase")
    _invoke("new", PROJECT, "--dir", str(root))
    destination = root / PROJECT
    _invoke("add-domain", "article", "--style", "usecase", "--project", str(destination))
    return destination


@pytest.fixture(scope="session")
def auth_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("auth")
    _invoke("new", PROJECT, "--auth", "--dir", str(root))
    destination = root / PROJECT
    _invoke("add-domain", "article", "--project", str(destination))
    return destination


# --- structure -----------------------------------------------------------------


def test_new_creates_the_infrastructure(tmp_path: Path) -> None:
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT

    for expected in [
        "pyproject.toml",
        "README.md",
        ".env.example",
        ".gitignore",
        "alembic.ini",
        "alembic/env.py",
        "app/main.py",
        "app/api/router.py",
        "app/core/config.py",
        "app/core/discovery.py",
        "app/core/exceptions.py",
        "app/core/handlers.py",
        "app/database/base.py",
        "app/database/dependency.py",
        "app/database/registry.py",
        "app/domains/__init__.py",
        "app/shared/model.py",
        "app/shared/schema.py",
        "tests/conftest.py",
        "tests/test_health.py",
        "tests/test_domain_boundaries.py",
    ]:
        assert (root / expected).is_file(), f"missing {expected}"


def test_new_ships_no_domains(tmp_path: Path) -> None:
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    domains = tmp_path / PROJECT / "app" / "domains"

    assert [entry.name for entry in domains.iterdir()] == ["__init__.py"]


def test_add_domain_modifies_no_existing_file(tmp_path: Path) -> None:
    """The property the whole design hangs on."""
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT
    before = _fingerprint(root)

    _invoke("add-domain", "document", "--project", str(root))
    after = _fingerprint(root)

    unchanged = {path: digest for path, digest in after.items() if path in before}
    assert unchanged == before, "add-domain rewrote a file that already existed"
    assert set(after) - set(before), "add-domain created nothing"


def test_add_domain_creates_the_domain_and_its_test(tmp_path: Path) -> None:
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT
    _invoke("add-domain", "document", "--project", str(root))

    domain = root / "app" / "domains" / "document"
    for expected in [
        "__init__.py",
        "model.py",
        "schema.py",
        "exceptions.py",
        "repository.py",
        "service.py",
        "dependencies.py",
        "router.py",
        "public.py",
    ]:
        assert (domain / expected).is_file(), f"missing {expected}"

    assert (root / "tests" / "domains" / "test_document.py").is_file()


def test_add_domain_pluralises_routes_and_tables(tmp_path: Path) -> None:
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT
    _invoke("add-domain", "category", "--project", str(root))

    model = (root / "app" / "domains" / "category" / "model.py").read_text()
    router = (root / "app" / "domains" / "category" / "router.py").read_text()

    assert '__tablename__ = "categories"' in model
    assert 'class Category(' in model
    assert 'prefix="/categories"' in router


def test_add_domain_refuses_to_overwrite(tmp_path: Path) -> None:
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT
    _invoke("add-domain", "document", "--project", str(root))

    result = runner.invoke(cli, ["add-domain", "document", "--project", str(root)])

    assert result.exit_code == 1
    assert "refusing to overwrite" in result.output


def test_add_domain_rejects_a_non_project_directory(tmp_path: Path) -> None:
    result = runner.invoke(cli, ["add-domain", "document", "--project", str(tmp_path)])

    assert result.exit_code == 1
    assert "does not look like a baseline project" in result.output


@pytest.mark.parametrize("name", ["123abc", "class", "!!!"])
def test_add_domain_rejects_unusable_names(tmp_path: Path, name: str) -> None:
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT

    result = runner.invoke(cli, ["add-domain", name, "--project", str(root)])

    assert result.exit_code == 1


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    result = runner.invoke(cli, ["new", PROJECT, "--dir", str(tmp_path), "--dry-run"])

    assert result.exit_code == 0
    assert "would create" in result.output
    assert not (tmp_path / PROJECT).exists()


# --- styles --------------------------------------------------------------------


def test_service_style_is_the_default(project: Path) -> None:
    domain = project / "app" / "domains" / "document"

    assert (domain / "service.py").is_file()
    assert not (domain / "usecases").exists()


def test_usecase_style_creates_one_file_per_operation(usecase_project: Path) -> None:
    domain = usecase_project / "app" / "domains" / "article"

    assert {path.name for path in (domain / "usecases").glob("*.py")} == {
        "__init__.py",
        "create.py",
        "get.py",
        "list.py",
        "update.py",
        "delete.py",
    }
    assert not (domain / "service.py").exists()


def test_both_styles_generate_the_same_domain_test(tmp_path: Path) -> None:
    """Two styles are interchangeable only if one contract holds them both.

    The shared test file is that contract: whichever style is chosen, the HTTP
    behaviour asserted is identical, so switching cannot change the API.
    """
    rendered: dict[str, str] = {}
    for style in ("service", "usecase"):
        root = tmp_path / style
        _invoke("new", PROJECT, "--dir", str(root))
        destination = root / PROJECT
        _invoke("add-domain", "article", "--style", style, "--project", str(destination))
        rendered[style] = (destination / "tests" / "domains" / "test_article.py").read_text()

    assert rendered["service"] == rendered["usecase"]


# --- auth integration ----------------------------------------------------------


def test_new_with_auth_adds_the_domain_and_its_dependency(tmp_path: Path) -> None:
    _invoke("new", PROJECT, "--auth", "--dir", str(tmp_path))
    root = tmp_path / PROJECT
    auth = root / "app" / "domains" / "auth"

    assert (auth / "router.py").is_file(), "contract #1: discovery needs router.py"
    assert (auth / "public.py").is_file(), "contract #2: other domains need public.py"
    assert "fastapi-users" in (root / "pyproject.toml").read_text()
    assert "AUTH_SECRET" in (root / ".env.example").read_text()


def test_new_without_auth_stays_clean(tmp_path: Path) -> None:
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT

    assert not (root / "app" / "domains" / "auth").exists()
    assert "fastapi-users" not in (root / "pyproject.toml").read_text()


def test_add_auth_modifies_no_existing_file(tmp_path: Path) -> None:
    """The integration is held to the same rule as a generated domain."""
    _invoke("new", PROJECT, "--dir", str(tmp_path))
    root = tmp_path / PROJECT
    before = _fingerprint(root)

    _invoke("add-auth", "--project", str(root))
    after = _fingerprint(root)

    unchanged = {path: digest for path, digest in after.items() if path in before}
    assert unchanged == before
    assert (root / "app" / "domains" / "auth" / "manager.py").is_file()


def test_every_generated_python_file_parses(project: Path) -> None:
    sources = sorted(project.rglob("*.py"))
    assert sources

    for source in sources:
        ast.parse(source.read_text(encoding="utf-8"), filename=str(source))


# --- the boundary rule the generated project enforces on itself -----------------


def _boundary_sandbox(project: Path, destination: Path) -> Path:
    """A copy holding just ``app/`` and the generated boundary test.

    Leaving the rest of ``tests/`` behind means no conftest is collected, so the
    check runs on this interpreter without needing the generated project's venv.
    """
    (destination / "tests").mkdir(parents=True)
    shutil.copytree(project / "app", destination / "app")
    shutil.copy(project / "tests" / "test_domain_boundaries.py", destination / "tests")
    return destination


def _run_boundary_check(sandbox: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_domain_boundaries.py", "-q"],
        cwd=sandbox,
        capture_output=True,
        text=True,
    )


def test_boundary_check_passes_on_a_clean_project(project: Path, tmp_path: Path) -> None:
    sandbox = _boundary_sandbox(project, tmp_path / "clean")

    result = _run_boundary_check(sandbox)

    assert result.returncode == 0, result.stdout


def test_boundary_check_catches_a_cross_domain_internal_import(
    project: Path, tmp_path: Path
) -> None:
    """The rule has to actually bite, or it is documentation rather than a check."""
    sandbox = _boundary_sandbox(project, tmp_path / "violation")
    offender = sandbox / "app" / "domains" / "document" / "service.py"
    offender.write_text(
        "from app.domains.team.repository import TeamRepository\n" + offender.read_text()
    )

    result = _run_boundary_check(sandbox)

    assert result.returncode != 0, "boundary check passed despite a violation"
    assert "app.domains.team.repository" in result.stdout
    assert "document/service.py" in result.stdout


# --- the real gate -------------------------------------------------------------


def _check_generated_project(root: Path) -> None:
    """pytest, ruff and mypy, run inside the generated project."""
    _run(["uv", "sync", "--quiet"], cwd=root)
    _run(["uv", "run", "pytest"], cwd=root)
    _run(["uv", "run", "ruff", "check", "."], cwd=root)
    _run(["uv", "run", "mypy"], cwd=root)


@pytest.mark.integration
def test_generated_project_passes_its_own_checks(project: Path) -> None:
    _check_generated_project(project)


@pytest.mark.integration
def test_usecase_project_passes_its_own_checks(usecase_project: Path) -> None:
    _check_generated_project(usecase_project)


@pytest.mark.integration
def test_auth_project_passes_its_own_checks(auth_project: Path) -> None:
    """fastapi-users is a foreign shape — it still has to survive mypy and the
    boundary check alongside a normally generated domain."""
    _check_generated_project(auth_project)


@pytest.mark.integration
def test_wheel_ships_every_template(tmp_path: Path) -> None:
    """Packaging regression guard.

    Templates are data files inside the package, and a build-config change can
    drop them — dotfiles like ``.env.example.j2`` are the usual casualty.  An
    editable install reads straight from source, so this failure mode is
    invisible locally and only appears for whoever installs the wheel.
    """
    _run(["uv", "build", "--wheel", "--out-dir", str(tmp_path)], cwd=REPO_ROOT)
    wheel = next(tmp_path.glob("*.whl"))

    prefix = "baseline/templates/"
    packaged = {
        name.removeprefix(prefix)
        for name in zipfile.ZipFile(wheel).namelist()
        if name.startswith(prefix)
    }
    on_disk = {
        str(path.relative_to(TEMPLATE_ROOT))
        for path in TEMPLATE_ROOT.rglob("*")
        if path.is_file()
    }

    assert on_disk, "no templates found on disk"
    assert not on_disk - packaged, "templates missing from the wheel"


def _autogenerate_and_apply(root: Path) -> str:
    """Generate a revision from the models and actually run it.

    Order matters: applying *before* generating is a no-op that proves nothing,
    which is exactly how a broken revision slipped through once already.
    """
    _run(["uv", "sync", "--quiet"], cwd=root)
    _run(["uv", "run", "alembic", "revision", "--autogenerate", "-m", "init"], cwd=root)
    _run(["uv", "run", "alembic", "upgrade", "head"], cwd=root)

    versions = list((root / "alembic" / "versions").glob("*.py"))
    assert versions, "autogenerate produced no revision"
    return versions[0].read_text()


@pytest.mark.integration
def test_generated_project_migrations_apply(project: Path) -> None:
    body = _autogenerate_and_apply(project)

    assert "documents" in body and "teams" in body


@pytest.mark.integration
def test_auth_project_migrations_apply(auth_project: Path) -> None:
    """fastapi-users columns use a third-party type, which the revision must import.

    Without that import the generated file raises NameError the moment it runs.
    """
    body = _autogenerate_and_apply(auth_project)

    assert "users" in body
    assert "import fastapi_users_db_sqlalchemy" in body
