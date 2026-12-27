"""Each off-the-shelf library is imported in exactly one file (FR1, NFR3)."""
import ast
from pathlib import Path

import collabdocs

PACKAGE_DIR = Path(collabdocs.__file__).parent

# library -> the only file allowed to import it
ALLOWED = {
    "psycopg": "postgres_repositories.py",
    "flask_socketio": "socketio_realtime.py",
    "bcrypt": "auth_service.py",
    "jwt": "auth_service.py",
    "prometheus_client": "metrics.py",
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
        importers = sorted(p.name for p in PACKAGE_DIR.glob("*.py") if library in imported_libraries(p))
        assert importers == [allowed_file], f"{library} is imported by {importers}"


def test_route_handlers_import_no_off_the_shelf_library():
    assert imported_libraries(PACKAGE_DIR / "routes.py").isdisjoint(ALLOWED)


def test_route_handlers_build_no_error_responses():
    assert 'jsonify({"error"' not in (PACKAGE_DIR / "routes.py").read_text()
