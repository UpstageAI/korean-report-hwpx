import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]   # 패키지 루트 + 샘플 모듈(tests/)


@pytest.fixture(scope="session", autouse=True)
def local_file_roots(tmp_path_factory):
    # 기존 시험의 임시 출력·그림을 허용 폴더 안에 둔다.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path_factory.getbasetemp()))
        yield
