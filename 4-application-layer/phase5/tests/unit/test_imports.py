"""Each off-the-shelf library is imported in exactly one file (FR1, NFR3)."""
import ast
from pathlib import Path

import collabdocs

PACKAGE_DIR = Path(collabdocs.__file__).parent

# library -> the only file allowed to import it
ALLOWED = {
    "psycopg": "infrastructure/postgres_repositories.py",
    "psycopg_pool": "infrastructure/postgres_repositories.py",
    "flask_socketio": "infrastructure/socketio_realtime.py",
    "bcrypt": "infrastructure/auth_service.py",
    "jwt": "infrastructure/auth_service.py",
    "prometheus_client": "infrastructure/metrics.py",
}


def imported_libraries(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def test_each_library_is_imported_in_exactly_one_file():
    for library, allowed_file in ALLOWED.items():
        # rglob: every file in the package, including subfolders such as infrastructure/
        importers = sorted(p.relative_to(PACKAGE_DIR).as_posix() for p in PACKAGE_DIR.rglob("*.py")
                           if library in imported_libraries(p))
        assert importers == [allowed_file], f"{library} is imported by {importers}"


def test_route_handlers_import_no_off_the_shelf_library():
    assert imported_libraries(PACKAGE_DIR / "routes.py").isdisjoint(ALLOWED)


def test_route_handlers_build_no_error_responses():
    assert 'jsonify({"error"' not in (PACKAGE_DIR / "routes.py").read_text()


# The domain layer imports only these (NFR1: pure domain)
DOMAIN_ALLOWED = {"dataclasses", "enum", "datetime", "typing", "__future__"}


def test_domain_imports_only_the_standard_library_and_itself():
    domain_files = sorted((PACKAGE_DIR / "domain").glob("*.py"))
    assert domain_files
    for path in domain_files:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                # Relative import: must stay inside domain/ (one dot)
                assert node.level == 1, f"{path.name} imports from outside domain/"
        assert imported_libraries(path) <= DOMAIN_ALLOWED, f"{path.name}: {imported_libraries(path)}"


# --- Phase 5: application layer and thin route handlers ---

APPLICATION_ALLOWED = DOMAIN_ALLOWED | {"uuid", "json", "sys", "collabdocs"}
# collabdocs modules the application layer may use (relative imports)
APPLICATION_INTERNAL = {"domain", "errors", "repositories"}


def relative_imports(path):
    """Top-level collabdocs module of each import that leaves the file's own folder."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level == 2:
            names.add((node.module or "").split(".")[0])
    return names


def test_application_imports_no_framework_or_infrastructure():
    files = sorted((PACKAGE_DIR / "application").glob("*.py"))
    assert files
    for path in files:
        assert imported_libraries(path) <= APPLICATION_ALLOWED, f"{path.name}: {imported_libraries(path)}"
        assert relative_imports(path) <= APPLICATION_INTERNAL, f"{path.name}: {relative_imports(path)}"


def test_route_handlers_use_no_domain_repository_or_realtime_module():
    tree = ast.parse((PACKAGE_DIR / "routes.py").read_text())
    # Full dotted path of everything imported, e.g. "infrastructure.metrics" for
    # "from .infrastructure import metrics"
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            module = node.module or ""
            imported.add(module)
            imported.update(f"{module}.{alias.name}" if module else alias.name for alias in node.names)
    forbidden = {"domain", "errors", "infrastructure.repositories", "infrastructure.postgres_repositories",
                 "infrastructure.memory_repositories", "infrastructure.realtime",
                 "infrastructure.socketio_realtime", "infrastructure.fake_realtime"}
    hits = {m for m in imported for f in forbidden if m == f or m.startswith(f + ".")}
    assert not hits, hits


def test_only_the_event_handler_broadcasts():
    callers = sorted(p.relative_to(PACKAGE_DIR).as_posix() for p in PACKAGE_DIR.rglob("*.py")
                     if ".broadcast_document(" in p.read_text())
    assert callers == ["application/event_handlers.py"]
