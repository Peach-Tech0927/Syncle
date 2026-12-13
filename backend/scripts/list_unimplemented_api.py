"""Read the draft specs and the FastAPI routes for the Playwright tests."""

import json
from pathlib import Path
import re
import sys
from urllib.parse import quote

from starlette.routing import Match

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from api_app import app, registered_http_operations
from planned_api import PLANNED_PATHS


def request_probe(application, method, path, spec):
    path_examples = {
        parameter["name"]: parameter["example"]
        for parameter in spec.get("parameters", [])
        if parameter["in"] == "path"
    }
    sample_path = re.sub(r"\{([^}]+)\}", lambda match: str(path_examples[match[1]]), path)
    scope = {"type": "http", "method": method.upper(), "path": sample_path, "root_path": ""}
    matches = {route.matches(scope)[0] for route in application.routes}
    status = None
    if Match.FULL not in matches:
        status = 405 if Match.PARTIAL in matches else 404
    return {"url": quote(sample_path, safe="/"), "status": status}


def unimplemented_operations(application):
    registered = registered_http_operations(application)
    return [
        {"method": method, "path": path, "spec": spec, "probe": request_probe(application, method, path, spec)}
        for path, operations in PLANNED_PATHS.items()
        for method, spec in operations.items()
        if (method, path) not in registered
    ]


if __name__ == "__main__":
    print(json.dumps(unimplemented_operations(app)))
