"""환경변수 이름과 별칭. 값은 각 기능이 설정을 요청할 때 읽는다."""
import os

ENV_NAMES = {
    "out_dir": ("KOREAN_REPORT_HWPX_OUT_DIR", "KOREAN_GOV_DOCS_OUT_DIR"),
    "letters_dir": ("KOREAN_REPORT_HWPX_LETTERS_DIR",),
    "asset_dir": ("KOREAN_REPORT_HWPX_ASSET_DIR",),
    "http_token": ("KOREAN_REPORT_HWPX_HTTP_TOKEN",),
    "public_url": ("KOREAN_REPORT_HWPX_PUBLIC_URL",),
    "port": ("PORT",),
}


def get(key: str) -> str | None:
    """등록 순서대로 첫 번째 비어 있지 않은 값을 돌려준다."""
    for name in ENV_NAMES[key]:
        value = os.environ.get(name)
        if value:
            return value
    return None
