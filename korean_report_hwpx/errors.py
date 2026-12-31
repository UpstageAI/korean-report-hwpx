"""도구 호출자가 다음 행동을 고르는 데 쓰는 오류 종류."""

INPUT = "입력"
OUT_OF_SCOPE = "범위 밖"
ERROR_KINDS = (INPUT, "조회 실패", "시간 초과", OUT_OF_SCOPE, "조회 상한")

# '범위 밖' 답(없는 도구를 부른 답 포함)에만 붙이는 고정 글. 사용자가 넣은 값이나 오류 내용을 이어 붙이지 않는다.
ISSUE_GUIDE = (
    "이 도구가 지원하지 않는 경우입니다. 필요한 기능이면 여기에 알려 주세요: "
    "https://github.com/UpstageAI/korean-report-hwpx/issues/new/choose (개인정보·API 키는 넣지 마세요)"
    " / Not supported by this tool. If you need it, tell us here: "
    "https://github.com/UpstageAI/korean-report-hwpx/issues/new/choose (do not include personal data or API keys)"
)


class ClassifiedValueError(ValueError):
    def __init__(self, message: str, *, kind: str = INPUT):
        super().__init__(message)
        self.kind = kind
