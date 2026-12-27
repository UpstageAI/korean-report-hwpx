import re
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # pytest installs tomli on Python 3.10.


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
FLOOR_CONSTRAINTS = ".github/constraints-floor.txt"


def test_registry_publisher_is_verified_before_extraction():
    workflow = (WORKFLOWS / "publish-mcp-registry.yml").read_text(encoding="utf-8")
    install_step = workflow.split("- name: Install mcp-publisher\n", 1)[1]
    install_step = install_step.split("\n      - ", 1)[0]

    assert "latest" not in install_step
    assert "shell: bash" in install_step
    assert re.search(r"(?m)^ +sha256=[0-9a-f]{64}$", install_step)
    download = re.search(r"releases/download/v\d+\.\d+\.\d+/\$archive", install_step)
    assert download is not None
    verify = install_step.index('"$sha256" "$archive" | sha256sum --check')
    extract = install_step.index('tar -xzf "$archive" mcp-publisher')
    assert download.start() < verify < extract
    assert workflow.index(install_step) < workflow.index("./mcp-publisher login")


def test_dependency_floor_job_installs_and_tests():
    workflow = (WORKFLOWS / "test.yml").read_text(encoding="utf-8")
    floor_job = workflow.split("\n  dependency-floors:\n", 1)[1]
    floor_job = re.split(r"\n  \S", floor_job, maxsplit=1)[0]

    assert 'python-version: "3.10"' in floor_job
    install = floor_job.index(f'pip install -c {FLOOR_CONSTRAINTS} -e ".[test]"')
    command = "run: python -m pytest -q tests -n auto"
    assert command in workflow.split("\n  dependency-floors:\n", 1)[0]
    test = floor_job.index(command)
    assert install < test


def test_constraints_match_pyproject_dependency_floors():
    with (ROOT / "pyproject.toml").open("rb") as pyproject:
        project = tomllib.load(pyproject)["project"]
    dependencies = project["dependencies"] + project["optional-dependencies"]["test"]
    expected = sorted(dependency.replace(">=", "==", 1) for dependency in dependencies)

    constraints = (ROOT / FLOOR_CONSTRAINTS).read_text(encoding="utf-8")
    assert sorted(constraints.splitlines()) == expected
