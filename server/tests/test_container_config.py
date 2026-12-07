import json
from importlib import import_module
from pathlib import Path

from click.testing import CliRunner


def test_container_ignores_forwarded_headers(monkeypatch):
    dockerfile = Path(__file__).resolve().parents[2] / "Dockerfile"
    command = next(line for line in dockerfile.read_text().splitlines() if line.startswith("CMD "))
    executable, *args = json.loads(command.removeprefix("CMD "))
    assert executable == "uvicorn"

    uvicorn_main = import_module("uvicorn.main")
    options = {}
    monkeypatch.setattr(uvicorn_main, "run", lambda *args, **kwargs: options.update(kwargs))
    result = CliRunner().invoke(uvicorn_main.main, args, env={"FORWARDED_ALLOW_IPS": "*"})
    assert result.exit_code == 0, result.output
    assert options["proxy_headers"] is False
