"""Sync mypy's one-per-line dependency pins with uv.lock."""

import re
import tomllib
from pathlib import Path

CONFIG = Path(".pre-commit-config.yaml")


def sync(config: str, packages: list[dict]) -> str:
    before, marker, rest = config.partition("id: mypy")
    dependencies, end, after = rest.partition("]")
    if not marker or not end or "additional_dependencies:" not in dependencies:
        raise ValueError("Cannot locate mypy additional_dependencies")

    def update(match: re.Match[str]) -> str:
        name = match["name"]
        locked = [p for p in packages if p["name"] == name.lower()]
        if not locked:
            return match[0]  # Hook-only dependency, e.g. types-PyYAML
        if len(locked) != 1:
            raise ValueError(f"Multiple versions of {name} in uv.lock")
        package = locked[0]
        if git := package["source"].get("git"):
            url, revision = git.split("#")
            repo = url.split("?")[0].removesuffix(".git")
            return f'"{name} @ git+{repo}.git@{revision}"'
        return f"{name}=={package['version']}"

    updated = re.sub(
        r'(?m)(?<=\s)"?(?P<name>[\w.-]+)(?:==| @ git\+)[^,\n]+(?=,)',
        update,
        dependencies,
    )
    return before + marker + updated + end + after


if __name__ == "__main__":
    with Path("uv.lock").open("rb") as lock:
        packages = tomllib.load(lock)["package"]
    original = CONFIG.read_text()
    result = sync(original, packages)
    if result != original:
        CONFIG.write_text(result)
        print(
            "Updated mypy dependencies from uv.lock. Stage .pre-commit-config.yaml and retry."
        )
