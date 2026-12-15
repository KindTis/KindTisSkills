# 위키 운영 규칙

## 4층 관리

1. 최신 합의는 `systems/`와 `content/`에 반영한다. 소유 문서 한 곳에서 규칙을 고치고 다른 문서는 링크한다. 절에 고유한 명시적 앵커를 사용할 수 있다. 근거가 없는 수치와 충돌은 미결로 분리한다. 코드로 관측한 사실은 합의와 구분하고 문서 끝의 `## 구현·검증 위치`에 경로·검사와 관측값을 적는다.
2. 승인된 결정마다 `changes/CHG-n.md`를 1부터 연속해서 추가한다. 첫 줄은 `# CHG-n · 날짜 · 제목` 형식이다. 배경·결정·영향·관련 명세와 줄 시작의 `- 발행 작업: `, `- 취소 작업: ` 뒤에 ID들을 쉼표로 쓴다. 없으면 없음으로 적는다. 기존 이력은 보존한다.
3. `backlog/<domain>.json`의 tasks 배열이 작업 원본이다. 도메인별 대문자 3~5자와 양의 정수로 새 ID를 부여한다. 작업마다 id, title, doc(위키 기준 Markdown 경로), stage(로드맵 표의 번호 없는 이름), criteria(관측 가능한 기준), prereq(선행 ID 배열), status(todo), chg(발행 CHG)를 둔다. related는 관련 ID 배열이다. 단계 이름을 유지하며 필수 선행과 권장 순서를 구분한다.
4. 작업표·색인·변경 목록과 선택적 데이터 표·오라클은 자동 생성 영역을 직접 편집하지 않는다. 병합 때 원장·명세·데이터·생성 경계 앞 안내를 먼저 합치고 다시 생성한다.

## 편집과 완료

위키 폴더에서 Python 3.10 이상을 사용한다. UTF-8 BOM 없이 저장한다. `python tools/check_wiki.py --refs ID`로 참조를 살피고 원본을 수정한다. `--write`로 생성하고 옵션 없이 검사한다. `python tools/task_brief.py ID`로 명세·결정·선행을 확인한다. Jira 연동 시 wiki-config.json의 jira_key와 프로젝트 지침의 보드가 일치해야 한다.

완료된 ID를 다시 열거나 그 기준·연결을 바꾸지 않는다. 새 요구는 새 CHG와 ID로, 기존 명세의 결함은 chg 없이 `backlog/fix.json`의 FIX-n과 related로 기록한다. 취소 결정에 ID를 적고 `python tools/check_wiki.py --cancel ID --by CHG-n`을 쓴다. 선행 및 필수 검증을 충족한 작업만 `python tools/check_wiki.py --done ID`로 완료한다. Jira가 있으면 이때 `--jira KEY-n`을 붙인다. 승인된 커밋은 코드·구현 근거·원장·생성물을 함께 넣고 `KEY-n [CHG-n / ID] 요약`을 쓴다. 코드를 먼저 커밋한 경우에만 최초 완료 시 --commit으로 연결한다.

## 선택 데이터

data가 켜져 있으면 `data/<domain>.json`에 값을 한 번 정의하고 values.md로 확인한다. oracle 사용 시 작업의 oracle_target은 파일명에서 확장자를 뺀 도메인이다. 프로젝트에서 실제로 추출한 같은 구조의 도메인별 JSON을 `python tools/wiki_oracle.py --compare runtime.json --target 도메인`으로 완료 전후 대조한다. 마지막 todo가 사라진 도메인은 전체 일치해야 한다. 런타임 추출 근거가 없으면 통과로 처리하지 않는다.

## 프로젝트별 실행 조건

프로젝트의 실제 검사 명령과 완료 기준, 사용자 인수 조건은 이 절에 유지한다.
