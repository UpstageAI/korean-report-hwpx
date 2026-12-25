계획서와 결과보고 구성을 추가했습니다. `get_writing_guide`·`check_structure`·`build_document`에 `doc_type="plan"`(계획서) 또는 `"result"`(결과보고)를 넣습니다. 서식은 보고서와 같습니다.

- 전용 블록: 일정표(`schedule`), 예산표(`budget`), 정산표(`settlement`), 사진(`photos`). 합계·집행률·잔액은 서버가 셈하고, 산출 근거가 "단가×수량"이면 금액과 맞는지 검산합니다. 보통 보고서와 붙임에도 쓸 수 있습니다.
- 계획서에 배경·내용·일정·예산이, 결과보고에 개요·결과·예산 집행·향후 계획이 보이지 않으면 `warnings`에 알립니다.
