"""도구 호출자가 다음 행동을 고르는 데 쓰는 오류 종류."""

INPUT = "입력"
OUT_OF_SCOPE = "범위 밖"
ERROR_KINDS = (INPUT, "조회 실패", "시간 초과", OUT_OF_SCOPE, "조회 상한")


class ClassifiedValueError(ValueError):
    def __init__(self, message: str, *, kind: str = INPUT):
        super().__init__(message)
        self.kind = kind
