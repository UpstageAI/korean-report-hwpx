import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]   # 패키지 루트 + 샘플 모듈(tests/)


@pytest.fixture(scope="session", autouse=True)
def block_hancom_commands():
    from korean_report_hwpx.engine import hancom

    def unexpected(command, **kwargs):
        pytest.fail(f"가짜 응답을 지정하지 않은 한글 제어 명령: {command}")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(hancom, "subprocess", SimpleNamespace(run=unexpected))
        yield


@pytest.fixture(scope="session", autouse=True)
def local_file_roots(tmp_path_factory):
    # 기존 시험의 임시 출력·그림을 허용 폴더 안에 둔다.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path_factory.getbasetemp()))
        yield


@pytest.fixture(scope="session")
def report_builds(tmp_path_factory):
    from korean_report_hwpx.engine import report
    from sample_builds import sample_builds
    from sample_report import SAMPLE_REPORT

    with sample_builds(report.ministries() + [""], report.compose, SAMPLE_REPORT,
                       tmp_path_factory.mktemp("reports")) as builds:
        yield builds
