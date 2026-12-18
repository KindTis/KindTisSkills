# Blender 공통 검사와 전후 비교

프로젝트의 기존 검증이 충분하면 재사용한다. 아래 도구는 Blender 5.2 백그라운드에서 저장본의 현재 장면·뷰 레이어·프레임을 읽고 별도 결과만 쓴다. 새 출력 경로를 지정한다. 프로젝트별 축·단위·구도와 대상 이름은 호출자가 정한다. 전체 JSON이나 이미지를 매번 전송하지 말고 필요한 결과와 원본 위치를 전달한다.

## 한 저장본에서 검사와 촬영 묶기

`--blind`를 촬영 또는 외부 이미지 비교에 더하면 `blind/`에 현재 원본과 주 참조를 순번으로 복사하고 이전본 없는 모음을 만든다. 첫 판정에는 이 폴더와 목표·제약, 필요한 구도 설명만 중립적인 위치에서 공유한다. 원본 픽셀·메타데이터 속 이력은 지우지 않으므로 식별 표기가 없는 입력을 쓴다. 판정 후 `--previous` 또는 `--external-before`로 만든 일반 모음에서 이전 우수 부위와 회귀를 대조한다.

메시 검사 시 `collections.json`에는 선택 범위의 컬렉션별 삼각형 수와 이전 검사 대비 증감량이 기록된다. 여러 컬렉션에 연결된 객체는 각각에 포함되므로 전체 수는 summary.json을 쓴다. 증가한 부위의 실루엣과 접합이 실제로 개선됐는지 확인한다.

통합 담당은 첫 저장본에서 재사용할 구도를 정한다. 초안은 전체와 대표 난점을 판별할 시점만 `--only`로 촬영한다. 같은 범위의 수정본에는 `--previous`를 지정한다. summary.json의 affected_collections와 changes.json으로 범위를 좁히되, 사라진 접촉과 가려짐·그림자·주변 연결도 고려한다. 예를 들어 접합부만 바뀌면 해당 부분과 주변을 보여 주는 구도로 먼저 확인한다. 직전 검수의 필수 수정과 형상 검사를 마친 뒤 납품용 전체 시점을 한 번에 촬영한다. 검수자는 모음과 필요한 원본만 연다.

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
- `--groups "Body" "Trim"`은 현재 뷰 레이어에서 하위 컬렉션을 포함한 표면의 교차 쌍과 고립 객체를 groups.json에 기록한다. 같은 그룹과 메시 범위를 비교하면 변경 객체의 교차와 사라진 쌍(lost)·새 쌍(gained)을 구분한다. 같은 Blender 버전에서 `--mesh --previous`로 전체 메시를 비교하면 기존 경계 상자가 있는 불변 객체끼리의 교차를 재사용한다(`reused_objects`). 선택 밖의 접촉·완전 내포·접선은 누락될 수 있고 이름 변경도 쌍의 변화로 나타난다.
- 깊게 접거나 밀어낸 부분은 `--self-check "Shell" "Trim"`으로 평가 메시에서 정점을 공유하지 않는 면끼리의 교차를 확인한다. `--mesh --self-check`는 전체, `--objects`와 이름 없는 `--self-check`는 선택 범위를 검사한다. 이때 summary.json의 self_scan은 검사 수·면이 없어 건너뛴 수·교차가 있는 객체를, self_contacts.json은 객체별 교차 쌍 수와 면 번호 예시를 담는다. 인접 면의 뒤집힘이나 의도한 겹침은 단면으로 판정한다.
- `--contact 이름A 이름B 허용치`는 쌍마다 반복한다. contacts.json은 실제 표본 결과이며 changes.json의 related_pairs는 지정된 쌍 중 변경 객체가 속한 항목이다. 인접 관계 전체를 추론하지 않는다.
- `--view`와 중심·크기를 주면 views/의 원본 PNG와 sheet.png를 생성한다. 단독 모음은 시점 입력 순으로 왼쪽 위부터 읽는다. 이전 묶음 지정 시 같은 시점의 이전·현재를 행마다 배치하고 원본 크기 비교용 compare.html도 만든다. 이전에도 요청한 검사·시점의 자료가 있어야 한다.
- `--reference 시점명 사진경로`로 참조 열을 채운다. 한 사진에 여러 구도가 있으면 `--reference-box 시점명 왼쪽 위 오른쪽 아래`로 해당 칸의 영역만 지정한다. 원본 좌상단 기준 픽셀이며 오른쪽·아래는 제외한다. `--tile 384`는 칸 크기다. 자동 정합은 하지 않으므로 공통 기준점의 크기와 위치를 맞추고 세부는 원본으로 본다. summary.json의 grid에 열 순서와 영역을 남긴다.

