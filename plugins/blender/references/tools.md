# Blender 공통 검사와 전후 비교

프로젝트의 기존 검증이 충분하면 재사용한다. 아래 도구는 Blender 5.2 백그라운드에서 저장본의 현재 장면·뷰 레이어·프레임을 읽고 별도 결과만 쓴다. 새 출력 경로를 지정한다. 프로젝트별 축·단위·구도와 대상 이름은 호출자가 정한다. 전체 JSON이나 이미지를 매번 전송하지 말고 필요한 결과와 원본 위치를 전달한다.

## 한 저장본에서 검사와 촬영 묶기

PowerShell에서 플러그인 루트를 기준으로 실행한다. 설치본의 modeling/SKILL.md에서 스크립트 디렉터리는 `../../scripts`이다. Blender 경로와 파일명, 좌표, 단위는 실제 대상에 맞춘다. 각 명령의 종료 코드와 결과 파일을 확인한다.

```powershell
$s = (Resolve-Path ./scripts).Path
$run = @('-b','--factory-startup','--disable-autoexec')
$check = @('--python-exit-code','1','-P')
$rig = @('--target','0','0','0','--scale','4','--up','0','0','1','--size','1024','768')
$checks = @('--mesh','--contact','Base','Cap','0.001')
& blender @run prior.blend @check "$s/review_bundle.py" -- @checks @rig --view side 1 0 0 --view detail 1 -1 1 --out prior
if ($LASTEXITCODE) { throw '이전 검사 실패' }
& blender @run current.blend @check "$s/review_bundle.py" -- @checks @rig --view detail 1 -1 1 --previous prior --out current
```

[review_bundle.py](../scripts/review_bundle.py)는 다음 선택 항목만 실행한다. 단독 검사도 가능하다. 종료 코드 0과 새 summary.json이 모두 있어야 실행이 완료된 것이다. 품질 판정은 별도로 한다.

- `--mesh` 또는 `--objects 이름 …`으로 전체 또는 일부 객체를 검사한다. 같은 선택 범위의 이전 묶음을 `--previous 폴더`로 주면 이름별 추가·삭제, 평가된 로컬 정점·연결 구조, 월드 변환, 소속 컬렉션과 객체 렌더 숨김 변경을 changes.json에 남긴다. 이름 변경은 삭제와 추가로 기록한다. 동일한 장면·단위·프레임·뷰 레이어에서 비교한다. 재질·법선·가려짐 등 목록 밖의 변경은 따로 확인한다.
- `--contact 이름A 이름B 허용치`는 쌍마다 반복한다. contacts.json은 실제 표본 결과이며 changes.json의 related_pairs는 지정된 쌍 중 변경 객체가 속한 항목이다. 인접 관계 전체를 추론하지 않는다.
- `--view`와 중심·크기를 주면 views/의 원본 PNG와 sheet.png를 생성한다. 단독 모음은 시점 입력 순으로 왼쪽 위부터 읽는다. 이전 묶음 지정 시 같은 시점의 이전·현재를 행마다 배치하고 원본 크기 비교용 compare.html도 만든다. 이전에도 요청한 검사·시점의 자료가 있어야 한다.
- `--reference 시점명 사진경로`로 선택한 행에만 참조 열을 채울 수 있다. 열 순서는 참조·이전·현재 중 지정한 순서이며 summary.json의 grid에 기록한다. `--tile 384`는 모음 칸 크기다. 참조는 자동 정합되지 않는다. 모음에서 판별하기 어려운 세부는 원본을 열어 확인한다.

## 기존 도구 단독 실행

```powershell
& blender @run current.blend @check "$s/inspect_mesh.py" -- --out mesh.json
& blender @run current.blend @check "$s/check_contact.py" -- --objects Base Cap --tolerance 0.001 --out contact.json
& blender @run current.blend @check "$s/render_views.py" -- @rig --view detail 1 -1 1 --out detail
python -B "$s/compare_views.py" prior/views detail --out compare.html
```

## 결과 해석

- [메시](../scripts/inspect_mesh.py)는 월드 좌표 범위와 평가 후 삼각형 수, 열린 경계·고립·세 면 이상 공유하는 모서리 수와 반전 변환을 기록한다. `--objects` 뒤에 정확한 이름을 열거하면 해당 대상만 본다. 기본은 현재 뷰 레이어의 메시·커브·텍스트·서피스이며 숨긴 보조물도 포함될 수 있다. 별도 인스턴스는 펼쳐 세지 않는다. 열린 경계는 설계 의도와 대조한다.
- [접촉](../scripts/check_contact.py)은 지정한 두 표면의 BVH 교차 삼각형 쌍과 양방향 정점→상대 표면 최소 표본 거리, 최근접 좌표와 허용 거리 안의 정점 수를 구한다. 거리·좌표·허용치는 Blender 단위다. 표본 사이의 접촉, 완전 내포, 동일 평면, 퇴화면에서는 누락이 가능하다. 교차 쌍 수는 관통 깊이가 아니다. 필요하면 단면과 실제 가동 상태를 본다.
- [렌더](../scripts/render_views.py)는 중성 재질과 시점 기준 조명의 Cycles 정사영이다. `--target`은 중심, `--scale`은 긴 변의 월드 길이, `--view 이름 X Y Z`는 중심에서 카메라를 향하는 방향이다. 이름은 영문자·숫자·밑줄·하이픈만 쓰며 소문자로 저장한다. 기본 위쪽은 +Z다. 수직으로 내려다볼 때는 평행하지 않은 `--up`을 지정한다. 픽셀 크기는 `--size 폭 높이`, 샘플은 `--samples`로 지정한다. 부분 비교는 양쪽에 같은 `--crop 왼쪽 위 오른쪽 아래`를 준다. 좌상단 원점이며 끝 좌표는 제외한다.
- [비교](../scripts/compare_views.py)는 일반 Python 3.11 이상에서 새 렌더의 시점 또는 `--views`로 고른 시점만 원본 PNG와 함께 독립 HTML에 담는다. 두 폴더의 views.json과 이미지 해시, 기록된 촬영 조건을 검사한다. 프로젝트별 장면·가시성·외부 의존성과 실제 대상의 일치는 별도로 확인한다. 스크립트 자동 실행이 필요한 리그나 프로젝트 전용 렌더는 승인된 기존 촬영 경로를 사용한다.
