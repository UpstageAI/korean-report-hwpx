"""저장 경로의 옛 이름, 우선순위와 패키지의 설정 읽기 위치를 확인한다."""
import ast
from pathlib import Path

from korean_report_hwpx import local_files, settings


def test_output_directory_alias_and_precedence(monkeypatch, tmp_path):
    current = "KOREAN_REPORT_HWPX_OUT_DIR"
    legacy = "KOREAN_GOV_DOCS_OUT_DIR"
    monkeypatch.delenv(current, raising=False)
    monkeypatch.setenv(legacy, str(tmp_path / "old"))
    assert local_files.output_root() == tmp_path / "old"
    monkeypatch.setenv(current, str(tmp_path / "new"))
    assert local_files.output_root() == tmp_path / "new"
    monkeypatch.setenv(current, "")
    assert local_files.output_root() == tmp_path / "old"
    monkeypatch.delenv(legacy)
    assert local_files.output_root() == Path.home() / "korean-report-hwpx"


def test_environment_access_is_confined_to_settings():
    module = Path(settings.__file__).resolve()
    violations = []
    for path in module.parent.rglob("*.py"):
        if path == module:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        os_names = {alias.asname or "os" for node in ast.walk(tree) if isinstance(node, ast.Import)
                    for alias in node.names if alias.name == "os"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "os":
                if any(alias.name in {"environ", "environb", "getenv", "getenvb", "*"} for alias in node.names):
                    violations.append((path.name, node.lineno))
            elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                  and node.value.id in os_names and node.attr in {"environ", "environb", "getenv", "getenvb"}):
                violations.append((path.name, node.lineno))
    assert not violations