하나의 조립체에서 서로 닿은 채 통째로 떠 있는 부품도 찾으려면 같은 실행에 `--groups "Scene Collection"`을 추가한다. 실제 장면의 최상위 컬렉션 이름을 쓴다. summary.json의 components는 표면 교차로 이어진 묶음 수이며 groups.json에는 큰 묶음부터 객체명이 담긴다. 설계상 분리된 묶음이나 미세한 틈은 관련 객체만 `--contact` 또는 단면으로 확인한다. 뷰 레이어 밖과 한 객체 내부의 분리는 검사하지 않는다.

## 장면 준비와 저장본 보호

- 설치된 Blender 버전과 API를 확인한다. 빈 장면에서 시작할 때만 `blender -b --factory-startup --python-exit-code 1 -P build.py`로 실행한다. 부위·컬렉션·재질에 이름을 붙이고 난수 시드를 고정한다. 재현에 필요한 입력과 코드는 작업 폴더에서 상대 경로로 연결한다. 중간 저장본을 다시 열 필요가 없는 연속 작업은 한 번에 실행하고 검수할 버전을 별도로 저장한다.
- 기존 작업은 마지막으로 검수한 원본을 복사해 `blender -b --factory-startup input.blend --python-exit-code 1 -P revise.py`로 열고 대상만 수정한다. 사용자 애드온이 필요한 파일은 의존성을 확인하고 필요한 기능만 격리해 실행한다. 저장 위치 밖의 쓰기를 제한할 때는 해당 프로세스의 썸네일 생성도 끈다. 이전 생성 코드를 다시 실행해 후속 수정을 지우지 않는다. 생성기와 수작업 경계를 구분하고 같은 저장본에서 검수·내보내기를 이어간다.
- 열린 장면 조사, 대화형 부분 수정 등에는 MCP를 쓸 수 있다. 사용할 때 도구 노출·연결·버전·현재 장면을 확인하고 같은 인스턴스의 변경은 직렬로 실행한다. 사용자 장면을 초기화하거나 창과 포커스를 바꾸지 않는다. MCP가 없어도 파일 기반 작업은 계속한다.

## 기존 도구 단독 실행

```powershell
& blender @run current.blend @check "$s/inspect_mesh.py" -- --out mesh.json
& blender @run current.blend @check "$s/check_contact.py" -- --objects Base Cap --tolerance 0.001 --out contact.json
& blender @run current.blend @check "$s/render_views.py" -- @rig --view detail 1 -1 1 --out detail
python -B "$s/compare_views.py" prior/views detail --out compare.html
```

## 서로 다른 구도와 기존 촬영 재사용

`--view` 대신 `--profile rig.json`으로 한 번에 촬영한다. 방향·중심·크기는 기존 명령과 같은 의미다. 시점별로 up, crop, size와 lighting(studio 또는 rim)을 지정할 수 있다.

```json
{"preview":["whole"],"views":[
  {"id":"whole","target":[0,0,1],"direction":[1,-1,0.4],"scale":3,"size":[640,800]},
  {"id":"edge","target":[0.2,0,1],"direction":[1,0,0],"scale":0.6,"size":[640,480],"lighting":"rim"}
]}
```

```powershell
& blender @run prior.blend @check "$s/review_bundle.py" -- --mesh --profile rig.json --out preview
& blender @run current.blend @check "$s/review_bundle.py" -- --mesh --profile rig.json --all-views --previous preview --mesh-only-previous --out complete
```

