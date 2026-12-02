# 민원 회신문·기안문 본문 굵게 표시

지시 ID `지시-2026-12-02-084`

## 변경 사항

- `engine/official.py`는 l1~l6, 일반 문단, 줄 목록, 표 칸, 표 제목 등의 본문에 있는 `**…**`를 굵은 HWPX 글자 속성으로 변환한다. 짝이 없는 별표는 원문대로 남긴다. 번호와 탭에는 기존 속성을 적용한다.
- `engine/compose.py`의 공용 표 조립에 선택 인자를 추가했다. 회신문·기안문은 강조 구분자를 뺀 텍스트로 칸 너비, 줄바꿈, 정렬, 쪽 나눔을 계산한다. 보고서·보도자료는 기존 표 조립 경로를 사용한다.
- `server.py`에서 두 문서 유형의 제목·목록·링크 마크다운 표기를 `check_structure`와 `build_document`의 경고에 입력 위치와 함께 표시한다. 마크다운 내보내기에는 `**`를 유지하고, 민원 회신문 작성 가이드에 굵게 사용 기준을 추가했다.

## 시험

```sh
cd ~/work/mcp/krh-civil-reply && PYTHONPATH=$PWD ../korean-report-hwpx/.venv/bin/python -m pytest -q tests
```

**1,013 passed in 48.27s.** 추가한 `tests/test_letter_bold.py`에서 두 문서 유형의 HWPX 굵은 속성, 짝 없는 별표, 마크다운 내보내기, 표 칸 크기, 경고 위치와 작성 가이드를 검증했다.

## 전후 화면

| 변경 전 | 변경 후 |
| --- | --- |
| [첫 페이지 PNG](letter-bold/before-01.png) | [첫 페이지 PNG](letter-bold/after-01.png) |

같은 민원 회신문 원고의 본문 두 곳에 `**14일 이내**`를 넣었다. 변경 전에는 별표가 화면에 표시되고, 변경 후에는 별표 없이 해당 문구가 굵게 표시된다.

`ieumoffice render --page 1`은 두 HWPX 모두 PDF 변환을 시작하는 중 IeumOffice 앱이 `SIGABRT`로 종료됐다. 비교 이미지는 IeumOffice에 포함된 HWP 엔진의 인쇄용 SVG 출력에서 macOS AppKit으로 PNG를 만들어 확보했다.

## 작업 브랜치

이 체크아웃의 Git 메타데이터는 형제 레포 `korean-report-hwpx/.git`에 있다. 레포 밖 쓰기 제한으로 `git switch -c feat/letter-bold`가 브랜치 잠금 파일을 생성하지 못했다. 변경 파일은 `feat/civil-reply-http` 워킹 트리에 있다.