반복 촬영할 때는 전체와 대표 난점에 필요한 시점만 preview에 지정한다. 생략하면 기존처럼 전부 촬영한다. `--only edge`는 지정한 시점만, `--all-views`는 전체를 촬영한다. 참조도 이번에 촬영하는 시점만 넘긴다. 동일한 구도의 전후 비교에는 이전 묶음에 해당 시점이 있어야 한다. 초안에서 납품 구도로 확장할 때 `--mesh-only-previous`는 이전 묶음의 형상·그룹 비교를 유지하고 촬영만 새 기준으로 시작한다.

프로젝트 고유 촬영은 `--external edge after.png --external-before edge before.png --reference edge photo.png`처럼 각 시점별로 입력해 재촬영 없이 모음을 만든다. 이전 이미지는 선택 사항이며 지정하면 모든 ID를 맞춘다. 외부 이미지는 원본 저장본 및 촬영 조건의 일치가 검증되지 않으므로 summary.json에 별도로 표시한다. 이때 `--previous`는 메시 비교에만 쓴다.

## 결과 해석

- [메시](../scripts/inspect_mesh.py)는 월드 좌표 범위와 평가 후 삼각형 수, 열린 경계·고립·세 면 이상 공유하는 모서리 수와 반전 변환을 기록한다. `--objects` 뒤에 정확한 이름을 열거하면 해당 대상만 본다. 기본은 현재 뷰 레이어의 메시·커브·텍스트·서피스이며 숨긴 보조물도 포함될 수 있다. 별도 인스턴스는 펼쳐 세지 않는다. 열린 경계는 설계 의도와 대조한다.
- [접촉](../scripts/check_contact.py)은 교차 삼각형 쌍과 양방향 정점→상대 표면 최근접 거리·좌표, 허용 범위 안과 뒤쪽의 표본 수를 구한다. 상대 면 법선 방향 최소 변위(`min_normal_offset`)가 음수면 같은 위치의 실제 거리(`min_offset_distance`)와 비교한다. 단위는 Blender 단위다. 변위의 절댓값과 거리가 크게 다르거나 모서리·열린 면·뒤집힌 법선이 있으면 부호만으로 겹침을 판단하기 어렵다. 의심 위치(`min_offset_pair`)의 단면을 확인한다.
- 닫힌 표면의 겹침이 의심되면 `--contact`에 `--probe-inside`를 더한다. 허용치보다 뒤쪽인 표본에서만 세 방향 광선의 교차 횟수가 모두 홀수면 내부, 모두 짝수면 외부로 추정한다. 불일치와 탐색 한도 초과는 `behind_probe.uncertain`이다. 열린 면·겹친 외피·극히 얇은 면에는 부적합하며 전체 무관통을 보장하지 않는다.
- [렌더](../scripts/render_views.py)는 중성 재질과 시점 기준 조명의 Cycles 정사영이다. `--target`은 중심, `--scale`은 긴 변의 월드 길이, `--view 이름 X Y Z`는 중심에서 카메라를 향하는 방향이다. 이름은 영문자·숫자·밑줄·하이픈만 쓰며 소문자로 저장한다. 기본 위쪽은 +Z다. 수직으로 내려다볼 때는 평행하지 않은 `--up`을 지정한다. 픽셀 크기는 `--size 폭 높이`, 샘플은 `--samples`로 지정한다. 부분 비교는 양쪽에 같은 `--crop 왼쪽 위 오른쪽 아래`를 준다. 좌상단 원점이며 끝 좌표는 제외한다.
- [비교](../scripts/compare_views.py)는 일반 Python 3.11 이상에서 새 렌더의 시점 또는 `--views`로 고른 시점만 원본 PNG와 함께 독립 HTML에 담는다. 두 폴더의 views.json과 이미지 해시, 기록된 촬영 조건을 검사한다. 프로젝트별 장면·가시성·외부 의존성과 실제 대상의 일치는 별도로 확인한다. 스크립트 자동 실행이 필요한 리그나 프로젝트 전용 렌더는 승인된 기존 촬영 경로를 사용한다.
