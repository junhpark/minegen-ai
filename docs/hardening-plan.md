# MineGen-AI — 1차 수동 수락 후속 계획 (Hardening, 2-PR 속도 모드)

- 기준: `junhpark/minegen-ai` main `62faf93` (2026-10-04, PR #52 머지, Phase 23C까지 완료)
- 입력: 2026-10-06 수동 수락 결과 18개 항목 + 2차 검증의견(H0–H4 제안) + 그에 대한 평가
- 성격: **실행 계획서이자 Claude Code 지시문의 원본.** 코드·문서·규칙은 아직 바꾸지 않았다.
- 권장 위치: 리포지토리 `docs/hardening-plan.md` (PR-1 첫 커밋에 포함). Claude Code 지시는 "docs/hardening-plan.md §2를 읽고 PR-1을 수행하라"처럼 절 번호로 가리킨다.
- 변경 요지: **중간 수동 수락 없음, PR 2개, 결정 필요 항목은 전부 여기서 확정.**

> 읽지 못한 것: 지정된 YouTube 영상(M9A_Gybcf3U)은 확인하지 못했다. Cut & Fill 기본값은 SME Mining Reference Handbook 10장과 Hard Rock Miner's Handbook §3 근거로 확정했다(§6). 모든 값이 명시적 파라미터이므로 영상 근거로 나중에 기본값만 바꾸면 된다.

---

## 0. 실행 방식

### 0.1 원칙

1. **수동 수락은 마지막에 한 번.** 그 대신 각 PR은 자동 e2e(Playwright, `e2e` 마커)로 Setup→Export 전체 흐름을 BASELINE 시나리오에서 통과시킨다. 이것이 중간 수락의 대체물이다.
2. **PR 2개.** PR-1 = 정확성 + 워크플로 셸, PR-2 = 엔진 + 분석 + 데모. 각 PR 안에서는 커밋을 작업 패키지(H0–H4) 단위로 나누고, 커밋마다 FAST, PR 닫을 때 FULL(rule 181).
3. **rule 126 그대로.** 로컬 커밋은 자유, push/PR/merge는 Park의 건별 승인. PR당 승인 2회(push, merge)이므로 총 4회.
4. **폴백 하나만.** PR-2의 FULL 종료가 막히면(세션 컨텍스트 소진 또는 골든 비교 미해결) §5의 커밋 4/5 경계에서 PR-2a(엔진)/PR-2b(분석·데모)로 쪼갠다. 그 외 분할 없음.
5. **결정은 이 문서가 한다.** §10의 기본값은 전부 명시적 파라미터로 들어가므로 수락 후 바꾸는 비용은 한 줄이다.

### 0.2 작업 패키지와 PR 매핑

| 패키지 | 내용 | PR |
|---|---|---|
| H0 정확성 | TABULAR Level Development, Walkthrough Go To, ⓘ 팝오버, 분기점 검은 판 진단 | PR-1 |
| H1 셸 | 리본·스테퍼·3분할·상태줄, Setup(Scenario+Method), Reset(백엔드 단일 authority), Export 이동, View 패널, Option n 표기 | PR-1 |
| H2 엔진 | Cut & Fill 두 축 + 패널 + sill mat, MineExchange 1.3.1 additive, Shaft mesh + 스펙 편집기 | PR-2 |
| H3 4D·분석 | timeseries 프로젝션, 4D 반복·우측 그래프, 전체창 Analysis, Planning IRR, 민감도, 공정 what-if | PR-2 |
| H4 데모 | 사전 생성 데모 3개, Demos 메뉴, 데모 모드(viewer-only·auto tour·4D loop) | PR-2 |

HF Space 배포(D0)는 두 PR 머지와 최종 수락 뒤 별도.

### 0.3 2차 검증의견 반영 결과

| 리뷰어 제안 | 판정 | 근거 |
|---|---|---|
| H0–H4 명칭, Phase 24 번호 미사용 | 수용 | 출처는 `H2-CF (21B/C hardening)`식으로만 기록 |
| Reset authority는 backend 하나 | 수용 + 보정 | preview와 실행 DELETE가 **같은** `artifact_registry.invalidated_by()` 출력을 반환. 프런트 `invalidation.ts` 미러 폐기(§4.4) |
| Method 변경 시 World 유지 | **반대** | rule 40/119/151 + world commit record와 충돌하는 아키텍처 변경인데, World는 같은 seed의 순수 함수라 재생성 비용이 작다. UX 문구만 "Layout 이후 초기화"로(§4.3) |
| L01 제외 + "coverage 불변" 증명 | **대체** | L01 제외는 L01–L02 구간 손실이 정의상 따라온다(rule 76/195). 수락 기준을 legacy↔layout-v2 parity + 명시적 unserved 보고 + typed 힌트로(§3.1) |
| C&F 두 축 분리 | 수용 + **보정** | 축은 독립이 아니다. OVERHAND+SHALLOW_TO_DEEP는 cemented sill mat 없이 성립하지 않는다(§6.3). UNDERHAND는 typed UNSUPPORTED |
| maxConcurrentPanels 등 명시 | 수용 | registry canonical default(rule 194 방식), UI 노출 |
| MineExchange 1.4 유예 | 수용 (조건) | 새 파라미터를 exporter가 조용히 빠뜨리는 상태는 불가 → 1.3.1 additive patch(§6.6) |
| Shaft mesh 포함 | 수용 | `ShaftLayer.tsx`는 `<line>`만, `development_mesh.py:81 KIND_ORDER`에 shaft 없음 — 실제로 빠져 있었다 |
| hostRockDensity 2.7 silent default 금지 | 수용 | `scenario.geology.hostRockDensity` optional, 없으면 m³만 |
| Planning IRR·gross-revenue 민감도 먼저, 금속가격은 별도 | 수용 | IRR 비존재는 typed(§8.3) |
| Demo=H4, HF=D0 | 수용 | |
| 단계별 수동 수락 | **폐기(Park 결정)** | 자동 e2e로 대체, 수락은 마지막 한 번 |

---

## 1. 수락 항목 → 원인 → 패키지

| # | 지적 | 코드 사실 | 패키지 |
|---|---|---|---|
| 1 | UI가 시원하지 않고 이해가 어렵다 | 좌측 320 px 패널에 Scenario·Export·탭·카드·Layers가 세로로 쌓임. 스테퍼 없음(`PanelTabs.tsx`). `nextActionVariant`가 카드마다 독립이라 주 버튼이 동시에 여러 개 | H1 |
| 2 | 중간 단계 초기화 | 삭제·리셋 엔드포인트 없음(DELETE는 `api/results.py:131` 하나). 캐스케이드는 `DesignService._invalidate_downstream(scenario_id, *written, source)`(`design_service.py:334-336`)가 쓰기 직후에만 호출 | H1 |
| 3 | 시나리오 선택 → Generate World 순서 혼동 | `ScenarioPanel.tsx`: Generate world(:188)가 New scenario 폼(:208) 위, 'New synthetic mine'은 회색 | H1 |
| 4 | Export가 맨 앞 | `ScenarioPanel.tsx:328-373` 항상 펼쳐진 채 탭 위 | H1 |
| 5 | ⓘ 설명 잘림 | `InfoPopover.tsx:64` `absolute top-5 right-0 w-56`, 클램프·플립 없음. `<aside>` `overflow-y-auto` | H0 |
| 6 | 대표 데모 1–2개 | 사전 생성 시나리오 없음 | H4 |
| 7 | 텍스트 과다, 컨트롤 좌·진행 우 | 우측 패널이 모든 모드에서 `InspectorPanel`. 상태·지표·실패 사유가 전부 좌측 카드 안 | H1 |
| 8 | TABULAR Level Development 실패 | **재현.** `levels/builder.py:500-508` 해석적 교점이 무한 footwall 평면과의 교점이라 `v` 범위 미검사. L01 고도 `z_max − top_margin`은 hanging-wall 상단 기준이라 footwall 상단보다 `T·cos(dip)` 높음. seed 42: 11.87 m > 10 m → sdf 2.1206 m(UI 2.121e+00). legacy는 `targets.py:199` `OUTSIDE_OREBODY_DIP_EXTENT`로 typed-reject, layout-v2 앵커(`layout/access.py:387-426`)는 `sec.empty`만 본다 | H0 |
| 9 | 4D 반복 재생 | `timelineStore.ts:8-23` loop 없음. `TimelineControl.tsx:44-48` 끝에서 clamp+pause | H3 |
| 10 | Layers → 뷰 전용 패널 | `LayerPanel`이 좌측 aside 마지막에 접힌 채 | H1 |
| 11 | Go To 사라짐, 분기점 안 보임 | `teleport.ts:25-48` 대상 = network SUCCESS의 `LEVEL_ENTRY` 중 램프 중심선 15 m 이내만. Layout v2 진입점은 분기점에서 ≥ 6×폭(30 m) → 목록이 Portal만 남거나 levels 실패→network null→드롭다운 숨김(`WalkthroughHUD.tsx:68-88`). `RAMP_JUNCTION` 후보 없음 | H0 |
| 12 | 4D 우측 비용·채굴량 그래프 | 4D 전용 패널·수량 시계열 API 없음 | H3 |
| 13 | Analysis 전체창, cashflow 너무 작음 | `App.tsx:32` 캔버스 무조건. `CashflowTable.tsx:55-85` 48 px SVG | H3 |
| 14 | 후보 이름 1,2,3 | `LayoutComparisonPanel.tsx:30-34` 파라미터 id를 잘라 표시. id는 식별자(rule 142) → **표시만** 변경 | H1 |
| 15 | 민감도·NPV·IRR·기간 | `EconomicsConfig` 11필드, 수익 = `tonnes × gross_revenue_per_mined_tonne`. IRR·민감도는 rule 199/201이 명시 배제 → 규칙 개정 | H3 |
| 16 | Mining method 위치·시퀀스 | 마지막 탭. 적용 = scenario PUT + world 재생성, 확인창 없음(`DesignPanel.tsx:866-874`). `sublevel_interval`이 레벨 고도→램프 패밀리에 영향 → **Layout보다 앞** | H1 |
| 17 | Shaft 언제 보이나 | `specs=[]` 기본, 편집 UI 없음(`DesignPanel.tsx:646-660`), 한 station 실패 = 샤프트 전체 실패(`shafts/planner.py:420-426`), mesh 없음 | H2 |
| 18 | Cut & Fill 시퀀스 오류 | `cut_fill.py:137` 구간 하→상, `:146` 리프트 하→상, `:165` 전역 스네이크, `:301-370` `prep_deps = {access_task} ∪ {previous_cure}` → 광산 전체 단일 체인. 첫 PREP은 램프가 최심부 분기점에 닿아야(`scheduling/builder.py:313-333`). 블록·패널·필러·동시성 없음 | H2 |

---

## 2. PR-1 지시문 헤더

```text
branch: hardening-1-shell
scope: H0 (정확성 4건) + H1 (가이드형 워크플로 셸, Reset, Setup, View 패널, Option n)
비범위: 엔진 DTO·artifact 변경(Reset 엔드포인트 제외), C&F, Shaft, 4D 그래프, Analysis 대시보드, 데모
커밋 순서: §3.1 → §3.2 → §3.3 → §4.4(reset backend) → §4.1–4.3(shell) → §3.4(검은 판 진단) → 규칙·문서
게이트: 커밋마다 scripts/verify.py fast; PR 종료 시 full; frontend 4종; e2e: BASELINE Setup→Export
골든: legacy 22케이스 불변, layout-v2 FULL_SUITE byte-identical, parity 192/193 불변
규칙: 141 확장, 191 → 신규 규칙으로 대체, 신규 Reset 규칙, 신규 Go To 규칙
rule 126 보고 후 push 승인 요청
```

## 3. H0 — 정확성

### 3.1 TABULAR 최상위 레벨 (항목 8)

**재현값**: RANDOM_TABULAR seed 42 → dip 61.594°, 두께 24.942 m. L01 접촉점 `v` = −191.098 vs `half_height` 188.978. `|sdf| = (T·cos(dip) − top_margin)/sin(dip)` = 2.1206 m. L02–L13은 1e-14. `fail()`(`:420-423`)이 첫 사유만 남겨 S-05 하나로 보이지만 L01의 11개 station 전부 같은 값. C&F·R&P도 같은 루프.

**센서스(읽기 전용)**: TABULAR 21케이스 중 overshoot > 0은 `RANDOM_TABULAR-101`(2.82 m, 1/7 레벨), `-105`(7.14 m, 1/9), `-106`(1.68 m, 1/11). layout-v2 FULL_SUITE TABULAR는 0건. legacy 22케이스는 가드가 이미 있어 불변.

**수정**: 레벨 고도 생성(rule 141 단일 정의)은 건드리지 않는다. layout-v2 TABULAR 앵커의 서비스 가능성 판정에 legacy와 같은 가드를 더한다 — `|footwall_contact_v_coord(ob, z)| > half_height`인 레벨은 typed 제외 `NO_FOOTWALL_CONTACT_AT_LEVEL`(rule 141의 `NO_OREBODY_SECTION_AT_LEVEL` 선례). L01은 required set에서 빠지고 램프는 L02부터 서비스.

**보고(필수)**: `levels.json`에 `excludedLevels[] {levelId, elevation, reason, overshootM}` 와 `unservedIntervals[] {upperLevelId, lowerLevelId, reason}`. UI 레벨 단계와 Analysis Overview에 "Top level L01 excluded — footwall contact above orebody top (2.12 m). Minimum topMiningMargin for L01: 11.87 m" 형태로 표시. 힌트 값은 TABULAR 해석식 `T·cos(dip)` (dip-aware, 다른 광체형은 힌트 없음).

**수락(자동)**: (a) seed 42 재현 케이스 levels SUCCESS(12 레벨, L01 excluded); (b) RANDOM_TABULAR 골든 12건에서 layout-v2 serviceable 레벨 집합 == legacy targets의 유효 레벨 집합(parity 테스트 신설); (c) layout-v2 골든 4건 byte-identical; (d) legacy 골든·parity 192/193 불변.

**비범위·후속**: `topMarginReference = HANGING_WALL_TOP(현행) | FOOTWALL_TOP` 옵션(모든 경사 TABULAR의 레벨 고도를 바꿔 골든 계약 변경)은 이번 PR에 넣지 않는다. 최종 수락 후 별도 항목.

### 3.2 Walkthrough Go To (항목 11)

대상을 `RAMP_JUNCTION` 노드(`chainage` 보유, 램프 위에 정확히 존재)로 바꾸고 15 m 근접 판정을 버린다. network가 없을 때는 `level_accesses.json`의 junction chainage → 없으면 Effective Ramp 세그먼트 경계(rule 155: 세그먼트는 분기점에서 끊김)로 폴백해 **levels 실패와 무관하게** Portal + L01…Lnn turnout 목록을 만든다. authority는 `RAMP_JUNCTION.chainage`. LEVEL_ENTRY로의 branch teleport는 별도(20D.x).

수락(자동): levels FAILED 시나리오에서도 Portal + turnout 목록·이동. `teleport.test.ts`에 Layout v2 픽스처(진입점 30 m 이격) 추가.

### 3.3 ⓘ 팝오버 (항목 5)

`InfoPopover`를 `createPortal`로 body에, 앵커 `getBoundingClientRect` 기준 위치, 좌우 플립 + 뷰포트 클램프. 클릭 열기 유지(hover-only 금지). H1 셸 커밋보다 먼저 독립 커밋으로 넣고 셸이 그 컴포넌트를 쓴다.

### 3.4 분기점 검은 판 (스크린샷 2)

가설: levels FAILED라 development mesh가 ACCESS-ONLY(`13 access · 0 drift`)였고, 접근 튜브가 진입점에서 OPEN 끝으로 끝나 내부 셸(뒷면)이 램프 안쪽에서 보인 것(rule 166의 기록된 한계와 같은 현상). §3.1 적용 후 같은 시나리오로 재확인 → 사라지면 종료. 남으면 해당 분기점의 `report.junctions`(opened/removed/clipped)를 캡처해 **typed finding으로 기록하고 PR-2 H2-SH 커밋 전에 처리**(원인이 junction cut 결함이면 거기서, 재질/조명이면 프런트 한 줄). 헤드램프 강도·aperture 림 재질은 프런트 전용으로 보완.

---

## 4. H1 — 가이드형 워크플로 셸

### 4.1 설계 원칙

- **순서가 화면이다.** 어디까지 왔고 다음이 무엇인지 한 곳에서 보이고, 주 버튼은 화면에 하나만 켜진다.
- **컨트롤과 결과를 분리한다.** 좌 = 현재 단계의 파라미터·행동. 우 = 전 단계 상태·핵심 지표·`failureReason`·Details. 하 = 상태줄·작업 진행·4D 컨트롤.
- **3D | 4D | Walk는 워크플로 단계가 아니라 뷰 모드다.** Analysis는 뷰가 아니라 전체창 작업대(PR-2). 지금 상단의 `DESIGN | SYSTEMS | 4D | WALKTHROUGH | ANALYSIS`가 서로 다른 종류를 한 줄에 두고 있는 것이 혼동의 큰 원인.
- rule 191의 원칙(상태·지표·`failureReason` 항상 노출, 단계/규칙 번호 비노출, `StatusBadge`는 백엔드 status의 presentation mapping, 탭 전환은 presentation event)은 승계하고 "좌측 패널 구조" 조항만 새 규칙으로 대체한다.

### 4.2 화면 구조

```text
┌ File ▾ │ 1 Setup · 2 Design · 3 Network · 4 Mining · 5 Systems · 6 Analysis · 7 Export ┐
│ [Scenario ✓][Method ✓][Layout ●][Levels ○][Excavation ○][Shafts –] …                   │ ← 스테퍼: ✓완료 ●다음 ○대기 ✗실패 ↻stale –선택
├──────────────┬──────────────────────────────────┬────────────────────────────────────────┤
│ CONTROLS     │                                  │ STATUS & RESULTS                       │
│ 현재 단계     │   3D / 4D / Walk  (뷰 전환기)     │ 단계별 상태 · 핵심 지표 · failureReason │
│ [주 행동 1개] │                                  │ Details ▸                              │
│ [Reset from  │                                  ├────────────────────────────────────────┤
│  here]       │                                  │ VIEW: layers 트리 · slice · 카메라 프리셋│
├──────────────┴──────────────────────────────────┴────────────────────────────────────────┤
│ 상태줄: World · Ramp · Levels · Network · Timeline 칩 │ 작업 진행률 │ 4D 컨트롤           │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

- **File 메뉴**: New / Open(saved) / Demos(PR-2) / Export(MineExchange·Ventsim·AnyLogic·Unity·Unreal) / Import results. Export는 리본 7단계에도 있다(두 경로, 한 구현).
- **VIEW 패널**(RS3 Visibility 트리): World › Terrain/Orebody/Faults/Slice, Design › Ramp/Access/Levels/Meshes/Shafts, Network, Production, Systems, Results. 순수 프런트, 뷰어 로컬.

### 4.3 단계 시퀀스

| 단계 | 하위 | 주 행동 | 비고 |
|---|---|---|---|
| 1 Setup | Scenario | **Create mine**(생성 + world 생성 한 번에) | Randomize는 보조. Saved/Demo는 File |
| | Method | 채광법 + 파라미터(`sublevelInterval`, 메서드별) 확정 | **World 생성 전에 결정** → 재생성 불필요. 나중에 바꾸면 scenario PUT = 전체 초기화. 확인창 문구: "World는 같은 seed로 재생성되고 Layout 이후가 초기화됩니다"(reset-plan 응답 그대로 나열) |
| 2 Design | Layout | Generate → **Option n** 선택 → Activate | 라벨은 순위순 "Option 1…n", id·패밀리·파라미터는 Details(rule 142 불변) |
| | Levels | Generate | 제외 레벨·unserved 구간 표시(§3.1) |
| | Excavation | Generate | ramp mesh + development mesh |
| | Shafts(선택) | Plan | 편집기는 PR-2 |
| 3 Network | Network, Capability | Generate | |
| 4 Mining | Production, Schedule | Generate | Method는 1단계로 이동 |
| 5 Systems | Communication, Sensors | Generate | |
| 6 Analysis | 전체창 | — | PR-2; PR-1에서는 현 Analysis 패널을 전체창 자리에 임시 배치 |
| 7 Export | 번들/어댑터 | Export | |

### 4.4 Reset — backend 단일 authority

```text
backend artifact registry (invalidated_by)
        ↓
GET  …/design/reset-plan?from=<artifact>      → { from, willDelete: [...] }     (읽기 전용 프로젝션)
        ↓
frontend 확인창: willDelete 나열 (프런트는 표시만)
        ↓
DELETE …/design/{artifact}                    → { deleted: [...] }              (같은 클로저)
        ↓
frontend: 응답 deleted[]로 scene 슬롯 비움 (새 클로저 없음)
```

- 스테이지→artifact 매핑은 백엔드 한 곳(`services/workflow_stages.py` 또는 registry 옆). 프런트는 stage id만 보낸다.
- 삭제는 저장소 락 안에서 해당 파일 + 클로저. STALE/MALFORMED도 삭제 가능(복구 수단). `ramp_source.json`은 루트라 건드리지 않음(rule 162). 없으면 404 `*_NOT_GENERATED`.
- 프런트 `invalidation.ts`에 새 미러 클로저를 **추가하지 않는다.** 기존 `afterLayoutSelect`/`afterRampSourceChange`(rule 169)는 그대로.
- Method 변경은 scenario PUT이므로 reset-plan이 아니라 rule 40 전체 초기화 경로. 확인창만 §4.3 문구.
- 규칙 초안: "초기화는 레지스트리 클로저의 삭제이며, preview와 실행은 같은 함수의 출력이고, 프런트는 의존 그래프를 갖지 않는다."

### 4.5 수락(자동 e2e)

BASELINE 시나리오에서 Setup(Create mine → Method) → Layout(Option 1 Activate) → Levels → Excavation → Network → Mining → Systems → Export(MineExchange 다운로드) 한 흐름이 통과한다. 어느 단계에서든 Reset from here 뒤 그 단계부터 재생성된다. 주 버튼이 동시에 둘 이상 켜지지 않는다(DOM 단언).

---

## 5. PR-2 지시문 헤더

```text
branch: hardening-2-engine-analysis
scope: H2 (Cut & Fill 두 축·패널·sill mat, MineExchange 1.3.1, Shaft mesh + 편집기)
       + H3 (timeseries, 4D loop·그래프, 전체창 Analysis, Planning IRR, 민감도, 공정 what-if)
       + H4 (데모 3개, Demos 메뉴, 데모 모드)
커밋 순서: 1 C&F 스키마·기하 → 2 C&F 스케줄 → 3 MineExchange 1.3.1 + 어댑터 → 4 Shaft mesh·편집기
          → 5 timeseries + hostRockDensity + 4D loop·그래프(recharts 도입) → 6 Analysis 전체창·IRR·민감도·what-if
          → 7 데모 → 8 규칙·문서
폴백 분할점: 커밋 4 | 5
게이트: 커밋마다 fast, 종료 full, frontend 4종, e2e: BASELINE + CUT_AND_FILL 데모 Setup→Analysis→Export
골든: 롱홀 baseline(phase21bc) byte-identical(BLOCKING), 22케이스·layout-v2 불변; C&F 픽스처는 의도적 재생성 + 비교 문서
규칙: 182·195·196·201 개정, 신규 timeseries/민감도/데모 규칙
```

### 5.1 PR-2 구현 기록 (hardening-2-engine-analysis, base main `1bd68c8`)

| 커밋 | 내용 | 계획 대비 결정 |
|---|---|---|
| C1 `926d07b` | C&F 스키마·기하: 두 축, 패널·블록, rib pillar, cemented sill mat, `sequencing`/`blocks`/`panels` payload, integrity | §6.3 그대로. UNDERHAND는 생성·스케줄 모두 typed 거부 |
| C2 `98496cf` | 패널 선행관계 스케줄, `maxConcurrentPanels` 상한, sill-mat 양생 게이트 | 특성화 기록 `docs/findings/h2cf-cut-fill-characterization.md`(첫 STOPING 404.45→298.18 d, 램프 완료 371.46 d) |
| C3 `8165a86` | MineExchange 1.3.1 additive, AnyLogic `cemented` 열 | 어댑터 버전 불변(1.3.x 수용) |
| C4 `9ea688d` | `shaft_mesh.{json,glb}` leaf artifact, ShaftSpecEditor, `suggest-collar`, H0 §3.4 seam 수정 | 상수 프레임(right +X, up +Y, forward −Z); inclined·parallel-transport 유보 유지 |
| C5 `2a10c27` | timeseries 프로젝션, `hostRockDensity` optional·무기본값, 4D Restart·Loop·속도, 우측 4D results, recharts 도입 | 검증 픽스처 재생성(upstreamFingerprint 불변) |
| C6 `9f7dbaa` | 전체창 Analysis(캔버스 언마운트 + Show 3D context), KPI 타일, Planning IRR(typed), 민감도 그리드·토네이도, 공정 what-if, Schedule 탭 | IRR은 부호 변화 1회 **그리고** 괄호 안 근 존재일 때만 DEFINED; KPI 타일은 모든 탭 상단 |
| C7 `79ad128` | 데모 3개 레시피 + `scripts/bake_demos.py`, `GET /demos`, 데모 root 읽기 전용 해석 + `DEMO_READ_ONLY` 가드, File › Demos, 데모 모드(DemoPanel·Auto tour·4D loop·Clone to edit) | D1(TABULAR Longhole)에 production shaft 1개 포함; 데모는 git-ignored `data/demos/`에 배포 시 bake |
| C8 `516eeea` | 규칙 182·195·196·201 개정 + 221·222 신설, 문서, e2e(BASELINE + C&F 데모 Setup→Analysis→Export), 브라우저 수락, 최종 FULL | e2e는 C&F 데모를 임시 데이터 디렉터리에 in-process bake 후 File › Demos로 연다 |
| C9 `d35357b` | FULL 종료 수정: 레지스트리 e2e에 shaft mesh, 복사된 데모의 stat 불일치 탐지(`WORLD_PUBLICATION_STALE` 카탈로그 보고), Prettier | PR #54 첫 HEAD |

측정(이 컨테이너): bake D1 114 s · D2 85 s · D3 152 s(합 107 MB).

### 5.2 PR #54 리뷰 라운드 1 — BLOCKER B1·B2·B3 (HEAD `d35357b` 기준 리뷰)

| 커밋 | 리뷰 항목 | 내용 | 계획 대비 결정 |
|---|---|---|---|
| C10 `c84edc8` | B2 레거시 C&F 마이그레이션 | 규칙 223: `CUT_FILL_MODEL_VERSION = 2`(`stopes.json` `cutFillModelVersion` 필수, `levels.json` `productionDevelopment.modelVersion`은 C&F만 직렬화), 리더의 다섯째 read state `LEGACY`(`pre_checks`, 파생 아티팩트는 같은 스냅샷에서 "LEGACY by derivation"), typed `CUT_FILL_LEGACY_ARTIFACT`(409), `GET …/scene`이 LEVELS closure를 `reset_plan`으로 폐기 후 `migrations[]` 보고(실행 중 job → `RESET_JOB_RUNNING`, 데모는 기록 없이 typed 거부), 프런트 `SceneMigrationNotice` | 파서는 완화하지 않음. 픽스처는 `1bd68c8` worktree에서 그 코드의 라우트로 캡처한 실제 PR #53 디렉터리(`tests/fixtures/h2cf/legacy_pr53_cut_fill/`, `stat.json`으로 rule-60 stat identity 복원, 2.9 MB) |
| C11 `482d685` | B3 샤프트 선언 위치 | Setup › Access 스테이지 신설(○ Ramp only / ● Ramp + Shaft, 명시적 `scenario.shafts` 편집기, 동일 reset-plan 확인 뒤 PUT + 월드 재생성, 레이아웃 전에 결정), `ShaftSpecEditor`를 카드가 제어, Design › Shafts는 계획 + 메시만, 스테퍼 SHAFTS DONE = 계획 **그리고** 메시, `specs=[]`는 OPTIONAL 유지; e2e BASELINE 흐름에 Access 선언·Shafts 계획+메시·리셋 후 재계획 추가 | 문서(규칙 182·191, architecture, README)는 같은 파일을 공유하는 B1 문서와 함께 C12에 수록 |
| C12 `c9a5815` | B1 데모 자동 구체화 | `services/demo_materializer.py`(카탈로그가 available로 보고하지 않는 레시피만 bake, 레시피마다 index 발행, 실패 격리, 프로세스당 1회), `create_app` lifespan + `MINEGEN_DEMOS_AUTOBAKE`(기본 on; 테스트 suite·e2e·baker 앱은 off), `bake_demos.py --if-missing` + `scripts/bin/dev-setup`, `GET /demos`의 `materialization`, File › Demos "Baking…" 폴링 | 파일 배포 대신 서빙 호스트에서 in-place bake(rule 60 stat binding 불변). Docker/plain uvicorn은 startup bake에 의존 |
| C13 `47ce20f` | §5.2 기록, README 수락 항목 7–9 | 첫 FINAL FULL(6996 s): backend 1975 passed / 1 failed — `test_mx7_payload_method_authority_guard`(Longhole 형태의 문서가 CUT_AND_FILL을 주장하면 MALFORMED여야 하는데 C10 pre-check가 LEGACY로 분류), frontend 5종·e2e 2 passed |
| C14 `afd370f` | B2 후속: 레거시 판정은 PR #53 SHAPE(`PR53_CUT_FILL_KEYS` + 버전 없음)에만, 메서드 이름만으로는 절대 아님(다른 문서는 파서로 떨어져 MALFORMED 유지, 아무것도 삭제하지 않음); 회귀 테스트 추가; 규칙 223·api.md 문구 | 두 번째 FINAL FULL(7097.9 s): backend 1975 passed / 0 failed, fe 5종·e2e 2 passed, releaseAuthority=True. 리뷰 라운드 2에서 key 존재만으로는 부족하다고 지적(C15) |
| C15 | B2 라운드 2: FROZEN PR #53 모델(`minegen/legacy/pr53_cut_fill.py`·`pr53_levels.py`, `1bd68c8`에서 verbatim 복사, 테스트가 content hash 고정)에 대해 VALIDATE되는 문서만 LEGACY; PR #53 key 위에 깨진 값·Longhole 형태·이 코드가 쓴 적 없는 버전은 MALFORMED; 스냅샷에 STALE/MALFORMED가 하나라도 있으면 씬 전체 거부 + 아무것도 삭제하지 않음; 회귀 3건(실제 픽스처 → LEGACY/마이그레이션, key만 맞고 cuts/lifts 깨짐 → MALFORMED/삭제 없음, 깨진 legacy-looking levels.json → MALFORMED/삭제 없음) + 알 수 없는 명시 버전 케이스 + 모델 해시 pin | 세 번째 FINAL FULL은 이 HEAD에서 |

브라우저 수락(이 컨테이너, Playwright Chromium, 기본 설정의 라이브 uvicorn + Vite, 빈 데이터 디렉터리에 PR #53 레거시 C&F 픽스처만 복원; 스크립트 `accept_r1.py`, 페이지 오류 0):

| 케이스 | 관찰 |
|---|---|
| B1 데모 구체화 | 서버 기동 2.1 s 시점 `GET /demos` = NOT_BAKED + materialization BAKING(`demo-tabular-longhole` · WORLD, pending 2); File › Demos 메뉴에 "Baking demos… demo-tabular-longhole · LAYOUT · 2 more"; 610 s(다른 흐름과 CPU 공유) 뒤 AVAILABLE, 3개 모두 available, `index.json` bakedFromCommit `c9a5815`; Longhole 데모 열기 → SHAFTS 포함 SCHEDULE까지 DONE, 1 primary |
| B2 레거시 C&F | File › Open › `legacy-pr53-cut-fill` → 우측 열에 Migration 공지(discarded: levels.json, stopes.json, timeline.json, network.json), 스테퍼 SCENARIO·METHOD·ACCESS·LAYOUT DONE / LEVELS NEXT; 두 번째 `GET /scene` migrations=[], layoutV2·selection 유지; Levels → Generate Cut & Fill → Build network → Schedule development 모두 DONE, production SUCCESS `cutFillModelVersion` 2, 12 panels · 336 cuts |
| B3 Access 스테이지 | 새 광산 생성 후 ACCESS DONE(Ramp only)·SHAFTS OPTIONAL, primary 0; Ramp + Shaft 선택 → 편집기(Suggest collar 없음, 레벨 전) + primary 1; Apply → 확인 대화상자(월드만 있어 지울 것 없음) → 월드 재생성 → ACCESS DONE·SHAFTS WAITING; Layout → Levels → Shafts: 편집기 없음, Plan shafts 뒤에도 DONE 아님(계획만), Generate shaft mesh 뒤 DONE(1 shaft · 13 stations · 470 m, 1 barrel · 13 drives · 51 406 m³); Access 재방문 시 Suggest collar 1개, Ramp only로 바꾸면 확인 목록에 layout_v2.json … shaft_mesh.glb 8개 |

---

## 6. H2-CF — Cut & Fill 정상화

### 6.1 현 구현의 문제

1. 첫 PREP ← 최심부 레벨 중앙 크로스컷 ← 그 레벨 접근 ← 램프 전체. 램프가 바닥에 닿기 전엔 아무것도 캐지 않는다.
2. `prep_deps = {access_task} ∪ {previous_cure}`, `lift_index` 전역 → 광산 전체 단일 직렬 체인.
3. 컷이 스트라이크 전체에 걸치고 블록·패널·필러·sill 개념이 없다.
4. 블록 순서 옵션 없음.

### 6.2 교재 근거

- HRMH §3 Cut and Fill: 오버핸드 = 아래에서 위로 슬라이스, 적출 후 충전; 언더핸드 = 시멘트 충전/콘크리트 매트 아래에서 위→아래.
- HRMH, Derrick May: "backfill 광산은 이론 필요량보다 **35 % 더 많은 stoping units**" → 동시 가동 스톱 복수의 근거이지 "항상 2 패널"의 근거는 아님 → `maxConcurrentPanels`는 planning assumption.
- HRMH, Fred Nabb: 벽암이 광석보다 훨씬 견고하면 top-down, 반대면 bottom-up → 블록 순서는 옵션.
- HRMH, Thibodeau(1999): 임시 sill pillar, center-out, 패널 스트라이크 길이 상한.
- SME Fig. 10.16 오버핸드 C&F: 비시멘트 암석 충전이 기본, **시멘트 충전이 스톱 바닥(sill mat)**; Fig. 10.17 언더핸드: 시멘트 충전 아래 "Level in Production"; Table 10.3.

### 6.3 모델 — 두 축, 유효 조합만

```text
stopingDirection : OVERHAND | UNDERHAND                (스톱 블록 안의 슬라이스 방향)
blockOrder       : SHALLOW_TO_DEEP | DEEP_TO_SHALLOW   (블록 착수 순서)
```

| 조합 | 처리 | 이유 |
|---|---|---|
| OVERHAND + DEEP_TO_SHALLOW | 구현. 현행 의미 + 패널 동시성 | 하부 블록이 먼저 충전되므로 sill mat 불필요 |
| OVERHAND + SHALLOW_TO_DEEP | **구현, 기본값.** 최심부가 아닌 각 블록의 최하단 리프트 충전 = `cemented = true`, `sillMatCureDays` 적용 | 하부 블록의 마지막 리프트가 상부 블록 충전재를 천반으로 두고 채굴되므로 **cemented sill mat 없이는 성립하지 않는다** |
| UNDERHAND + SHALLOW_TO_DEEP | typed `UNSUPPORTED_STOPING_DIRECTION` | 매 컷 cemented fill + 양생 선행 + footwall attack ramp — 별도 phase |
| UNDERHAND + DEEP_TO_SHALLOW | typed `UNSUPPORTED_STOPING_DIRECTION` | 실무 관행으로 열거하지 않음 |

rule 78/192 방식: 스키마는 두 축으로 열어 두고, 구현은 OVERHAND만, 나머지는 silent fallback 없이 typed 거부. "top-down/bottom-up" 어휘는 코드·UI에서 쓰지 않는다(언더핸드와 혼동).

**구조**: 레벨 구간 × 스트라이크 패널 = 스톱 블록. 블록 안은 리프트 × 컷.

- `panelLengthM`(기본 60): 구간 스트라이크를 등분(`n = ceil(span/target)`, rule 194). 컷은 패널 안에서 `cutLengthM` 등분.
- `ribPillarWidthM`(기본 0): 패널 사이 rib pillar. > 0이면 R&P PILLAR와 같은 retained-material 엔티티(기하 + `tonnesEquivalent`, 스케줄 없음). 0이면 패널은 스케줄 단위.
- `maxConcurrentPanels`(기본 2): 동시 생산 패널 상한. **자원 솔버가 아니라 명시적 선행관계** — 패널 k+N의 첫 PREP ← 패널 k의 마지막 CURE. 착수 순서 결정론적: 블록 가용 순 → 패널 center-out. rule 82 유지.
- `sillMatCureDays`(기본 28): cemented 충전의 양생. 비시멘트 충전의 CURE는 기존 값.
- 전부 `CutFillParameters`의 registry canonical default(rule 194), UI 카드에 노출. "planning default, never engineering truth" 표기.

**블록 가용 조건**: 하부 레벨 LEVEL_ACCESS + 드리프트 + 해당 패널의 중앙 크로스컷 완료. 리프트별 접근 기하(attack ramp)는 비범위.

**컷 체인**: PREP → STOPING → MUCKING → BACKFILL → CURE. 패널 안에서 직전 컷 CURE 뒤 다음 컷, 리프트 안 스네이크 유지. SHALLOW_TO_DEEP에서 하부 블록의 최상단 리프트 PREP ← 바로 위 블록 sill mat CURE (명시적 의존, 보통 이미 만족).

### 6.4 산출 변경

`CutFillPayload`: `blockId`, `panelId`, `cemented` 플래그(backfill), `pillars[]`(선택), `sequencing {stopingDirection, blockOrder, maxConcurrentPanels, panelLengthM, ribPillarWidthM, sillMatCureDays}`. `timeline.json`은 `targetKind = CUT` 그대로, 의존 구조만 변경. `integrity.py` 확장(패널별 체인, cemented ↔ 블록 최하단 리프트 일치).

### 6.5 테스트·픽스처

- 임의 day에 ACTIVE 패널 수 ≤ `maxConcurrentPanels`; SHALLOW_TO_DEEP에서 첫 생산일 < 램프 완료일; 최심부 제외 모든 블록 첫 컷 `cemented = true`; DEEP_TO_SHALLOW + `maxConcurrentPanels = 1` + `panelLengthM ≥ span`이 기존 C&F 픽스처의 의존 구조를 재현.
- C&F 픽스처는 **의도적으로** 재생성하고 비교 문서를 남긴다. 롱홀 baseline byte-identical(BLOCKING).

### 6.6 MineExchange 1.3.1 (additive patch)

- 1.4(패널/필러 엔티티)는 유예. 단 1.3 exporter가 `methodParameters`의 새 필드를 **조용히 빠뜨리는 상태는 금지** → `semantics/mining_method.json`의 C&F 파라미터 DTO만 additive 확장, `production/cut_fill.json`에 `blockId/panelId/cemented` 추가. 번들 버전 `1.3.1`. Longhole·R&P 번들 byte-identical(기존 게이트).
- AnyLogic `production_units.csv`: rib pillar는 PILLAR 행(`retained`) 재사용, backfill 행에 `cemented` 컬럼 추가.

---

## 7. H2-SH — Shaft

### 7.1 Shaft mesh (렌더 전용)

- 새 artifact `derived/shaft_mesh.{json,glb}`, registry에서 `shafts.json` 하류(fingerprint = scenario + shafts). shafts 재생성 → shaft_mesh 삭제; shaft_mesh 재생성은 아무것도 지우지 않음. **development_mesh에 넣지 않는다**(넣으면 shaft 재생성이 levels 사이클을 건드림).
- 축: 원형 단면(spec `diameter`)을 수직선 따라 sweep. 수직축은 프레임이 상수(고정 수평 basis `right = +X, forward = +Y`) — rule 26의 parallel-transport 유보는 **경사 샤프트**에만 남긴다(rule 182 문구 개정: "vertical-only mesh 구현, inclined 유보").
- station access: `shafts.json`이 선언한 직선 드라이브를 기존 gravity-aligned sweep(`build_ring_chain/…`, rule 166 머시너리)으로. 단면은 shafts.json 선언값(없으면 현재 drive 생성 시 쓰는 프로필 — 구현 때 확인하고 선언 필드로 올린다).
- QA: 축은 CAP–CAP 닫힌 솔리드(collar 캡·sump 캡), station access는 OPEN(축 쪽)–OPEN(레벨 노드 쪽) manifold-with-boundary(rule 166 분리 QA 그대로). 부울·교차 CSG 없음.
- 4D reveal: 같은 ring-interval 메타데이터 발행, 매핑은 `geometryRef` 소유 artifact(shafts.json) → piece id `SHAFT:<shaftId>:<segment>` / `SHAFT_STATION_ACCESS:<shaftId>:<levelId>`; 매핑 실패는 중심선 렌더 유지(rule 173 fail-closed).
- 프런트 `ShaftLayer`: mesh가 있으면 mesh, 없으면 현 `<line>`. Walkthrough 비포함(rule 187 composition 불변).

### 7.2 Shaft UX

- Shafts 단계 편집기: role, diameter, collarStandoff, maximumStationAccessLength, capabilities, (선택) collar 좌표. "Suggest collar"는 planner의 기본 규칙(rule 182) 재사용 — 프런트는 기하를 만들지 않는다.
- station별 typed 실패와 한계값 표시(`ShaftFailureCode`, `shafts/planner.py:698-756`).
- 기본값(200 m 등)은 바꾸지 않는다. 저장 시나리오 + 골든으로 실패 센서스를 **기록만** 하고(`python -m minegen.regression shaft-census`), 조정은 수락 후.
- `specs=[]` 기본은 유지(샤프트는 명시적 선택).

---

## 8. H3 — 4D·Analysis

### 8.1 timeseries 프로젝션 (백엔드)

`GET …/analysis/timeseries?bucketDays=` — rule 197 방식(바운드 스냅샷, 저장 없음, READ_SNAPSHOT_CHANGED). 버킷별 + cumulative 컬럼:

- 개발 연장(m, edge type별), 개발 굴착 체적(m³) — 톤은 `scenario.geology.hostRockDensity`(optional, **기본값 없음**, rule 37)가 있을 때만; 없으면 `developmentTonnes = null` + `NOT_CONFIGURED`.
- 생산 톤(t), 뒤채움(m³, cemented 분리), retained pillar는 별도.
- economics 설정 시 cost/revenue/net/cumulative(rule 202 버킷 그대로).
- 어휘: "excavated development rock", waste/reserve 금지(rule 198).

### 8.2 4D 뷰

- `timelineStore`에 `loop`; `[◀][▶][↻] 1× 5× 20× ☑ LOOP`.
- 우측 RESULTS 패널: Current day · Development/Production/Backfill 상태 · 누적 곡선(Development excavation, Production tonnes, Cost, Revenue, Net, Cumulative). 데이터는 전부 백엔드 버킷, 프런트는 누적합도 하지 않는다.
- 차트 라이브러리 **`recharts` 도입**(rule 15: 처음 쓰는 커밋에서 사유 — 차트 10종 이상, 손 SVG 유지비).

### 8.3 Analysis 전체창

- ANALYSIS 모드에서 `MineCanvas` 언마운트(`App.tsx:32` 조건부), "Show 3D context"로 split view.
- 레이아웃: KPI 타일(NPV · IRR · Mine life · First production) → 탭(Overview · Economics · Sensitivity · Schedule · Rules · Layouts · Simulation Results) → 큰 차트 2개 → 표. 어휘는 rule 198–201(면책문 유지).
- **Planning IRR**: 버킷 순현금흐름, rule 202의 mid-bucket 할인과 같은 시점 규약, 이분법. 순현금흐름 부호 변화가 정확히 1회(음→양)일 때만 정의; 아니면 `irr = null, irrStatus = NOT_DEFINED, reason = NO_SIGN_CHANGE | MULTIPLE_SIGN_CHANGES`(rule 34: NaN 금지). rule 201 "No IRR" 문구 개정.
- **민감도(토네이도)**: 입력 = gross revenue/t, development cost, mining cost, processing cost, backfill cost, initial capital, discount rate(경제 — cashflow만 재실행), development rate, mining rate(공정 — `MineTimelineBuilder` 메모리 재실행). ±10/20/30 %. 출력 = Planning NPV, Planning IRR, mine duration, first production day. 저장 없음, 결과에 "what-if override, not the scenario value" 명시. 이름은 정확히 **Gross revenue per mined tonne**; 금속가격·품위·회수율 모델은 비범위(rule 199 불변).
- Layout 비교는 "Option n" 라벨(PR-1)과 rule 204–206 그대로.

---

## 9. H4 — 데모

- 사전 생성 시나리오 3개: TABULAR Longhole, TABULAR Cut & Fill(새 시퀀스), WARPED_VEIN(world + layout-v2 + levels). `scripts/bake_demos.py`가 `data/demos/<id>/`에 끝까지 생성(경제 가정 포함, DEMO/SYNTHETIC 표기). `GET /demos`는 `data/demos/index.json`을 읽는다.
- File › Demos: **Open demo** = 데모 시나리오를 읽기 전용으로 연다(derived 복사 없음 — artifact 바인딩을 건드리지 않기 위해). "Clone to edit"는 scenario 문서를 새 id로 PUT(world는 같은 seed로 재생성, rule 119).
- 데모 모드: 생성 버튼 숨김(viewer-only), **Auto tour**(카메라 프리셋 순환), **4D loop** 켬.
- HF Space(D0: 단일 오리진 Dockerfile, 생성 API 차단 빌드)는 최종 수락 뒤 별도.

---

## 10. 확정한 기본값·결정 (수락 후 바꿀 수 있음)

| # | 항목 | 결정 |
|---|---|---|
| 1 | C&F `stopingDirection` / `blockOrder` 기본 | OVERHAND / SHALLOW_TO_DEEP (+ cemented sill mat) |
| 2 | `maxConcurrentPanels` / `panelLengthM` / `sillMatCureDays` / `ribPillarWidthM` | 2 / 60 / 28 / 0 |
| 3 | 금속가격 수익 모델 | 넣지 않음. 민감도는 gross revenue/t까지 |
| 4 | 차트 라이브러리 | `recharts` |
| 5 | `hostRockDensity` | `scenario.geology.hostRockDensity` optional, 기본값 없음 |
| 6 | 데모 | 3개(§9) |
| 7 | UI 언어 | ~~영문 유지~~ → PR-3 라운드 4(§14.6)에서 뒤집음: 한국어 기본, 영어 전환 |
| 8 | MineExchange | 1.3.1 additive; 1.4는 수락 후 |
| 9 | Shaft 기본값 조정 | 센서스 기록만, 조정은 수락 후 |
| 10 | `topMarginReference` 옵션 | 수락 후 별도 |
| 11 | Walkthrough branch teleport / 데모 배포(D0) | 수락 후 |

---

## 11. 최종 수동 수락 체크리스트 (두 PR 머지 후 한 번)

| # | 지적 | 확인 방법 |
|---|---|---|
| 1 | UI 이해 | 힌트 없이 Setup→Export 한 번에. 주 버튼 항상 하나 |
| 2 | 초기화 | Levels에서 Reset from here → 확인창에 Network·Production·Timeline… 나열 → 재생성 |
| 3 | Scenario→World 순서 | Create mine 한 번으로 world까지 |
| 4 | Export 위치 | File 메뉴 + 7단계 |
| 5 | ⓘ | 좌측 어느 카드에서도 전부 보임 |
| 6 | 데모 | File › Demos › Open → auto tour + 4D loop |
| 7 | 좌 컨트롤/우 진행 | 우측 STATUS & RESULTS에 상태·지표·실패 사유 |
| 8 | TABULAR Level Dev | seed 42 → SUCCESS, "L01 excluded, min topMiningMargin 11.87 m" 표시 |
| 9 | 4D 반복 | LOOP 체크 |
| 10 | View 패널 | 우하단 Visibility 트리 |
| 11 | Go To | levels 실패 시나리오에서도 Portal + turnout 목록·이동, 분기점 가시 |
| 12 | 4D 그래프 | 우측 누적 곡선 + day 커서 |
| 13 | Analysis 전체창 | 캔버스 사라지고 큰 차트 |
| 14 | Option n | Layout 단계·Layouts 탭 |
| 15 | 민감도·IRR·기간 | Sensitivity 탭 토네이도, KPI IRR(미정의면 사유) |
| 16 | Method 위치 | Setup 2번째, 나중 변경 시 확인창 |
| 17 | Shaft | 편집기에서 spec 추가 → Plan → 3D mesh(축·station·access) |
| 18 | C&F 시퀀스 | C&F 데모 4D: 상부 블록부터, 패널 2개 동시 ACTIVE, 첫 컷 cemented, 첫 생산 < 램프 완료 |

---

## 12. 규칙 개정 목록

| 규칙 | PR | 변경 |
|---|---|---|
| 141 | 1 | 서비스 가능 = 단면 존재 ∧ footwall 접촉 존재; `excludedLevels/unservedIntervals` 보고 |
| 191 | 1 | 좌측 패널 구조 조항 → 신규 셸 규칙(리본·스테퍼·3분할·뷰 모드 분리)으로 대체, 원칙 승계 |
| 신규 | 1 | Reset = 레지스트리 클로저 삭제, preview/실행 동일 함수, 프런트 의존 그래프 없음 |
| 신규 | 1 | Walkthrough Go To authority = `RAMP_JUNCTION.chainage`, network 부재 시 폴백 순서 |
| 182 | 2 | 수직 shaft mesh 구현(상수 프레임), inclined·parallel-transport 유보 유지, `shaft_mesh` artifact 라이프사이클 |
| 195 | 2 | 패널·rib pillar·cemented sill mat 기하 |
| 196 | 2 | 두 축, 유효 조합 표, 패널 체인 + 동시성 선행관계, UNDERHAND typed 거부 |
| 201 | 2 | Planning IRR(typed 비존재)·민감도·공정 what-if 허용, 금속가격 모델 여전히 없음 |
| 신규 | 2 | timeseries 프로젝션(rule 197 계열), `hostRockDensity` optional·무기본값 |
| 신규 | 2 | 데모 = 읽기 전용 baked 시나리오, 생성 API 비노출 |
| 191 | 3 | 리본·스테퍼 행 → 리본 탭 + 도구 밴드 + 플로우 독(규칙 224)으로 대체, 나머지 불변 조건 승계 |
| 신규 224 | 3 | 워크스페이스 리본(탭 → 그룹 도구 밴드, View 탭), 퀵 액세스 "Reset from <stage>"·"Reset mine"(from=WORLD 플랜 → 월드 재생성), 플로우 독(스테이지 노드 그래프, 클릭 = 스테이지 이동) |

---

## 13. Claude Code 지시문 (복사용)

### PR-1

```text
docs/hardening-plan.md를 읽어라. §2 헤더대로 브랜치 hardening-1-shell을 main에서 만들고
§3(H0)과 §4(H1)를 §2의 커밋 순서대로 구현하라. 커밋마다 scripts/verify.py fast,
PR 종료 전 full + frontend 4종 + §4.5 e2e. 골든·parity 불변 조건은 §2 그대로.
규칙 개정은 §12의 PR-1 행만. 끝나면 rule 126 보고 형식으로 push 승인을 요청하라.
```

### PR-2 (PR-1 머지 후)

```text
docs/hardening-plan.md를 읽어라. §5 헤더대로 브랜치 hardening-2-engine-analysis를 main에서 만들고
§6(H2-CF), §7(H2-SH), §8(H3), §9(H4)를 §5의 커밋 순서대로 구현하라. 기본값은 §10을 그대로 쓴다.
롱홀 baseline은 BLOCKING, C&F 픽스처는 의도적 재생성 + 비교 문서. §5의 폴백 분할점은
full 종료가 막힐 때만 쓴다. 규칙 개정은 §12의 PR-2 행만. 끝나면 rule 126 보고 형식으로 push 승인을 요청하라.
```

---

## 14. PR-3 — 워크스페이스 UI (리본 · 초기화 · 플로우 독)

Park 요청(PR #54 머지 뒤, 2026-10-16): "상단 탭을 누르면 다양한 기능이 나오도록(MS·CAD처럼),
언제든 돌아갈 수 있는 초기화 버튼, 광산 개발 단계를 노드 아래에 표기해 언제든 되돌아가
재설계·변경". 브랜치 `hardening-3-workspace-ui`(머지된 main 기준), 프런트엔드 전용, 새 의존성 없음.

### 14.1 결정과 가정

| 요청 | 구현 | 가정(Park가 바꿀 수 있음) |
|---|---|---|
| 탭 → 기능 리본 | 상단 바의 리본 탭(1 Setup … 7 Export + **View**)과 그 아래 ONE 도구 밴드. 스텝 탭의 밴드 = 그 스텝의 스테이지 도구(글리프 배지, 클릭 = 이동) + 명령(Setup: New mine·Open…·Demos / Analysis: 워크스페이스 탭·3D context / Export: Import results…). View 탭 = 3D·4D·Walk(준비 게이트 동일)·카메라 프리셋·Controls/Results/Flow 토글, 스테이지 불변 | 스테이지의 ONE primary 액션은 Controls 열에 남는다(리본은 `data-variant` 없음 — e2e의 단일 primary 불변 조건 유지). PR-1 스테퍼 행은 퇴역(밴드 + 플로우 독이 글리프를 보임) |
| 초기화 버튼 | 밴드 우측 퀵 액세스(모든 탭 동일): **Reset from \<stage\>**(규칙 219, 현재 스테이지의 백엔드 플랜) · **Reset mine**(from=WORLD 플랜을 열 때마다 읽어 verbatim 나열 → 확인 시 `POST …/world/generate`: 같은 시드 같은 월드, 파생물 전부 삭제, 시나리오 문서 불변 → Layout 스테이지로 이동). 두 확인은 `ResetDialogs` 하나가 서비스 | 새 백엔드 라우트 없음, 프런트 의존 그래프 없음. "초기화" = 생성된 월드로 되돌림(Setup 결정은 유지). 데모에서는 퀵 액세스 없음(뷰어 전용), 잡 실행 중 비활성 |
| 개발 단계 노드 그래프 | 뷰포트 아래 **플로우 독**: 15 스테이지 = 노드(글리프 + 백엔드 지표 한 줄), 간선 = 규칙 191 선행관계(NEXT 판정에 이미 쓰는 체인), 열 = Scenario로부터 최장 경로, 행 = 선행 행 → 스테이지 순(결정적, 데이터로 테스트). 노드 클릭 = 그 스테이지로 이동(Controls에서 재생성 / Reset from here) | 레이아웃은 9열 × 최대 4행(≈ 1,318 × 190 px, 가로 스크롤), View › Flow로 숨김/표시, Walk에서는 숨김. 지표는 scene manifest의 이름·개수 echo뿐(클라이언트 계산 없음) |

### 14.2 파일

- 신규: `frontend/src/components/layout/ribbonModel.ts`(+ `.test.ts`), `Ribbon.tsx`(+ `.test.tsx`),
  `flowGraph.ts`(+ `.test.ts`), `FlowDock.tsx`(+ `.test.tsx`), `ResetDialogs.tsx`,
  `shellStore.requests.test.ts`, `stores/viewerStore.ribbon.test.ts`, `components/ui/icons.tsx`(인라인 SVG).
- 변경: `App.tsx`(밴드·독·다이얼로그 호스트), `TopBar.tsx`(리본 탭, File 메뉴 섹션 요청),
  `LeftPanel.tsx`/`RightPanel.tsx`(`visible` — display-only), `ResetFromHere.tsx`(요청만),
  `shellStore.ts`(resetDialog·fileMenuRequest), `viewerStore.ts`(ribbonTab·flowDock·panes),
  `workflow.ts`(`PREREQUISITE` export), `workflowPreservation.test.ts`; 삭제: `StepperBar.tsx`.
- e2e `backend/tests/test_shell_e2e.py`: 스테이지 계약 셀렉터 `[data-testid="stepper"]` →
  `[data-testid="flow-graph"]`(8곳), 리본 탭·View 탭·플로우 독 노드 클릭·**Reset mine**
  (플랜 나열 → 월드 재생성 → LAYOUT NEXT, `derived/` 비움, `arrays.npz` 유지) 추가; 데모 = 퀵 액세스 없음.
- 규칙: 191 수정(스테퍼 행 퇴역), 224 신규. `docs/architecture.md` 셸 절 갱신.
- 발견(e2e가 잡음): 첫 구현의 "Reset from <stage>" 대화상자는 mount effect에서 `useMutation`으로 플랜을
  읽었는데, Vite dev의 React StrictMode 이중 마운트에서 MutationObserver가 mutation에서 분리되어
  `isPending`이 영원히 true(목록은 그려지지만 확인 버튼이 "Reading plan…"에 고정). 두 대화상자 모두
  열람 nonce를 키로 하는 `useQuery`(staleTime 0 · gcTime 0 · retry false)로 읽도록 고쳐 e2e가 통과.

### 14.3 수락

frontend 5종(typecheck · lint · prettier · vitest · build), FAST, FINAL FULL(e2e 포함), 브라우저 수락
스크린샷(리본 탭별 밴드, Reset mine 대화상자, 플로우 독) — 결과는 PR 본문에 기록.

### 14.4 라운드 2 — 가독성 (Park 스크린샷 리뷰)

요청: "Design layout이나 assessment… 글씨가 주저리주저리 많고 정보가 너무 많다. 옵션 글씨를 키우고,
누르거나 호버링하면 추가 정보가 뜨도록."

| 대상 | 전 | 후 |
|---|---|---|
| 레이아웃 옵션 행 | 11px 모노 두 줄(Option n · family · ★ · (active) · 점수 / 13/13 accessible · ramp · access · D·G·M) | 13px 제목 + family 칩 + ★ + active/selected 칩 + 점수(13px) / 요약 한 줄(levels · ramp · access). D·G·M, 기하 진단(grade · R · hairpins), 접근(total · worst · g), clearance, 실패 이유는 **호버 패널**(`HoverDetail`) 또는 **클릭 시 행 아래 펼침**(`option-detail`) |
| "Current design" | `Layout v2 · SPIRAL-n1-CW-e+0-g0.120 (active)` + `PARAMETRIC_V2 · 14 segments · layout_v2_selected.json` | `Option 1 · SPIRAL (active)`; 기술 줄은 Search details ▸ "Active ramp" 행으로 이동 |
| 설계 평가 행 | 11px 모노, 제목 + 권위 배지 줄 + 수치 줄(2줄) | 12px 한 줄(마크 · 제목 · 수치 · 배지). 백엔드 summary, 긴 권위 라벨, source artifact · field, evidence는 호버 패널 또는 클릭 펼침(`check-detail`) |
| 대안 표 | 10px | 11px |

원칙: 새로 계산한 값 없음(`candidateSummary.ts`는 카탈로그 필드의 포맷만, 데이터 테스트), 후보 id는 여전히
Search details에만(규칙 191), 호버 패널은 ⓘ와 같은 `placePopover` 배치·포인터 이벤트 없음·컨트롤 없음, 클릭으로도
같은 내용이 열리므로 "hover-only" 아님. 테스트 계약(aria-label·data-* 속성·readout 문자열)은 유지, 바뀐 두 줄은
표현 변경(천 단위 구분 `3,825 m`, 현재 설계 라벨)으로 명시 갱신.

### 14.5 라운드 3 — View 레이어 · 비교표 · 년(일) · 시각 다듬기 (Park 스크린샷 리뷰 2)

요청: "VIEW 탭을 눌러도 지형 같은 걸 끄고 켤 수 있는 게 아니라 오른쪽 패널 일부만 나온다", "Analysis의 Layout
비교표가 너무 이질적", "mine duration은 년 단위로, 괄호에 일", "조금 더 고급져 보이게".

| 대상 | 전 | 후 |
|---|---|---|
| View 탭 밴드 | 3D·4D·Walk / 카메라 / 패널 토글만 | **Layers** 그룹 추가(`VIEW_LAYER_TOOLS`, 데이터로 테스트): Terrain · Orebody · Faults · Slice · Ramp(터널 메시 + 유효 중심선) · Levels(개발 메시 + 접근 · 드리프트 · 크로스컷 중심선) · Shafts · Network · Production · Systems. 도구 하나 = Visibility 트리의 레이어 한 묶음, 모든 멤버가 보일 때 pressed, 클릭 시 멤버 전부 set. 같은 `viewerStore.visibleLayers`, 같은 `setLayerVisible` — 규칙 187 워크스루 권위 집합은 그대로 우회(Walk에서는 비활성) |
| Visibility 트리 | "Network graph" 행이 `networkGraph`(장면이 읽지 않음)를 토글해 네트워크를 끌 수 없었고, `ramp`·`backfill` 행은 아무것도 토글하지 않음 | 행 = 장면이 `visible.has(id)`로 읽는 레이어만(`layerGroups.ts`, `LayerPanel.test.ts`가 `MineScene.tsx`를 스캔). Network 행은 `network`, 죽은 두 행 삭제 |
| Analysis › Layouts 비교표 | `table-fixed` + 20/56/56/80/64 px 열에 두 줄 숫자 셀이 넘쳐 겹침, 라벨은 후보 id 꼬리, 막대 차트는 280 단위 viewBox SVG를 컨테이너 폭으로 늘려 글자가 29 px | Design › Layout 옵션 행 문법으로 재작성: `Option n` · 패밀리 칩 · ★ 1순위 · active/selected 칩 · 서브라인 `engineering rank #n · 비교 연장`, 고정 폭 숫자 열 그리드(`minmax(0,1fr)_7.5rem_7.5rem_9rem_8rem`, `readout`, 넘침 없음), 비교 비용 막대는 행 안에서 최대 비용 대비 비율로 그림(`cost-bar`). 규칙 204–206 불변: 순위 순서, 백엔드 수치 그대로, Δ = 후보 − 1순위, 금지 어휘 없음, 공학 순위와 비교 비용은 별도 readout |
| 광산 수명 | `1,132.9 d` | `duration()` / `durationParts()`(`analysisFormat.ts`): `3.1 yr (1,133 d)`, 365.25 d/yr(규칙 201의 NPV 타이밍과 같은 율리우스년). KPI 타일은 년을 크게, 일을 작게. 적용: KPI Mine life, Overview Baseline duration, Economics Mine duration, Schedule Mine duration, Sensitivity Base/what-if/케이스 표. 마일스톤("day 298", 최초 생산일, 램프 완료)은 `days()` 유지 |
| 시각 다듬기 | 평면 슬레이트, 모노 요약, 굵은 보더 | 토큰(`index.css`): `warn` 색(ResetDialogs의 `text-warn` 버그 수정), `shadow-card`/`shadow-float`/`shadow-glow`, 얇은 스크롤바, 선택색, 버튼 커서; 카드 요약은 sans + tabular-nums(`.figures`), 지표 값만 mono; 카드·타일·노드·팝오버 `rounded-md` + 헤어라인(`border-rock-700/70`); primary 버튼 그라디언트 + glow; 상태 점 glow; 리본 탭/도구·플로우 독 노드 그라디언트와 현재 노드 glow; KPI 타일 디스플레이 서체 24 px(유형화 상태 문자열 `NOT_CONFIGURED`는 13 px) |

수락: `shots_r3.py`(프로덕션 빌드 + `vite preview`, 소스 편집과 독립) 16장, 페이지 오류 0 — View 밴드 도구 21개 중 레이어 10개 pressed 상태 정확, Terrain 토글 시 트리 체크박스 동기, 비교표 12행 + 막대 12개, KPI `3.1 yr (1,133 d)`.

### 14.6 라운드 4 — 한국어 기본 UI (Park: "한국어가 default, 용어는 현장 용어로")

| 결정 | 내용 |
|---|---|
| 방식 | gettext 식: 소스 문자열은 영어(테스트가 단언하는 키 그대로), 렌더 시 `tr(text, vars?)`(`i18n/t.ts`)가 한국어 사전(`i18n/ko.ts`, 892건)을 찾고 없으면 영어 그대로. 공용 프리미티브(WorkflowCard · StatusBadge · ActionButton · Disclosure · PanelSection · MetricRow · PanelTabs · ModalDialog · InfoPopover · 리본 ToolButton · 플로우 독)가 자기 라벨을 번역하므로 호출부는 영어 키를 그대로 넘긴다. 합성 문자열은 템플릿(`'Reset from {stage}'`, `'{n} levels'` → `'레벨 {n}개'`): 치환은 조회 뒤라 어순 재배치 가능 |
| 기본값·전환 | `i18n/locale.ts`: 기본 **ko**, `VITE_DEFAULT_LOCALE=en`으로 빌드 고정, 브라우저별 선택은 `localStorage`(시나리오 필드 아님), `<html lang>` 동기. 상단 바 `한 / EN` 스위치(`locale-switch`). 전환 시 앱 트리를 `key={locale}`로 리마운트(`Root.tsx`) — 스토어·쿼리 캐시는 React 밖이라 유지, 열린 디스클로저 같은 일시 상태만 초기화. 요청·산출물·스테이지 불변 |
| 서체 | `IBM Plex Sans KR`(Google Fonts)을 세 서체 패밀리의 폴백으로 추가(라틴은 Barlow/Plex 유지, 한글만 KR); `:lang(ko) .plate`는 자간 0.04em |
| 테스트 | vitest `test.env.VITE_DEFAULT_LOCALE = 'en'`(기존 영어 단언 전부 유지), `i18n/i18n.test.tsx`(기본값 해석, 치환, 사전 건전성 — 빈 값 없음 · 키의 플레이스홀더 보존 · 한글 키 없음, 한국어 렌더), e2e 개발 서버 `en` 고정 + 한국어 전환(`설정` 탭, `html lang`) 후 영어 복귀 |
| 용어집 | `docs/i18n/terminology.json`(117 용어: 광체 · 하반 · 주향 · 경사 · 램프(사갱) · 갱구 · 수갱 · 레벨 · 드리프트 · 크로스컷 · 광주 · 충전 · 채광법 …, 채택 이유 포함) + `scripts/i18n_glossary.py` → `docs/i18n/glossary-ko-en.xlsx`(UI strings 시트: 영어 → 한국어 + 검토 열; Terminology 시트). Park 검증 후 수정 반영 |
| 남은 것 | 백엔드가 만드는 문자열(실패 사유, 데모 설명, 후보 id)은 그대로; 설계 평가 제목 9개는 사전으로 번역. drei `<Text>` 3D 라벨(L01 등)은 영어/ID 유지 |

## 15. PR-4 — Walk 대수선 (hardening-4-walkthrough, base `hardening-3-workspace-ui`)

Park(PR-3 라운드 4 지시, 스크린샷 1장): "1) 램프에서 walk 기능을 하면 geometry가 결합되는 부분에서 이런식으로 되어 있고 나갈 수 없게 되어 있어. 어떻게 해야하니? 2) 사람·차량·드론을 3인칭으로, 차량은 실제 RDT/ADT 크기 준용. 3) 미니맵은 반복되는 geometry에서 어색 — 레벨 구역에 들어오면 미니맵이 바뀌는 식으로."

### 15.1 측정 — 왜 나갈 수 없었나

| 원인 | 측정 | 조치 |
|---|---|---|
| (a) 4D에서 들어온 Walk(TIMELINE_SNAPSHOT) | 스크린샷의 어두운 벽은 `ApertureBarrierSet`의 `#2a251f` 면 — 20D.2가 분기 통행을 보류하면서 모든 분기부를 벽선 장벽으로 막아둔 설계 | W1a: 스냅샷 날에 ACTIVE인 LEVEL_ACCESS / DRIFT / CROSSCUT 조각을 충돌·표시하고, 미완 구간으로 열리는 구멍은 플러그로 막음(§15.2) |
| (b) 정적 Walk의 램프 벽 잔재 | 새 백엔드 탐침 `tests/test_junction_passability.py`(모든 선언 분기부, 자식 중심선 3폭·0.5 m 간격, 광선 4가닥: 바닥 0.3 m · 머리 1.6 m · 어깨 ±0.6 m @1.0 m, Möller–Trumbore)가 TABULAR 픽스처의 얕은 각 분기부 3곳(L01·L02·L03)에서 어깨 광선 명중: 접근로를 따라 10.0 m 지점, 바닥 위 0.74 m의 **램프 벽 삼각형**. 2폭(10 m) 부모 창은 자식 **안쪽 벽**(`R·acos(1−w/R)` ≈ 1.6 w)만 기준으로 잡혀 있어 자식 몸체 전체가 램프 벽선을 벗어나는 `R·acos(1−2w/R)` ≈ 2.8 w(13.7 m)까지의 벽 슬랩이 접근로 바깥 절반에 서 있었음 | `cut_tube` PARENT 쪽에 연속 확장 패스(`_extend_parent_pass`: 창 밖으로 양방향, 쿼드를 잃는 구간이 끝나면 정지, `PARENT_EXTENSION_MAX_WIDTHS` = 6 바운드, 동일 `PARENT_QUAD_OVERLAP_MIN` 규칙, 바닥은 절대 미절단). 개구부 보고에 `parentCutChainage`(부모 체인지 발자국) · `parentExtensionIntervals` 추가. 탐침 재실행: 명중 0 |
| DRIFT_STATION:L02:2 | 광선 출발점이 크로스컷 시작 링 평면 위(동일평면) → t≈0 잡음 | 탐침 1 mm 이동 임계(`t > 1e-3`) — 기하 변경 없음 |

### 15.2 구현

| 항목 | 내용 |
|---|---|
| W1a 시간축 분기 통행 | `walkthrough/temporalDevelopmentPlan.ts`(순수): ACTIVE 개발 → 규칙 173 매핑(geometryRef → 소유 아티팩트 → GLB `ranges` pieceId) → 조각별 트라이메시(`buildDevelopmentColliderUnits(geometry, selection)`, 같은 버퍼의 인덱스 창) + 활성 종류의 캡 프리미티브; 플러그 3종(ACCESS_END · DRIFT_FACE · CROSSCUT_MOUTH, 네트워크 토폴로지 + 소유 중심선 접선, `PlugBarrierSet`); 램프 개구부 장벽은 접근로가 ACTIVE가 아닌 레벨만, 범위는 백엔드 `parentCutChainage` + 1폭(구 보고는 2폭 창). 표시는 `TemporalDevelopmentLayer`(같은 계획 함수 → 보이는 것 = 충돌하는 것). 불일치는 세션 종료(fail closed) |
| W1b 캐릭터 컨트롤러 | `WalkthroughPlayer`: kinematicPosition 바디 + `KinematicCharacterController`(슬라이드, autostep 사람 0.35 / 차량 0.5 m, snap-to-ground, 경사 한계, 중력 수동 적분, `useBeforePhysicsStep` 고정 스텝). autostep은 규칙 188의 ≈0.2 m 벽선 잔차·실 스트립용이며 열린 통로의 대체물이 아님(탐침이 보증) |
| W2 3인칭 | 추적 카메라(`chaseCamera.ts`: 아바타 눈점 궤도, IJKL, 피치 클램프, `world.castRay` 가림 끌어당김 + 지붕에 막히면 피치를 단계적으로 평탄화, 명중 지점을 절대 넘지 않음 — 모든 피치가 최소 거리 안에서 막히면 가장 긴 가용 선의 가용점에 둠(`cramped`, 근평면 바로 밖이 하한); 트럭은 차체 뒤 꼬리 앵커 · 우측 0.9 m · 뒤 5 m · 앙각 18° · 조준점은 차체 길이만큼 앞(`lookAheadM`: 적재함은 화면 아래, 진행 방향이 중앙; 사람은 머리 위 1.5 m, 드론 1 m 앞) — 첫 투어에서 캡 기준 10 m 선이 지붕에 걸려 적재함 뒷면 앞 2.5 m로 끌려온 것, 투어 5에서 구 cramped 규칙이 스폰 트럭 뒤 카메라를 포털 평면 1 m 밖에 둔 것을 측정), 바디 스폰 = 규칙 102 입구 기준 6 m + 추적선(`anchorBackM + distanceM`: 사람 10.5 · 드론 9.5 · 45 t 트럭 ≈ 16 m — 6 m 기준에선 트럭 꼬리가 포털 평면 위, 카메라가 포털 캡에 막혀 적재함에 밀착됨을 측정), 차량 회전은 회전된 차체가 갱도와 교차하면 그 스텝에서 거부(`world.intersectionsWithShape`; 캐릭터 컨트롤러는 병진만 검사); 아바타의 시각 외피는 충돌 박스를 넘지 않음(적재함·캡 상단 = 프리셋 높이 — 투어 6에서 박스보다 0.5 m 높은 적재함이 앵커를 가려 화면을 채운 것을 측정), 아바타(`avatars.tsx` 절차적 프리미티브), 차량 프리셋(`vehicle.ts`: UG ADT 45 t 10.5×3.0×2.9 · UG ADT 60 t 11.6×3.6×3.4 · RDT 40 t 9.0×3.6×3.3 m, 회전반경 8.5/9.5/9.0 m — **대표 등급 제원, 사양 아님**, HUD에 표기), 조향 = 자전거 규칙(속도/회전반경, 2 m/s 하한, 60°/s 상한, 후진 시 반전). 눈점이 상호작용 광선(규칙 107)과 헤드램프 원점. V / HUD 선택으로 트럭 등급 전환(리마운트) |
| W3 레벨 미니맵 | `levelMap.ts`: RL → 레벨 선택(중위 레벨 간격의 절반), 그 레벨의 드리프트·크로스컷·접근로·램프 띠·네트워크 노드를 북쪽 위로 피팅, 레벨 사이는 램프 띠, 레벨 사다리; 시간축은 ACTIVE만. "이동…"에 LEVEL_ENTRY 대상(접근로가 충돌 중인 레벨만, 접근로 중심선 끝 3 m 앞, 규칙 220 개정) |
| 규칙 | 101 · 107 · 118 · 187 · 220 개정, 226 신설 |

### 15.3 수락

브라우저 투어 `shots_walk.py`(프로덕션 빌드 `VITE_DEFAULT_LOCALE=en`, 빈 데이터 디렉터리): 월드 → 레이아웃 → 레벨 → 굴착 메시(램프+개발) → 네트워크 → 생산 → 스케줄 → Walk(3인칭 사람 · 램프 보행 · 분기부 L01 이동 · 레벨 L01 입구 이동 · 드리프트 진입 · 차량 45 t/60 t · 드론 · 미니맵) → 4D 중간 날 → Walk(시간축: 열린 분기부 · 레벨 입구 · 막힌 분기부). 결과는 §15.4에 기록.

### 15.4 결과

| 항목 | 결과 |
|---|---|
| 브라우저 투어 7(`shots_walk.py`: 프로덕션 빌드 `VITE_DEFAULT_LOCALE=en`, 빈 데이터 디렉터리, Chromium swiftshader 1600×950) | 14장(walk-01 … walk-09b), page errors 0; 콘솔은 CDN 글꼴 인증서(`ERR_CERT_AUTHORITY_INVALID`, 라우팅된 로컬 폴백)와 Rapier 초기화 경고뿐. 스폰 CH: 사람 10 m · 45 t 트럭 16 m · 60 t 트럭 20 m(좌회전 후) · 드론 16 m. 정적 "이동…" 27개(포털 + 분기부 L01–L13 + 레벨 입구 L01–L13), 분기부 L01 → 미니맵 `L01 · RL 156 m`, 레벨 입구 → 드리프트 진입. 4D 509.8일(전체 1,132.9일) 스냅샷의 "이동…" 7개(포털 + 분기부·레벨 입구 L01–L03 — ACTIVE 접근로만), 열린 분기부 L01 통과 · 시간축 레벨 입구 L01 |
| 분기부 개구부 보고(투어 시나리오 13 레벨) | `parentCutChainage` 폭 8.5–9.6 m(탐침 측정: 분기부 약 1 m 뒤에서 시작), `parentExtensionIntervals` L12 0 · L05/L06/L07/L09 2 · 나머지 1 |
| 탐침 `backend/tests/test_junction_passability.py` | 3 passed(11.5 s): 선언 분기부 전부 탐침, 통행 단면 명중 0, 부모 확장 ≥ 1건 보고 |
| 투어 5·6에서 잡아 고친 트럭 카메라 결함 3건 | ① cramped 규칙이 최소 거리를 유지해 카메라가 포털 평면 1 m 밖(투어 5 walk-06) → 가장 긴 가용 선의 가용점(`CRAMPED_FLOOR_M` 0.2 m 하한); ② 6 m 스폰에서 트럭 꼬리가 포털 평면 위, 추적선이 포털 캡에 막힘(투어 5 walk-05b) → 바디 스폰 = 기준 6 m + `anchorBackM + distanceM`(투어 6: CH 16 m); ③ 적재함 시각 높이 3.41 m > 충돌 박스 2.9 m → 앵커가 적재함 아래(투어 6 walk-05: 적재함이 화면 상단 1/4부터 채움) → 외피 = 프리셋 높이, 조준점 차체 길이 앞(`lookAheadM`; 투어 7 walk-05b: 적재함 하단 1/5, 캡·갱도 중앙). 회전 교차 거부(`intersectionsWithShape`)는 같은 패스에서 추가 |
| 게이트 | frontend 5종 · FAST · FINAL FULL — 수치는 PR 본문과 규칙 126 보고에 기록 |

## 16. PR-5 — 분기부 접합선 정밀 절단 (hardening-5-junction-seam, base `hardening-4-walkthrough`)

Park(PR-4 리뷰 스크린샷, 레벨 입구를 접근로 안에서 본 장면): "중간에 이렇게 쐐기모양으로 마감이 덜되어 있는 부분이나 결합부위에서 구멍이 발견되기도 하는데 이런건 어떻게 해결하지?" → 선택 A(국소 정밀 접합선 절단).

### 16.1 측정 — 고치기 전에 잰 것

`backend/tests/test_junction_seam.py`(TABULAR 검증 픽스처, 선언 분기부 28곳): **쐐기** = 자식 외피 안에 중심이 들어간 부모 렌더 삼각형(허용 한계 3 × tol = 0.3 m: −tol 립 + 코드 처짐 밴드 2 tol), **구멍** = 자식 중심선(1.5폭, 1 m 간격)·부모 중심선 위 눈점(바닥 중심선 위 1.0 / 1.6 m, 피보나치 64방향, 15 m 상한)에서 쏜 광선이 첫 앞면 명중 전에 **암반에 도달**(0.25 m마다 표본, 근처 모든 굴착 외피 밖 tol 초과). 뒷면 명중만으로는 구멍이 아님(부모의 −tol 립을 뒤에서 맞는 것은 정상) — 진단으로 기록. L자 분기부 모서리(두 캡 평면 위) 눈점은 탐침 인공물이라 반 스텝 안은 제외.

| 항목 | 고치기 전 | 고친 뒤 |
|---|---|---|
| 광선 / 암반 도달 | 67,840 / 149 | 67,840 / 0 |
| 뒷면 명중(진단) | 171 | 26(모두 부모의 −tol 립, DRIFT) |
| 1 tol 초과 / 3 tol(한계) 초과 부모 삼각형 | 94 / ≥ 5(분기부 3곳) | 44 / 0 |
| 부모의 자식 외피 최대 침입 | 1.923 m | 0.167 m |
| 통행 탐침 명중(규칙 226 a, 램프 캡 포함) | 0(캡 제외) | 0 |

원인 네 가지(모두 측정): ① 부모 쿼드의 통째 투표(`PARENT_QUAD_OVERLAP_MIN` 6/9) — 자식이 2/3 미만 덮은 쿼드는 통째 유지 → 쐐기; ② 자식은 `+tol`, 부모는 `−tol`에서 절단 → 자식 잔재는 부모 벽 바깥 tol에서 시작, 부모 테두리는 자식 벽 안 tol까지 → 접합선 전체에 tol 폭 틈; ③ 램프 PORTAL/TERMINAL 캡은 절단 대상이 아니었음(L04 분기부 1.9 m 뒤에서 램프가 끝나 터미널 캡이 접근로를 가로막음) + 드리프트 끝 캡은 `+tol`로 절단되어 크로스컷이 뚫는 자리에 tol 폭 고리 틈; ④ 실(sill)이 코드 양끝 사이 한 장의 사변형이어서 측벽(잼)이 코드 높이까지 서 있으면 붕괴 → tol 높이 띠가 통째 열림(레벨 입구 바닥선 탈출의 원인), 평평한 실은 방향 결정 불가.

### 16.2 구현(규칙 227)

| 항목 | 내용 |
|---|---|
| 부모 쪽 | `cut_tube` PARENT · `_judge_parent_interval` · 확장 패스 · `cut_cap(side="PARENT")`(드리프트 끝 캡 + 램프 포털/터미널 캡, `PARENT_EXTENSION_MAX_WIDTHS` 안의 모든 캡): 자식의 **판정 외피**(바닥을 `PARENT_JUDGE_FLOOR_DROP_TOLERANCES`=2 × tol 내린 자식)에 대해 `−tol` 수위로 정밀 판정 — 안 = 생략, 밖 = 유지, 걸침 = 자식 바닥과 같은 코드 클립(`wall_clips`, 두 분기부가 공유하는 쿼드는 `merge_parent_cut` 재절단). 자식과 일치하는 면(접선 분기 시작, T자 천정)은 부모가 유지, 부모 바닥선은 절대 미절단, 모든 문설주에 1 tol 립 |
| 자식 쪽 | 바닥·벽·천정 모두 부모의 **정확한 표면**에서 절단(`CHILD_JUDGE_LEVEL` 1e-7 m: 안쪽으로의 수치 타이브레이크, 정점 병합 거리의 1/10), 부모 바닥을 `CHILD_JUDGE_FLOOR_DROP_WIDTHS`=1폭 내린 외피 기준 — 부모 바닥 아래 자식 면은 절대 안 잘리는 바닥 밑이므로 생략, 바닥 클립 코드는 규칙 188 바닥 어긋남과 무관하게 부모 벽면(또는 끝면) 위에 놓임. 자식 입구 캡은 `cut_cap(side="CHILD")` |
| 실 = 라이저 | `_with_sills`: 코드를 tol/2 간격 스테이션으로 표본, 각 스테이션 아래 부모 바닥 **경계**(측면선, 또는 코드가 끝면 위면 바닥 끝선)에서 `_riser_top`으로 부모 벽의 잔존 상단을 찾아(자식 바닥이 위면 코드 아래 tol, 아래면 바닥선, 코드 양끝 tol 안은 코드 높이 = 잼 립) 라이저 ≥ 1 mm인 연속 구간마다 사변형 1장(한 스테이션 확장). 방향 = 암반 쪽(올라가는 단 → 부모 중심선 반대, 내려가는 단 → 부모 중심선 쪽, 평평 → 아래) |
| 렌더 정리 | `_clean_render_loop`: 모든 클립 잔재·캡 클립·실에 1 mm 정점 병합 · 퇴화 팬 제거 · 1e-6 m² 하한(20D.2.1 입구 캡 규칙의 일반화), 코드는 정리된 루프에서 읽음 — float32에서 퇴화하는 슬리버는 면이 아니므로 버려도 열리는 것이 없음 |
| 보고 | 개구부에 `parentClippedWallQuads` · `parentUnclippedWallQuads` · `parentReplacementTriangles`; 램프 보고의 `junctions`에 캡 절단 계수 |
| 탐침 | `tests/test_junction_seam.py`(위 §16.1, 결과는 `pr5_seam_escapes` · `pr5_seam_intrusion` 프로퍼티), `tests/test_junction_passability.py`에 램프 캡 포함, 기존 20D/PR-2 테스트는 새 계약(정확한 표면 · 라이저 실 · 캡 계수)으로 갱신, RT-42 회귀는 실이 평면 틈이 아니라 라이저임을 단언 |

### 16.3 결과

| 항목 | 결과 |
|---|---|
| 접합선 탐침 | §16.1 표 — 암반 도달 0, 한계 초과 쐐기 0, 최대 침입 0.167 m |
| 통행 탐침 | 0 명중(램프 캡 포함) |
| 램프 L04 터미널 캡 | L04 터미널 캡: 팬 7 생략 · 12 클립 · 대체 삼각형 22(캡 삼각형 19 → 22), 램프 벽 쿼드 15 클립 · 0 미클립 · 대체 31; 통행 탐침 명중 0 |
| 게이트 | frontend 5종(typecheck · lint · prettier · vitest 93 파일 701 · build) · FAST · FINAL FULL — 수치는 PR 본문과 규칙 126 보고에 기록 |
| 남은 것 | 모든 문설주의 1 tol(0.1 m) 립과 클립 밴드 안 코드 처짐(측정 최대 0.167 m); 경사진 접합부 바닥(뱅킹)과 개발 전체의 수밀 합집합은 Phase 20D 범위 그대로 |

### 16.4 라운드 2 — 기본 시나리오 회귀(캡 단부 · 불연속 위 표본)

PR-6 수락 투어가 기본 "광산 생성" 시나리오(레벨 13, 선언 분기부 247 = RAMP_ACCESS 13 · ACCESS_DRIFT 13 · DRIFT_CROSSCUT 221)에서 개발 메시 FAILED를 잡았다: `JUNCTION_CLIP_TOPOLOGY: JUNCTION:L01:S-08: floor quad (1, 10) boundary not representable after 10 subdivisions … corner sd [inf, inf, inf, inf]`. 램프 터널 메시는 SUCCESS. 검증 픽스처(스테이션 20곳 중 끝단 8곳)는 운 좋게 통과했고, 안내 워크플로 e2e가 이 메시를 만들기 때문에 FULL은 e2e 단계에서 실패했을 것이다(FULL 50 % 지점에서 중단하고 수정).

| 항목 | 내용 |
|---|---|
| 원인 | 드리프트 **끝단**의 크로스컷(L자 분기부)은 바닥 중심선이 드리프트 **끝단 평면 위에 정확히** 놓인다. 판정 외피는 링 구간 너머를 `+inf`로 보고하므로 그 평면 위 점이 부동소수점에 따라 "5 m 안"(바닥을 1폭 내린 외피) 또는 "밖"으로 읽히고, 평면 안에 놓인 쿼드 **모서리**는 세분을 거듭해도 수렴하지 않는다 |
| 수정 1 — 캡 단부 | `TubeEnvelope.with_end_planes(start, end)`: 판정 외피가 자기 솔리드의 **표면인 실제 단부**(ring 0 / 마지막 ring)를 선언하면 그 끝단 평면의 반공간이 프로파일 반평면들의 max에 합류 → 필드가 연속이고 평면 위에서 정확히 0. 자식 쪽 판정(부모 외피)은 부모의 두 단부 모두(끝단 캡 · 램프 포털/터미널 캡 · 접근로의 열린 끝 — 부모 공동이 끝나는 곳), 부모 쪽 판정(자식 외피)은 자식의 **먼** 단부만 — 자식의 **열린 분기부 단부는 선언하지 않음**(부모 공동이 그 평면을 지나 계속되며, 거기에 −tol 립을 두면 부모 캡의 핀(fin)이 입구 가운데 선다) |
| 수정 2 — 불연속 위 표본 | 선언되지 않은 구간 끝(윈도 가장자리 · 열린 끝) 너머는 그대로 `+inf`. 코드 충실도 검사(`_edges_stay`)에서 실패한 표본은 루프 내부 쪽으로 정점 병합 거리(1e-6 m)만큼 밀어 재판정 — 진짜 침입/포켓은 그대로 실패 |
| 계측기 | 접합선·통행 탐침은 선언 없는 평범한 `+inf` 외피를 그대로 쓴다(측정 의미 불변) |

| 결과 | 고치기 전 | 고친 뒤 |
|---|---|---|
| 기본 시나리오 개발 메시 | FAILED (L01:S-08) | SUCCESS — 분기부 247 모두 개방, 제거 삼각형 44,609, 부모 벽 쿼드 클립 4,015 · 미클립 0 · 대체 8,472, 자식 바닥 클립 703 · 벽 클립 4,788 · 미클립 0 · 대체 12,131, 150.3 s(4 CPU) |
| 기본 시나리오 램프 터널 메시 | SUCCESS, 제거 4,570 · 클립 597 · 대체 1,248 | 동일(삼각형 단위 불변) |
| TABULAR 접합선 탐침 | 암반 도달 0 · 최대 침입 0.167 m | 동일 |
| 유형 분기부 · RT-42 · 통행 탐침 | 45 통과 | 45 통과 |
| 회귀 테스트 | — | `tests/test_junction_capped_ends.py`: 캡 단부 연속성 · 불연속 위 표본 · 합성 L자 분기부 16 자세(회전·비정수 좌표)에서 자식 바닥 코드가 끝단 평면 위에 놓임 |
## 17. PR-6 — 트럭 시점 (hardening-6-truck-views, base `hardening-5-junction-seam`)

Park(PR-4 리뷰, 같은 메시지): "트럭의 경우 앞을 너무 가려서 실제로 의미가 없는데 … 트럭을 투명도 높여서 표현하거나 3/1인칭 전환이 가능하도록 해야할까" → 둘 다("너말대로 두가지를 같이하자").

### 17.1 측정 — 고치기 전에 잰 것

`frontend/src/walkthrough/cameraView.test.ts`의 프레임 점유율 계측기: MineCanvas 카메라(세로 FOV 45°, 1600 × 950)에서 픽셀 중심 광선 320 × 190개를 쏘아 트럭 계획 상자(`truckLayout`)에 맞는 비율. 추적 카메라는 PR-4 기본 테일 라인(5 m 뒤 · 0.9 m 우측 · −18° · 차체 한 길이 앞 조준), 장애물 없음.

| 등급 | 프레임 전체 | 중앙 1/3 | 전방 차선(폭 중앙 1/4 × 높이 20–60 %) |
|---|---|---|---|
| UG ADT 45 t | 18.0 % | 24.9 % | 50.9 % |
| UG ADT 60 t | 21.3 % | 27.6 % | 58.3 % |
| RDT 40 t | 22.3 % | 31.7 % | 61.9 % |

앞길(전방 차선)의 절반 이상이 차체 뒤에 있다 — Park의 관찰 그대로.

### 17.2 구현(규칙 228)

| 항목 | 내용 |
|---|---|
| 고스트 차체 | VEHICLE 아바타를 두 시점 모두 반투명(`GHOST_OPACITY` 0.32, depthWrite 끔 — 겹치는 부품이 서로 구멍을 내지 않음)으로, 계획 상자 모서리를 선으로 외곽 표시(`avatars.tsx`). 운전석 시점에서 아래를 보면 자기 보닛이 바닥 위 외곽선으로 읽힌다(투어 측정: 불투명 보닛은 프레임 아래 절반을 램프 빛의 평면 하나로 채웠다). 사람·드론은 불투명 유지. 형상 변화 없음(점유율 동일, 32 % 불투명도로 그릴 뿐) |
| 운전석 시점 | F(HUD 토글도) → `viewerStore.walkCameraView` CHASE ⇄ CAB(일시 상태, 차체 전환(1/2/3·V)에도 유지, Walk 종료 시 CHASE로, 저장 안 함 — 규칙 99). 카메라를 차체의 1인칭 눈점에 둔다: 트럭 = `truckLayout(preset).cabEye`(캡 상자 안 운전석, 바닥 위 2.41 / 2.80 / 2.75 m), 사람 = 1.6 m 눈, 드론 = 몸체 앞. 차체 요로 회전, 궤도 요/피치(IJKL)로 바라봄, 피치 한계 [−60°, +45°], 전환 시 수평. 캡 외피·앞유리는 안에서 그리지 않음, 사람·드론 아바타는 숨김 |
| 레이아웃 권위 | `vehicle.ts::truckLayout` — 아바타와 운전석 눈점이 같은 수치에서 나옴(45 t 수치는 PR-4 아바타와 동일, `vehicle.test.ts`로 고정) |
| 바뀌지 않은 것 | 로코모션 · 충돌체 · 오토스텝 · 스폰(`bodySpawnChainageM`) · 추적 차폐 해상(`resolveChase`) — 시점 전환은 리마운트가 아니다 |
| 상호작용 | 어느 시점이든 그 시점의 눈점이 상호작용 광선의 원점(규칙 107) |
| 헤드램프 | 빔은 어느 시점이든 차체의 **램프 점**에서 나간다(`cameraView.ts::lampOffset`: 트럭 = 범퍼의 전조등 중점, 사람 = 캡 램프(눈), 드론 = 몸체 앞). 투어에서 측정: 운전석(눈)에서 나가는 빔이 운전석 시점으로 아래를 볼 때 0.9 m 앞 자기 보닛을 비춰 화면이 램프 색으로 날아갔다 |
| HUD | 모드 버튼 옆 `F 운전석 시점`/`F 1인칭 시점` 토글(aria-pressed), 범례에 F 행, 트럭 등급 메모에 "추적 시점에서는 차체를 반투명으로 표시" |
| 테스트 | `cameraView.test.ts`(계약 + 계측), `vehicle.test.ts`(레이아웃), `WalkthroughHUD.test.tsx`(F 토글·범례), `viewerStore.test.ts`(토글·Walk 종료 리셋) |

### 17.3 결과

| 항목 | 결과 |
|---|---|
| 운전석 시점 전방 | 수평 피치에서 세 등급 모두 차체 점유 0 %(전방 차선 0 %); 20° 아래를 보면 45 t 17.2 % · 60 t 11.9 % · RDT 0 % — 자기 범퍼가 프레임 아래에 보이는 것으로 실제 운전석과 같음, 전방 차선은 0 % |
| 추적 시점 | 점유율 표 §17.1 그대로, 32 % 불투명도 + 모서리선 |
| 게이트 | frontend 5종 · FAST · FULL — 수치는 규칙 126 보고에 |
| 브라우저 수락 | 추적 고스트 / 운전석 / 1인칭 사람 / 드론 스크린샷 — 경로는 보고에. 같은 투어가 PR-5 라운드 2 회귀(§16.4)를 잡았고, 수정 뒤 "광산 생성"부터 굴착 메시 준비까지 212 s(개발 메시 PR-4 93 s → PR-5 158 s, 같은 상자·같은 아티팩트, 동시 FULL 부하 하 측정) |
| 남은 것 | 캡 내부(계기판·필러)는 모델링하지 않음(규칙 15: 자산 없음); 고스트는 X-ray 식(겹치는 부품이 혼합) · 불투명도 상수; 운전석 시점의 미러·후방 카메라 없음 |

## 18. PR-8 — 의존성 드리프트: mypy 2.5 (hardening-8-mypy-2.5-typing, base main `362b0ec`)

PR #59 머지 뒤 main `362b0ec`의 FULL backend가 실패했다(2026-12-22 23:23 → 2026-12-23 00:09 UTC). 테스트는 2001 passed / 0 failed 그대로였고 mypy 게이트 하나만 실패했다 — PR #59가 건드리지 않은 파일에서.

### 18.1 측정

| 항목 | 값 |
|---|---|
| 실패 | `src/minegen/design/junctions.py:460: error: Returning Any from function declared to return "ndarray[tuple[Any, ...], dtype[float64]]"  [no-any-return]` → `FULL: FAIL … GATE_FAILED:mypy` |
| 같은 트리의 이전 결과 | PR head `0ed4267`(머지 커밋과 트리 동일) FULL backend PASS, 2026-10-21 |
| 두 CI 실행의 설치 버전 차이 | mypy 2.4.0 → 2.5.0 · numpy 2.5.4 → 2.5.5 · types-networkx 3.6.1.20261021 → 3.7.0.20261221 · ruff 0.17.1 → 0.17.8 · pytest 9.1.1 → 9.2.0 외(총 30개 패키지) |
| 로컬 재현 | mypy 2.4.1 + numpy 2.5.5 + types-networkx 3.7.0.20261221 → `Success: no issues found in 205 source files`; mypy만 2.5.0으로 올리면 같은 오류 1건. 원인은 mypy 2.5.0(이 버전에서 `d`, `d.max(axis=1)`, `sd`가 모두 `Any`로 드러난다) |

### 18.2 구현 · 결과

`sd: FloatArray = d.max(axis=1)` — 선언 한 줄, 런타임 변화 없음. mypy 2.4.1 · 2.5.0 모두 `Success: no issues found in 205 source files`.

남은 것(결정 사항): dev 의존성은 하한만 있다(`mypy>=1.10`, `ruff>=0.5`, `numpy>=1.26`, `types-networkx` 무제한). 코드가 그대로여도 새 릴리스가 나오면 main이 다시 실패할 수 있고, 이번이 그 사례다. 제약 파일로 고정할지는 하지 않고 남긴다.

## 19. PR-9 — 생성 속도: 굴착 메시 · 네트워크 (hardening-9-generation-speed, base `hardening-8-mypy-2.5-typing`)

Park: "전체적으로 아키텍처를 한번 보고 점검해줘. 전체적으로 프로그램이 무거워 보일 수 있는데, 최적화 혹은 consolidation 할 수 있는 작업을 수행하자." 점검 전체와 남은 후보는 `docs/consolidation-baseline.md` §12. 이 절은 그중 백엔드 생성 시간.

### 19.1 측정 — 고치기 전에 잰 것

기본 광산(seed 42: 13 레벨, 굴진 247본, 네트워크 간선 496)을 저장된 상태에서 단계별로 다시 생성한 프로세스 내 시간(main `362b0ec`): 합계 200.9 s 중 **개발 메시 146.0 s(73 %)**, 레이아웃 탐색 24.6 s, 램프 메시 14.7 s, 네트워크 6.7 s, 용도 그래프 5.5 s, 나머지 여덟 단계 합 3.5 s. (가이드 플로우 녹화 때 화면에서 잰 대기도 같은 순서였다: 개발 메시 105.8 s, 후보 탐색 17.9 s, 램프 메시 12.6 s.)

개발 메시 1회 빌드의 cProfile(프로파일러 하 281.4 s):

| 함수 | 호출 수 | 누적 | 비고 |
|---|---|---|---|
| `TubeEnvelope.signed_distance` | 585,070 | 142.2 s (50 %) | 분기부 절단의 이분법이 점 1–2개로 호출(교차점 하나에 40회) |
| `tunnel_mesh._accumulate_normal` | 839,263 | 96.4 s (34 %) | 렌더 법선: 삼각형 하나에 numpy 왕복 한 번 |
| 그 안의 `np.cross` | 1,469,781 | 84.7 s | 3-벡터 하나에 축 재배열(`moveaxis`) 3번 |
| 그 안의 `np.linalg.norm` | 7,302,118 | 34.3 s | 인자 처리 오버헤드 |

산술이 아니라 **작은 배열에 대한 numpy 호출 오버헤드**가 빌드의 대부분이었다. 네트워크 · 용도 그래프 단계는 프로파일의 거의 전부가 `nx.maximum_flow` 483회(지하 노드마다 한 번: 잔여 네트워크를 새로 만들고, 프리플로를 유량으로 바꾸는 2단계까지 돌리고, 유량 사전을 만들어 버림) — 쓰는 것은 유량 **값** 하나다.

### 19.2 구현(규칙 229)

| 항목 | 내용 |
|---|---|
| 렌더 법선 | `tunnel_mesh._accumulate_normals` — 삼각형 목록 일괄형. 삼각형별 산술은 원소별(IEEE, 묶음 크기와 무관), 내적은 `_row_dots`, `acos`는 기준 구현의 클램프 식 그대로 `math.acos`, 누적은 `np.add.at`(버퍼 없음, 삼각형 순 · 꼭짓점 a → b → c). 스윕이 돌던 네 루프를 같은 묶음 그대로 대체. 기준 구현 `_accumulate_normal`은 정의로 남긴다 |
| 행 내적 | `_row_dots` = 쌓인 `행 @ 열` 곱. numpy가 1-D `dot`과 같은 커널로 계산 → 비트 동일. `einsum("ij,ij->i")` · `(a*b).sum(axis=1)`은 **아니다**: 세 곱의 결합 순서가 달라 난수 행 400,000개 중 113,022 / 84,918개에서 마지막 비트가 다르다(측정) |
| 행 외적 · 노름 | `profile.cross_rows`(np.cross와 같은 곱-뺄셈 세 식, 새 C-연속 배열에 기록), `profile.row_norms`(`linalg.norm(axis=1, keepdims)`이 내부에서 계산하는 식 그대로). `gravity_frames`가 사용 |
| 메모리 배치 | 값이 같아도 배치가 다르면(열을 치환한 임시 배열) 뒤따르는 `einsum`의 합 순서가 달라져 마지막 비트가 바뀐다(측정). 그래서 `cross_rows`는 `np.cross`처럼 새 C-연속 배열을 돌려준다 |
| `signed_distance` | 창별 구간 현(시작점 · 현 · 제곱 길이) 메모(링 중심과 창만의 순수 함수, 엔벌로프 동일성에 포함 안 됨), `np.clip` · `np.argmin` 래퍼 대신 같은 메서드, 스팬 끝 판정은 해당 점이 있을 때만, `np.stack` 대신 직접 채움. 이분법의 `p_out − p_in`은 루프 밖으로 |
| 경로 수 | `network/flow.py::edge_disjoint_path_counts` — 네트워크의 지표 경로 중복도(규칙 70)와 용도 그래프의 비상 탈출 경로 수가 함께 쓴다(같은 루프 두 벌을 하나로). 잔여 네트워크는 빌드당 한 번 만들어 재사용, 값만 요청, 증가 경로(Edmonds–Karp). 최대 유량의 **값**은 유일하므로 결과 선택이 아니라 비용 선택 |
| 바뀌지 않은 것 | `CLIP_BISECTION_ITERATIONS`(40) · `CLIP_CHORD_SAMPLES` · `CLIP_MAX_SUBDIVISION_DEPTH` · 병합 거리 · 모든 허용오차 · 표본 · 절단 로직의 흐름. `signed_distance` 호출 수는 585,070 그대로다 |
| 테스트 | `tests/test_mesh_exactness.py`(35) — 변경 전 식을 **오라클**로 그대로 두고 float64 비트 비교(행 헬퍼, 중력 프레임, 법선 누적, `signed_distance` 3,000 사례 + 큰 묶음 + 퇴화 호출, 메모의 동일성 분리). `tests/test_network_flow.py`(62) — 변경 전 호출(`nx.maximum_flow` 노드당 한 번)과 모든 노드에서 비교 |

### 19.3 결과

같은 기계 · 같은 광산 · FULL backend가 동시에 도는 같은 부하에서 번갈아 잰 값:

| 단계 | main `362b0ec` | PR-9 | 산출물 |
|---|---|---|---|
| 개발 메시(2회씩) | 146.8 · 141.0 s | 84.8 · 83.5 s | `development_mesh.glb` sha256 `e7789c67…` — 네 번 모두 동일 |
| 램프 메시(2회씩) | 20.8 · 15.0 s | 6.6 · 10.3 s | `tunnel_mesh.glb` `0a4a0cf8…` — 동일 |
| 수갱 메시(2회씩) | 1.44 · 1.24 s | 0.31 · 0.30 s | `shaft_mesh.glb` `1774890c…` — 동일 |
| 네트워크 | 6.67 s | 0.18 s | `network.json` 바이트 동일 |
| 용도 그래프 | 5.51 s | 0.21 s | 16,228개 값 중 `metrics.buildSeconds`와 방금 다시 쓴 network의 stat 리비전 2개만 다름 |
| 13개 단계 합(레벨부터 순서대로 재생성 + 레이아웃 탐색) | 200.9 s | 103.2 s | — |

메시 보고서 JSON은 `generationSeconds` 하나만 다르다(개발 메시 18,012개 값 · 램프 492 · 수갱 358). 프로파일러 하 개발 메시 281.4 → 118.4 s: 법선 누적 96.4 → 3.0 s, `signed_distance` 142.2 → 78.4 s(호출 수 동일), `np.cross` 호출 1,469,781 → 43,795.

남은 것: 개발 메시의 나머지는 거의 전부 분기부 절단의 이분법(9,862회 × 40반복, 호출마다 점 1–2개)이다. 쿼드 사이를 묶어 한 번에 평가하면 더 줄지만 절단 로직의 흐름을 바꾸는 일이고 `einsum` 결과가 묶음 모양에 따라 비트가 달라질 수 있어, 바이트 동일성을 다시 증명해야 한다 — 하지 않았다. 레이아웃 탐색(20–25 s)은 레벨별 접근 탐색(`access._search_level` 897회, `build_connector` 49,014회, `nearest_on_polyline` 26,808회)에 고르게 퍼져 있어 손대지 않았다.

## 20. PR-10 — 프론트엔드 로드와 Walk 충돌체 (hardening-10-frontend-load, base `hardening-9-generation-speed`)

같은 요청의 프론트엔드 쪽. 화면에 보이는 것과 숫자는 하나도 바뀌지 않는다.

### 20.1 측정 — 고치기 전에 잰 것

번들(프로덕션 빌드의 소스맵으로 모듈별 바이트 귀속):

| 앱 청크 `index-*.js` 3,159,454 B의 구성 | 바이트 | 비율 |
|---|---|---|
| 물리 엔진(`@dimforge/rapier3d-compat` 2,237,811 — 이 중 base64 WASM 2,092,532 — + `@react-three/rapier` 23,289) | 2,261,100 | 71.6 % |
| 차트(`recharts` 260,693 + 그 의존성 151,340) | 412,033 | 13.0 % |
| 앱 소스 전체 | 484,791 | 15.3 % |

물리 엔진은 Walk에서만, 차트는 Analysis와 4D 결과 카드에서만 쓰이는데 모든 방문자가 첫 화면 전에 받아 파싱했다. 저장소에 동적 `import()`는 하나도 없었다.

Walk 충돌체(실제 브라우저, 기본 광산 seed 42, 같은 백엔드, 번갈아 2회씩):

| 시나리오 | 준비까지 | JS 힙 |
|---|---|---|
| 3D에서 Walk(STATIC_FINAL) | 3.25 · 2.06 s | 191.3 · 191.5 MB |
| 4D 마지막 날(1132.3 / 1133)에서 Walk(TIMELINE_SNAPSHOT) | **23.5 · 21.1 s** | **3,697 · 3,683 MB** |

원인: 충돌체 단위는 모두 GLB당 하나의 공유 정점 버퍼(개발 메시 288,308 정점)를 가리키고 자기 인덱스 창만 다르다(규칙 100 / 104 — 단위의 모델로는 옳다). 그런데 물리 바인딩은 충돌체를 만들 때마다 정점 배열 **전체**를 복사한다(`react-three-rapier.esm.js::scaleVertices` = `Array.from(vertices)`). 스냅샷 Walk는 활성 조각마다 충돌체 하나이므로, 수백 개 조각 × 버퍼 전체. 상호작용 광선의 차폐 메시도 같은 공유 버퍼 위라 단위마다 경계 구가 터널 전체여서, 매 프레임 램프 삼각형 전부를 검사했다.

### 20.2 구현(규칙 230)

| 항목 | 내용 |
|---|---|
| Walk 런타임 지연 로딩 | `walkthrough/lazyRuntime.ts` — `WalkthroughRuntime`을 동적 import 뒤로. 광산이 Walk 가능해지면 청크를 미리 받아 두고, 받아 둔 뒤에는 **직접** 마운트한다(지연 경계는 청크가 아직 오는 중일 때만). 캔버스에 새 `Suspense` 경계는 두지 않는다 — 런타임의 서스펜드는 물리 월드의 것이 늘 그랬듯 캔버스 루트가 처리한다. 청크를 받지 못하면 기존 `onGeometryError` 출구로 Walk를 떠난다(카메라 컨트롤러 없는 뷰포트를 남기지 않음) |
| Analysis · 4D 결과 지연 로딩 | `LeftPanel.tsx::AnalysisCenter`의 `AnalysisWorkspace`, `RightPanel.tsx`의 `FourDResults` — 차트 라이브러리로 가는 정적 경로는 이 둘뿐 |
| 진입 청크 보호 | `src/entryChunk.test.ts` — `main.tsx`에서 정적 import 그래프를 따라가 물리 엔진·차트 패키지가 다시 정적으로 닿으면 경로를 이름으로 대며 실패. 동적 import는 같은 모듈을 누구도 정적으로 import하지 않을 때만 경계다 |
| 충돌체 전송 형태 | `walkthrough/colliderTransport.ts::compactColliderUnits` — 단위별로 자기 삼각형이 참조하는 정점만, 처음 쓰인 순서로, 인덱스는 그에 맞게. 삼각형 순서 · 와인딩 · 좌표(float32 비트) 불변. `TunnelColliderSet`(기하당 한 번, 활성 필터 **앞**에서 — 구간 토글이 남는 충돌체에 새 배열을 주지 않음, 규칙 104), `DevelopmentColliderSet`, `WalkthroughInteraction`의 차폐 메시가 이 형태를 쓴다 |
| 바뀌지 않은 것 | 단위 빌더(`buildColliderUnits` / `buildDevelopmentColliderUnits`)와 그 계약(공유 버퍼 · 원본 인덱스 창 · 단위 id) — 빌더 테스트 그대로. 로코모션 · 스폰 · 텔레포트 · 차폐 판정 · 어떤 수치도 |
| 테스트 | `entryChunk.test.ts`(4), `colliderTransport.test.ts`(6: 삼각형별 좌표 비트 동일, 참조 정점만, 원본 불변, 광선 400개의 최근접 차폐 거리가 공유 버퍼 메시와 동일, 범위 밖 인덱스 거부) |

### 20.3 결과

| 항목 | 이전 | 이후 |
|---|---|---|
| 앱 청크 | 3,159,454 B (gzip 1,101,333) | 385,201 B (gzip 119,079) |
| 셸이 뜨기 전에 받는 JS | 4,468,035 B (3 파일) | 1,693,788 B (3 파일) |
| 지연 청크 | — | Walk 런타임 2,289,078 · 차트 392,411 · Analysis 91,777 · 4D 결과 4,397 |
| 3D에서 Walk 준비(2회) | 3.25 · 2.06 s · 힙 191 MB | 1.96 · 1.39 s · 힙 122 MB |
| 4D 마지막 날에서 Walk 준비(2회) | 23.5 · 21.1 s · 힙 3,697 · 3,683 MB | 3.54 · 2.78 s · 힙 122 · 117 MB |
| 같은 입력(W 6초)의 이동 | CH 10 → 35–36 m | CH 10 → 35–36 m(마지막 1 m는 프레임 타이밍을 따른다 — 두 값이 두 빌드 모두에서 나온다) |
| Analysis · 4D | 차트 3 · NPV USD 148,210,094 · 4D 차트 4 | 동일 |
| 페이지 오류 | 없음 | 없음 |
| 측정 중 버린 것 | — | 런타임을 캔버스 안의 별도 `Suspense`로 감싸면 로딩 중에도 씬이 계속 렌더되어(GPU 없는 측정 환경에서는 프레임이 비싸다) 3D에서의 Walk 진입이 1.9 → 2.7–3.1 s로 느려졌다. 로드된 모듈이라도 `lazy` 컴포넌트는 첫 렌더에 한 번 서스펜드한다 — 둘 다 뺐다 |
| 게이트 | — | frontend 5종 · e2e — 수치는 규칙 126 보고에 |

남은 것(하지 않음, `docs/consolidation-baseline.md` §12에 등록): 4D 차트가 애니메이션 프레임마다 다시 그려짐 · 4D 차트의 "현재 일" 표시선이 범주형 축이라 사실상 보이지 않음(고치면 화면이 바뀜) · 캔버스가 정지 중에도 계속 렌더(`frameloop="demand"` 아님) · 3D 라벨 글꼴을 런타임에 CDN에서 받음(막힌 망에서는 UI 클릭이 먹지 않는 것을 재현).

### 20.4 라운드 2 — R0 독립 검토(B1 · B2): 늦게 오는 청크와 거부되는 청크

Park이 전달한 R0 독립 검증(2026-12-27 KST, 검토 head `94572db`)의 판정은 #62 **BLOCK**이었다. 지연 로딩을 넣으면서 "청크가 늦게 온다"와 "청크가 오지 않는다" 두 경우를 다루지 않았다.

| | 검토 지적 | 고치기 전에 재현한 것(프로덕션 빌드, 실제 청크) |
|---|---|---|
| B1 | Analysis 완료 처리가 `Suspense` **바깥**의 `AnalysisCenter`에서 실행된다 — 규칙 191은 "실제로 본 작업공간"을 완료 조건으로 둔다 | Analysis 청크 응답을 붙잡아 둔 채 Analysis 단계를 열면 작업공간이 없는데도 흐름이 Analysis ✓ · Export ●로 바뀐다. 그 상태에서 **다른 완성 광산**(CUT_AND_FILL 데모)을 열면 그 광산도 Analysis ✓ · Export ●가 된다 |
| B2 | 거부된 `lazy` import를 격리할 경계가 없다. Walk는 첫 실패의 대체 컴포넌트를 페이지 수명 동안 재사용한다 | Analysis · 4D 결과 · 공유 차트 청크를 각각 거부하면 React 루트가 비고(`#root` 자식 0) "Failed to fetch dynamically imported module"이 미처리 페이지 오류로 나온다. Walk 청크를 거부하면 원래 뷰로 돌아오지만 아무 안내가 없고, 망을 되살린 뒤에도 Walk 버튼은 요청을 **0건** 보내며 다시 들어가지 못한다 |

구현(규칙 230 (c)):

| 항목 | 내용 |
|---|---|
| 완료 위치 | 완료 effect를 `AnalysisCenter`(프레임)에서 지연 로딩되는 `AnalysisWorkspace` **자체**로 옮겼다. 그 컴포넌트의 내용이 커밋된 뒤에만, Analysis 모드 · 유효한 장면 · 화면의 장면 리비전에 대해 기록한다. 떠난 뒤 도착한 응답은 아무것도 마운트하지 않으므로 아무것도 완료하지 않는다. 스토어의 중복 방지와 리비전 격리(라운드 3 B2)는 그대로 |
| 패널 격리 | `components/ui/LazySection.tsx` — `Suspense`를 감싼 오류 경계. 청크가 거부되면 **그 패널 자리**에 무엇이 실패했는지 · 브라우저가 알려 준 이유 · `다시 시도` · `페이지 새로고침`을 보여 준다. 공통 내비게이션 · 열린 광산 · 다른 패널 · 타임라인은 그대로다. `React.lazy`는 거부를 영구히 기억하므로 시도마다 lazy 컴포넌트를 새로 만든다 — 다시 시도는 새 `import()`다 |
| 렌더 오류와 구분 | 같은 경계가 패널을 **렌더하다가** 난 예외도 패널 안에 가둔다. 거부된 import에는 표식(`ChunkLoadError`)을 붙여, 다운로드 실패일 때만 "내려받지 못했다"고 말하고 렌더 오류는 "표시 중 오류로 멈췄다"고 말한다 |
| 자동 동작 없음 | 스스로 재시도하거나 새로고침하지 않는다. 새로고침은 사용자의 클릭이며, 문구가 그 대가를 밝힌다(애플리케이션이 다시 시작된다 · 저장된 광산은 파일 › 열기…로 다시 연다 · 저장하지 않은 입력은 사라진다) |
| Walk | Walk **진입 1회 = lazy 경계 1개 = import 시도 1회**. 경계는 캔버스가 커밋된 state로 쥔 진입 id로 키를 잡는다. 실패한 진입은 들어온 뷰(3D 또는 4D)로 돌아오고 `WalkRuntimeNotice`(워크스루 다시 시도 — 같은 준비 게이트를 거친다 · 페이지 새로고침 · 닫기)를 띄운다. 다음 진입은 새 요청이고, 거부된 사전 로딩은 조용하며, 복구가 실행 중인 런타임을 다시 마운트하는 일은 없다 |
| 만들다가 잡은 것 | 처음에는 진입마다 렌더 중에 lazy를 만들었다. 서스펜드한 채 **마운트 중**인 서브트리는 state를 보존하지 않으므로, import가 끝나 다시 렌더될 때마다 lazy가 새로 만들어져 요청이 반복됐고 Walk를 떠나지도 못했다(실패 주입 실행에서 관측, 커밋 전에 수정). 그래서 경계를 렌더 밖에 두고 진입 id로 고정했다 |
| 바뀌지 않은 것 | UI 배치 · 광산 계산 · 충돌체 전송 형태 · 진입 청크 구성(`entryChunk.test.ts` 4건 그대로) · 의존성 버전 |
| 번들(같은 빌드 설정) | 앱 청크 385,201 → 391,948 B(+6,747 B: 경계 · 안내 · 문구; gzip 119,079 → 121,134). Analysis 청크 91,777 → 91,976 B(완료 effect). 셸이 뜨기 전에 받는 JS 1,693,788 → 1,700,543 B. Walk 런타임 · 차트 · 4D 결과 청크는 그대로 |

수락(프로덕션 빌드 · 케이스마다 새 브라우저 컨텍스트 · 첫 탐색 **전에** 요청 가로채기 등록 · 청크 파일명은 빌드 출력에서 · 가로챔 발생을 단언 · 시간 지연만으로 통과를 판단하지 않음):

| 케이스 | 수정 전 `94572db` | 수정 후 |
|---|---|---|
| Analysis 청크 보류 — 작업공간 없이는 미완료 | **실패**: Analysis ✓ · Export ● | 통과: Analysis ● · Export ○, 응답을 풀어 화면이 뜬 뒤에만 ✓ |
| 보류 중 다른 단계(3D)로 이탈 뒤 응답 도착 | **실패**: 이미 ✓ | 통과: 늦은 응답이 아무것도 완료하지 않음 |
| 보류 중 미완성 광산으로 전환 후 복귀(대조군) | 통과 | 통과 |
| 보류 중 **다른 완성 광산**으로 전환 | **실패**: 새 광산이 Analysis ✓ · Export ● | 통과: 새 광산은 ● · ○, 그 광산의 작업공간을 본 뒤에만 ✓ |
| Analysis 청크 거부 | **실패**: 화면 전체 소실 · 페이지 오류 | 통과: 패널에 오류 · 셸 유지 · 4D 전환 가능 · 다시 시도로 표시 · ✓ |
| 4D 결과 청크 거부 | **실패**: 화면 전체 소실 · 페이지 오류 | 통과: 카드 자리에 오류 · 타임라인 조작 가능(마지막 날로 이동) · 다시 시도로 표시 |
| 공유 차트 청크 거부 | **실패**: 화면 전체 소실 · 페이지 오류 | 통과: 두 패널 각각 오류 · 다시 시도 후 둘 다 표시 |
| Walk 청크 거부(사전 로딩 + 진입), 3D에서 | **실패**: 안내 없음 · 재진입 요청 0건 · 복구 후에도 진입 불가 | 통과: 3D로 복귀 · 안내 · 진입마다 요청 1건 · 대기 중 0건 · 궤도 카메라 정상 · 다시 시도로 진입 후 3D로 복귀 |
| 같은 것, 4D 마지막 날에서 | **실패**: 위와 같음 | 통과: 4D로 복귀 · 타임라인 유지 · 다시 시도로 스냅샷 Walk 진입 후 4D로 복귀 |

이 가운데 6건(보류 1 · 거부 3 · Walk 2)은 필수 브라우저 e2e(`backend/tests/test_shell_e2e.py`)의 테스트가 되었다 — 같은 스택에서 이 트리의 프로덕션 번들을 빌드해 `vite preview`로 띄우고, 구워 둔 CUT_AND_FILL 데모를 완성 광산으로 쓴다. 그 6건을 수정 전 소스에 그대로 돌리면 6건 모두 실패한다. 단위 테스트: `walkthrough/lazyRuntime.test.ts`(6: 로더의 시도 · 실패 · 복구 계약), `components/ui/LazySection.test.tsx`(10: 로딩 · 실패 표시 한/영 · 렌더 오류 구분, 완료 위치와 `React.lazy` 호출 위치를 소스로 고정).

관측만 하고 바꾸지 않은 것: 4D에서 Walk를 나오면(정상 종료든 실패 복귀든) 타임라인 컨트롤이 다시 마운트되면서 첫째 날로 돌아간다 — 기존 동작이다. 그래서 4D에서 실패한 뒤에는 날짜를 다시 옮겨야 `워크스루 다시 시도`가 켜지고, 꺼져 있는 동안에는 Walk 버튼과 같은 사유를 툴팁으로 보여 준다. 실패한 동적 import를 브라우저가 페이지 수명 동안 기억하는 경우(이 측정의 Chromium은 다시 요청했다)와 배포가 바뀐 경우에는 다시 시도가 통하지 않으며, 그때의 출구가 수동 새로고침이다.

## 21. M1 + M2 — 재현 가능한 검증 환경 · 외부망 없이 동작하는 3D 라벨 (hardening/reproducible-build-offline-labels, base main `86f34ec`)

Park의 통합 개발 지시서(2026-12-27 KST): 한 브랜치 · 한 PR로 **"새 환경에서 같은 검증 의존성을 설치할 수 있고, 빌드된 앱이 외부 인터넷 없이 시작되며 라벨 로딩이 조작을 막지 않는다"**를 같은 최종 커밋에서 증명한다. `docs/consolidation-baseline.md` §12.4의 W13(M1) · W12(M2)이다. 광산 계산 · 시나리오 스키마 · 데모 · UI 배치 · 물리 · 가림 판정은 바꾸지 않았다. 폐쇄망은 "설치가 끝난 뒤 웹 앱과 내부 API만 연결된 운영 환경"을 뜻하며, 인터넷 없는 신규 설치용 패키지 저장소 · 휠 묶음 · 컨테이너 배포 체계는 범위 밖이다. 상세 기록: `docs/findings/m1m2-reproducible-offline.md`.

### 21.1 측정 — 고치기 전에 잰 것

측정 환경: Ubuntu 24.04.5 x86-64 · CPython 3.12.3(pip 24.0) · Node 22.23.5 / npm 10.9.9 · Chromium 158.0.8127.36 · uv 0.11.32.

M1:

| 항목 | 값 |
|---|---|
| Python 의존성 | `pyproject.toml`에 하한만 있다. 같은 트리의 두 CI 실행(2026-10-21 · 2026-12-22)이 30개 패키지를 다른 버전으로 설치했고 뒤의 것이 mypy 2.5.0에서 실패했다(§18) |
| `scripts/bin/backend` | `pyproject.toml` 해시만 본다 — 고정값만 바뀌면 재설치하지 않는다. pip를 무조건 올린다(CI와 다른 설치 도구). `pip check`가 없다. 실패한 설치 뒤에도 이전 성공 표시가 남는다 |
| `npm audit`(레지스트리 응답 정상, 종료 코드 1 = 권고 있음) | 전체 **16건**(critical 4 · high 3 · moderate 9), `--omit=dev` **1건**(critical: `cross-spawn` 7.0.6 ← `cross-env` 7.0.3 ← `@react-three/drei` 10.7.8) |

M2 — 변경 전 main `1d6818b`의 프로덕션 빌드, 기본 언어(한국어), 케이스마다 새 브라우저 컨텍스트, 분리한 데이터 경로, 첫 탐색 **전에** 다른 출처로 가는 요청을 모두 가로챘다. 기존 e2e는 글꼴 CDN 응답을 로컬 파일로 대신 답했기 때문에 아래 어느 것도 볼 수 없었다. 앱이 물어본 다른 호스트는 둘이다: `fonts.googleapis.com` / `fonts.gstatic.com`(UI 글꼴, `index.html`의 렌더 차단 스타일시트)과 `cdn.jsdelivr.net`(3D 라벨이 글꼴을 지정하지 않아 텍스트 렌더러가 묻는 글꼴 해석기 — 요청 3건).

| 다른 호스트의 응답 | 셸 표시 | Saved mines 클릭 | 카메라 드래그 | 광산 열기 | 페이지 오류 |
|---|---|---|---|---|---|
| 성공을 모의(기존 e2e 방식) | 0.51 s | 열림 168 ms / 닫힘 125 ms | 화면 바뀜 | 됨 | 없음 |
| 이 환경의 실제 망(CDN 거부 · Google 도달) | 0.60 s | **상태 안 바뀜** | **안 바뀜** | **안 됨** | `Failed to fetch` |
| 연결 중단 | 0.63 s | **상태 안 바뀜** | **안 바뀜** | **안 됨** | `Failed to fetch` |
| HTTP 500 | 0.57 s | **상태 안 바뀜** | **안 바뀜** | **안 됨** | `Internal Server Error` |
| 무응답(두 호스트 모두 보류) | **45 s 뒤에도 안 보임** | — | — | — | — |
| 글꼴 해석기만 무응답 | 0.47 s | **상태 안 바뀜** | **안 바뀜** | **안 됨** | 요청을 끊은 뒤: Saved mines는 81 ms에 답하지만 캔버스는 죽은 채 |

CDN의 진짜 성공 응답은 이 환경에서 관측할 수 없다(세션 망이 그 호스트를 거부한다). 그래서 "정상"은 모의 응답이고, 라벨 화면 전후 비교의 "전"도 그 모의 응답이다.

**확인한 원인**(설치된 소스에서 읽고, CDN 없이 재현): 텍스트 프리미티브는 글꼴이 준비될 때까지 서스펜드하고(`@react-three/drei`의 `suspend(() => preloadFont(…))`), 캔버스는 장면을 감싼 `Suspense`의 폴백에서 **캔버스 컴포넌트 자신이** 끝나지 않는 프라미스를 던진다(`@react-three/fiber`). 글꼴을 기다리는 라벨 하나가 캔버스가 놓인 DOM 트리를 서스펜드시키고, 캔버스 안의 오류도 같은 길로 밖에 던져진다. 라벨이 앱 **자신의** 글꼴 파일을 쓰게 한 뒤 그 파일을 보류 · 거부 · 손상시켜도 똑같이 멈췄다 — 원인은 CDN이 아니라 서스펜션이다. **확인하지 못한 것**: 열린 망에서 느린 CDN을 쓰는 사용자의 체감(여기서 측정 불가), 배포된 브라우저의 캐시가 문제를 가렸는지.

### 21.2 구현(규칙 231)

| 항목 | 내용 |
|---|---|
| M1 · 고정 파일 | `backend/constraints/verify-py312.txt` — 런타임 · dev · 전이 패키지 47개 고정(Linux에서 46개 설치; `colorama`는 Windows 전용). 생성: `uv pip compile pyproject.toml --extra dev --python-version 3.12 --universal --exclude-newer 2026-12-26T22:00:00Z -o constraints/verify-py312.txt`(uv 0.11.32). `pyproject.toml`은 그대로 — 지원 범위의 기준이다 |
| M1 · 설치 경로 | 게이트 근거를 만드는 모든 설치가 `python -m pip install -e ".[dev]" -c constraints/verify-py312.txt` + `python -m pip check`: 워크플로의 세 Python 작업(FAST · FULL backend · FULL e2e, pip 캐시 키에 두 파일 모두), `scripts/bin/backend`(두 파일 중 하나만 바뀌어도 재설치 · 설치 전에 성공 표시 제거 · 설치와 check가 모두 성공한 뒤에만 기록 · pip 무조건 업그레이드 제거 · `MINEGEN_UNPINNED=1`은 명시적 미검증 탈출구), README. 런타임 이미지(`backend/Dockerfile`)는 dev extra **없이** 같은 고정값으로 설치한다. 파일이 없으면 설치가 실패한다 — 하한으로 되돌아가지 않는다 |
| M1 · 테스트 | `backend/tests/test_verification_workflows.py` — 세 경로의 제약 적용 · 파일 존재 · 캐시 입력 · `pip check` · 스크립트의 성공 표시 순서 · Dockerfile. 음성 대조(한 작업에서 `-c` · `pip check` · 캐시 입력을 뺀 워크플로)는 실패한다 |
| M1 · npm | ① `npm audit fix`(`--force` 없음) — 잠금 파일만, 선언 범위 안: `cross-spawn` 7.0.6 → 7.1.2 · `vite` 6.4.3 → 6.4.6 · 린트/빌드 도구 → 3건 남음. ② `vitest` `^3.0.0` → `^4.1.12`(영향 범위 0.0.95–4.1.10 밖의 첫 버전; 3.x에는 수정 버전이 없다) + `tsconfig.app.json` types에 `node` → **0건 / 0건**. 잠금 파일을 지우고 다시 만들지 않았고 override도 없다. `docker-compose.yml`은 `npm install`을 유지한다 — `./frontend`가 호스트 마운트라 `npm ci`는 호스트의 `node_modules`를 먼저 지운다 |
| M2 · 한 경계 | `scene/labels/MineLabel3D.tsx`가 장면의 유일한 3D 텍스트다. 7개 레이어(좌표축 · 레벨/표고와 PORTAL · 원시/평활 램프 · 레벨 접근 · 선택 후보 · 수갱)가 원래의 위치 · 크기 · anchor · 색 그대로 이것을 쓴다 |
| M2 · 자체 호스팅 글꼴 | 라벨: DejaVu Sans 2.37 원본 TTF(`dejavu-fonts-ttf` 2.37.3, 757,076 B)를 **이름을 지정해** 쓴다 — 빌드가 해시 자산으로 내보낸다(개발 서버 `/node_modules/dejavu-fonts-ttf/ttf/DejaVuSans.ttf`, 빌드 `/assets/DejaVuSans-<hash>.ttf`). UI: `@fontsource/*`(IBM Plex Sans · Mono · Sans KR, Barlow Condensed — 같은 서체 · 같은 굵기)를 `main.tsx`에서 import, `index.html`에는 외부 URL이 없다. 고지문은 빌드에 실린다(`licenses/fonts-NOTICE.txt`): DejaVu는 Bitstream Vera/Arev 라이선스(원본 재배포 허용), IBM Plex · Barlow는 SIL OFL 1.1(번들 허용, 파일 무수정) |
| M2 · 미지원 문자 | 글꼴에 없는 문자가 든 문자열은 텍스트 렌더러에 가지 않는다(가면 CDN에 대체 글꼴을 묻는다). `labelFontCovers`가 로컬 텍스처 라벨로 보내고, 렌더러의 대체 글꼴 URL은 같은 출처의 막다른 경로다. 범위(`LABEL_FONT_RANGES`)의 모든 코드포인트를 테스트가 글꼴 파일의 문자표에서 확인한다 |
| M2 · 대기는 라벨 안에서 | 조판 형태는 라벨마다 자기 `Suspense` 안에 있고 대체 표시는 그 **밖**에 즉시 그려진다. 글꼴이 느리거나 · 없거나 · 손상돼도 그 라벨의 조판 형태만 잃는다. 기다리는 것이 없으므로 조정할 대기 상한도 없다 |
| M2 · 대체 표시 | 브라우저 2D 캔버스가 그린 문자열을 장면 **안의** 평면 텍스처로: 같은 위치 · anchor · 월드 크기 · 색, 깊이 검사 적용. 화면 오버레이가 아니고 숨기지도 않는다. 한글 등 라벨 글꼴에 없는 문자도 자체 호스팅 UI 서체(없으면 시스템 서체)로 그린다 |
| M2 · 다른 라이브러리 기본값 | `useGLTF`의 Draco 디코더 경로(공개 CDN)를 같은 출처의 막다른 경로로 지정(`scene/sameOriginAssets.ts`). 백엔드는 Draco GLB를 쓰지 않아 원래도 요청된 적이 없다 |
| M2 · e2e | CDN 성공 대체(`LOCAL_FONTS` · `FONT_CDN` · 라우트)를 제거했다. 모든 e2e 컨텍스트에 첫 탐색 전 `_ExternalGuard`: 테스트의 웹 · API 출처만 통과, 그 밖의 요청(페이지 · 워커 · 리다이렉트 · WebSocket · 서비스 워커)은 **차단하고 기록**하며 기록이 있으면 테스트가 실패한다. 음성 대조 테스트가 fetch · 이미지 · 스타일시트 · 워커의 fetch · WebSocket 각각의 감지를 증명한다. 브라우저 전체 offline 모드는 기준으로 쓰지 않는다(API도 끊긴다) |

증거를 모으다 찾아 커밋 전에 고친 것 두 가지(둘 다 개수가 아니라 **화면**을 봐서 드러났다):

| | 무엇이었나 | 지금 |
|---|---|---|
| 수갱 라벨의 ⌀ | 실제 수갱 라벨은 `${shaftId} · ${role} · ⌀${diameter} m`다. 첫 범위 목록은 지어낸 표본으로 만들어 U+2300이 없었고, 글꼴에 글리프가 **있는** 그 라벨이 영구히 대체 표시가 됐다(실제 장면: 조판 30 · 대체 1) | 범위 추가(U+2300–2311, 파일 문자표로 확인). 단위 테스트의 표본은 7개 레이어의 실제 템플릿마다 하나씩이고, 레이어 소스를 읽어 글꼴에 없는 비ASCII 문자가 있으면 실패한다 |
| 빈 대체 표시 | 대체 표시는 UI 서체가 라벨보다 늦게 도착하면 다른 폭으로 한 번 더 그려진다. 첫 구현은 **한** 캔버스의 크기를 바꾸고 텍스처를 다시 올렸는데, 렌더러는 텍스처 저장 공간을 첫 업로드 때 정하고 바꾸지 못한다. 라벨만 띄운 페이지(실제 `MineLabel3D`, 문자열 종류마다 한 줄, 개발 서버)에서 라벨 글꼴이 없을 때 10줄이 전부 빈 평면이었고(콘솔 `GL_INVALID_VALUE: glTexSubImage2D`), 뷰포트는 "대체 표시 10개"라고 보고했다 | 그릴 때마다 새 캔버스 · 새 텍스처, 교체된 텍스처는 해제(`labelRaster.ts`). 같은 페이지에서 10줄(라틴 · 기호 · 한글 · 한자) 모두 조판과 같은 자리 · 크기로 보인다. `labelRaster.test.ts`가 규칙을 고정한다. **앱 자체의 흐름에서는 첫 구현도 대체 표시를 올바르게 그렸다**(글꼴 보류 · 404 · 손상, 광산 있음, 굵기 500 UI 서체 전부 지연 — 최종 프레임이 제때 온 화면과 같았다). 그래서 앱 e2e로는 두 구현을 구분하지 못하며 구분한다고 주장하지 않는다. 프로덕션 번들 테스트는 콘솔의 GPU 거부 메시지를 페이지 오류로 취급한다 — 시끄러운 경우를 위한 그물일 뿐이다 |

### 21.3 수락표

| ID | 판정 | 근거 |
|---|---|---|
| M1-1 | 통과 | 빈 가상환경 A · B에 같은 입력으로 설치: 각 46개 패키지, 버전 차이 0줄, `pip check` 둘 다 성공, A의 버전 = 고정값(차이 0줄), 같은 설치 재실행 시 변화 없음. 비교에서 뺀 것: 프로젝트 자체(editable) · pip. 프런트엔드: 깨끗한 `npm ci` 전후 `package-lock.json` sha256 동일 |
| M1-2 | 통과 | 임시 복사본에서 `scripts/bin/backend`: 같은 입력 재실행 → 설치 없음 · 고정값 하나만 변경 → 재설치되고 그 패키지가 고정값을 따름 · 존재하지 않는 버전 → 종료 1 · 성공 표시 없음(두 번째 시도에도) · 파일 누락 → 종료 1과 파일명을 밝힌 메시지 · 복원 → 재설치. 워크플로 음성 대조 테스트 실패 확인 |
| M1-3 | 통과 | 전체 16 → **0**, `--omit=dev` 1 → **0**(같은 날 같은 레지스트리). 설치 그래프 · 실행 경로 · 번들을 구분: `cross-spawn` · `cross-env` · `vite` · `launch-editor` · `vitest` · `tinypool` · `@vitest/mocker` · `child_process` 어느 이름도 빌드된 JS에 없다. 남은 권고 없음 |
| M2-1 | 통과 | 개발 서버(가이드 워크플로 · 읽기 전용 데모, HMR 소켓 포함)와 프로덕션 번들(기본 한국어 시작 · 영어 시작), 각각 새 컨텍스트: 다른 출처 요청 **0건**. Saved mines를 눌러 열림 · 목록 · 닫힘 확인, 데모 진입, 라벨 조판, 카메라 응답, 자체 호스팅 UI 서체 로드 |
| M2-2 | 통과(전의 한계 명시) | 7개 레이어의 라벨이 모두 있는 실제 장면(레거시 접근 목표 · 원시/평활 램프 · 선택 후보 · 레벨 접근 · 수갱 중심선 · 좌표축 · PORTAL), 한국어 · 영어, 전후 같은 카메라: 위치 · 크기 · 색 동일, 변경 후 라벨 48개 · 31개 전부 조판(대체 0), 글리프 누락 없음(⊢ · ⌀ · 음수 표고 포함). "전"은 CDN 성공을 모의한 화면이다 — 실제 CDN 글꼴의 모양은 여기서 볼 수 없다. 문자 종류별 확인(식별자 혼동 `Il1 O0` · 기호 · 한글 · 한자/이모지)은 실제 `MineLabel3D`를 띄운 하니스 화면으로 했다 |
| M2-3 | 통과(대체 표시의 화면 확인은 하니스) | 앱 자신의 라벨 글꼴을 보류 · 404 · 손상: 요청이 그 경로에 실제로 도달(가로챔 단언), 라벨은 대체 표시로 집계, 셸 · 4D 전환 · 카메라 정상, 다른 출처 0건, 거부된 경우 요청 1건으로 끝. 대체 표시가 **실제로 보이는지**는 개수로는 알 수 없어 하니스 화면으로 확인했고(위 표), 그 규칙은 단위 테스트가 고정한다 |
| M2-4 | 통과 | 두 광산을 4회 왕복(라벨 3 ↔ 30 매번 동일), 언어 전환 후 30/0 유지, 워커 1 → 1, JS 힙(왕복 전 → 후, 3회) 110.1 → 117.7 · 110.0 → 117.7 · 166.3 → 123.6 MB — 변경 전 빌드는 109.3 → 122.7 · 163.4 → 134.1 · 109.7 → 120.7 MB로 같은 범위다. GPU 텍스처 수는 직접 세지 못했다(페이지에서 렌더러 통계를 읽을 수단이 없다). 보류된 글꼴 아래에서 광산을 바꾼 뒤 풀면 **화면에 있는 라벨만** 같은 수로 조판되고 이전 광산의 라벨은 돌아오지 않는다(e2e) |
| INT-1 | 통과 | 필수 e2e: Setup → Export · Levels reset(`test_baseline_setup_to_export_single_primary_and_reset`) · Cut & Fill 데모 읽기 전용 → Analysis → Export(`test_cut_fill_demo_opens_read_only_then_analysis_and_export`) · #62의 지연/거부 청크 6건. 정상 경로(외부 차단): 3D → Walk(준비 1.59 s, 6초 전진 CH 10 → 35 m) → 3D 복귀 · 4D 마지막 날 → Walk 스냅샷(2.76 s, CH 10 → 36 m) → 4D 복귀 · Analysis 차트 3개 · 읽기 전용 데모 진입. 저장된 파일 48개(사용자 광산 + 구운 데모)의 sha256 전후 동일 |
| INT-2 | 통과 | #61 · #62 보존 테스트 통과(`test_mesh_exactness.py` · `test_network_flow.py` · `entryChunk.test.ts` · `colliderTransport.test.ts`). 아래 "비용" 표 |
| INT-3 | 로컬 통과 · CI는 발행 후 확인 | 최종 커밋에서 로컬 FULL과 필수 e2e(결과는 PR 본문). 발행 뒤 그 합성 SHA의 FAST · FULL · Release Authority를 확인한다 |

비용(같은 장비 · 같은 Chromium · 프로덕션 빌드 · 같은 광산 · 새 컨텍스트; 변경 전 = `86f34ec`의 빌드에 CDN 성공을 모의, 변경 후 = 다른 출처 전부 차단; 번갈아 각 3회, 중앙값[범위]):

| 항목 | 변경 전 | 변경 후 |
|---|---|---|
| 앱 청크 | 391,953 B (gzip 120,944) | 394,322 B (gzip 121,990) |
| 셸이 뜨기 전에 받는 JS | 1,700,548 B | 1,702,925 B |
| 스타일시트 | 38,365 B + 다른 호스트 195,134 B | 219,989 B, 자기 출처 |
| 한국어 시작 화면의 UI 글꼴 | 25개 파일 397,184 B, 다른 호스트 | 30개 파일 441,188 B, 자기 출처 |
| 라벨 글꼴 | CDN에서(크기는 여기서 관측 불가) | 757,076 B, 자기 출처, 첫 라벨이 뜰 때 — 셸보다 먼저가 아니다 |
| Saved mines 응답(페이지 안에서 클릭 → 상태 변경 → 다음 프레임; 40회 × 3) | 빈 장면 23.6 [23.3–24.5] ms · 완성 광산 166.0 [161.7–169.7] ms | 빈 장면 24.2 [22.5–24.2] ms · 완성 광산 166.4 [166.4–174.7] ms |
| 광산 열기 | 2.96 [2.87–2.99] s | 3.06 [2.95–3.09] s |
| Walk 준비(3D에서, 첫 진입) | 1.57 [1.50–1.57] s | 1.56 [1.44–1.59] s |
| Walk 준비(4D 마지막 날) | 2.94 [2.75–3.13] s | 2.84 [2.62–2.96] s |
| Walk 런타임 · 차트 · Analysis · 4D 결과 청크 | 2,289,078 · 392,411 · 91,976 · 4,397 B | 크기 동일 — 차트 청크는 바이트 동일, 나머지는 import하는 청크의 해시 이름 · export 별칭만 다르다. `three` 청크는 export 하나가 늘어 1,257,566 → 1,257,574 B |

광산 열기의 3회 중앙값은 변경 후가 0.10 s 크고 범위는 일부만 겹친다. 한 페이지에서 번갈아 여닫으며 12회씩 다시 잰 값은 변경 전 3.21 [2.87–3.74] s · 변경 후 3.04 [2.52–3.57] s다. 관측만 하고 바꾸지 않은 것: 같은 페이지에서 Walk에 다시 들어가면 첫 진입보다 느리다 — 재진입 10회: 변경 전 3.62 [3.25–4.40] s · 변경 후 3.29 [2.83–3.99] s.

### 21.4 남은 것 · 롤백

- 라벨 글꼴은 원본 파일 전체(757 KB)다. 서브셋은 "수정된 글꼴"이라 라이선스상 이름을 바꿔야 한다 — 느린 내부 회선에서 문제가 되면 그때 다룬다. 응답 압축은 W17이다.
- 빌드 번들의 라이브러리 코드 안에 외부 URL 문자열 두 개가 남아 있다(텍스트 렌더러의 기본 글꼴 해석기 · Draco 기본 경로). 둘 다 요청되지 않는다: 모든 라벨이 글꼴을 지정하고 범위 안 문자만 넘기며 해석기 경로를 덮어쓰고, 디코더 경로도 덮어쓴다. 요청이 생기면 e2e가 실패한다.
- Docker 이미지 빌드는 실행하지 못했다(이 환경에 데몬이 없다). Dockerfile의 설치 줄은 빈 가상환경에서 그대로 실행했다: 30개 패키지 · dev 도구 0개 · 검증 환경과 버전 차이 0개.
- 다른 Python 마이너 · 플랫폼: 고정 파일에 마커가 있어 그대로 쓸 수 있지만 그 결과는 "검증된 조합"이 아니다(`docs/verification.md`). npm 10.9.9는 vitest 4로 가는 해석에서 충돌한다 — 잠금 파일은 npm 11.21.3으로 해석했고, CI가 쓰는 `npm ci`(npm 10)는 그 잠금 파일을 그대로 설치하며 바꾸지 않는다.
- e2e의 `stack` 픽스처가 끝난 뒤 Vite 개발 서버 프로세스가 남는 것은 이 변경 이전부터의 일이다(새 프로덕션 미리보기는 자기 프로세스 그룹을 정리한다). 범위 밖으로 두었다.
- **롤백**: 의존성은 `pyproject.toml` · 고정 파일 · 워크플로 · `package.json` · `package-lock.json`을 함께 바꾼 커밋을 되돌린다 — 하나의 호환 조합이다. 라벨은 `MineLabel3D`가 모든 라벨을 로컬 텍스처 경로로 그리게 하면 글꼴 파일 없이 동작한다(대체 표시는 완전한 렌더러다). 테스트에 CDN 성공 모의를 되살리거나 저장된 광산 · 실험 데이터를 지우는 것은 롤백이 아니다.

### 21.5 라운드 2 — 독립 검증 M1-F1: 고정 해제는 `MINEGEN_UNPINNED=1` 하나뿐 · 파일 누락 시 성공 표시 제거

PR #63 독립 검증(판정 ACCEPTED WITH MINOR FIX, 검토 head `91730dc`)의 M1-F1. `scripts/bin/backend`만 고쳤다 — M2 구현과 의존성 버전은 그대로다.

| | 검토 지적 | 고치기 전에 재현한 것(실제 스크립트를 실행하는 테스트) |
|---|---|---|
| 고정 해제 조건 | 스크립트가 변수가 **설정돼 있기만 하면** 고정을 풀었다(`[ -n "${MINEGEN_UNPINNED:-}" ]`) | `0` · `true` · `TRUE` · `yes` · `on` · `2` · `01` · `"1 "` · `" 1"` 아홉 값 모두 `-c` 없이 설치하고 성공 표시에 `unpinned`를 남겼다. "끄기"로 쓰는 `0`이 검증되지 않은 환경을 설치했다 |
| 파일 누락 | 제약 파일이 없으면 종료 1로 끝나지만 **이전 성공 표시는 남았다** | 성공 뒤 파일을 지우고 실행: 종료 1, 성공 표시는 그대로(두 모드 모두) |

구현: 고정을 푸는 값은 정확히 `1` 하나다. 미설정 · 빈 값 · `0`은 고정 설치이고, 그 밖의 값은 받아들이지 않으며 그 사실을 stderr에 밝히고 **고정값으로** 설치한다. 제약 파일이 없으면 어느 모드에서든 실패하고, 그 전에 성공 표시(와 옛 형식의 표시)를 지운다 — 입력을 더는 특정할 수 없는 환경은 파일이 돌아왔을 때 다시 설치된다.

테스트(`backend/tests/test_verification_workflows.py`, 16건 추가 → 이 모듈 36건): 실제 스크립트 파일을 임시 트리에 복사하고 `.venv`에 호출을 기록하는 대역 인터프리터를 둔 뒤 **스크립트를 실행**한다 — 모드 결정 · 해시 · 성공 표시 · 명령줄 · 종료 코드는 전부 스크립트 자신의 것이고 pip만 대역이다(네트워크 없음).

| 테스트 | 고치기 전 | 고친 뒤 |
|---|---|---|
| 고정 설치 1회, 입력이 바뀔 때만 다시 | 통과 | 통과 |
| `1`이 아닌 값 10가지는 고정을 풀지 않는다 | **9건 실패**(빈 값만 통과) | 10건 통과 |
| `1`은 고정을 풀고, 그렇게 말하며, 변수를 빼면 다시 고정 설치된다 | 통과 | 통과 |
| 파일 누락 → 실패 + 성공 표시 제거(고정 · 해제 모드) | **2건 실패** | 2건 통과 |
| 설치 실패 · `pip check` 실패 → 성공 표시 없음 | 통과 | 통과 |

실제 pip 설치로도 같은 순서를 확인했다(임시 복사본, CPython 3.12.3): `MINEGEN_UNPINNED=0` 첫 실행 → 고정 설치(ruff 0.17.8) · `true` → 설치 없음, "is not 1 — ignored" · 파일 누락 → 종료 1 · 표시 없음(해제 모드도 같음) · 복원 → 재설치 · `1` → 고정 없이 설치, 표시 `unpinned` · 변수 제거 → 고정 재설치.

## 22. E1 — 상향식 Cut & Fill의 채굴 구간과 충전 주기 분리 (engineering/e1-cut-fill-cycles, base main `399d074`)

Park의 E1 독립 PR 개발지시서(2026-12-27 KST). **핵심 수락 질문**: 물리적으로 같은 한 번의 충전 작업을 화면 표시와 물량 계산을 위해 더 잘게 나누면 준비와 대기 일수가 늘어나는가? 기존 일정(`PER_CUT_V1`)에서는 늘어난다 — 모든 구간이 자기 준비 · 충전 · 양생을 갖기 때문이다. 이 PR은 그 일정을 그대로 두고(기본값 · 출력 무변경), 한 패널의 한 리프트를 한 충전 주기로 묶는 일정(`PANEL_LIFT_V2`)을 **명시 선택**으로 추가한다. 새 주기에서는 답이 "아니오"다. 상세: `docs/findings/e1-cut-fill-cycles.md`, 계약: 규칙 232(규칙 196은 V1로 범위 한정).

### 22.1 변경 전 기준선

변경 전 코드(`f358068` = main `399d074`의 트리, 별도 고정 환경)로 두 내장 데모와 L · C1을 먼저 생성해 두고 읽기 전용으로만 사용했다. E1 트리에서 재생성한 두 데모는 17개 내용 해시가 모두 같고, 저장본의 파일 해시도 실행 전후로 같다. #54의 수치(Longhole 1,095.04일 · C&F 32,833.14일 · 3,360구간)를 재현했다.

### 22.2 구현(규칙 232)

| 항목 | 내용 |
|---|---|
| 입력 | `mining.methodParameters.fillCycle {mode: "PANEL_LIFT_V2", preparationDaysPerCycle, maxCycleStrikeM}` — 선택형, C&F 전용, 두 수치 필수 · 유한 · 양수, 기본값 없음. 누락 = `PER_CUT_V1`(V1 출력에 새 키 없음). `{mode: "PER_CUT_V1"}` 객체는 거부(기본값의 표현을 하나로 유지) |
| 주기 계획 | `mining/methods/fill_cycles.py` 순수 함수. `blockId + panelId + liftIndexInBlock`으로 묶고 접근 · 충전 분류 · 연속성 · 패널 범위 · cut↔backfill 1:1을 검사. `stopes.json.fillCyclePlan`으로 저장(V2만) |
| 길이 상한 | 실제 `max(uMax) − min(uMin)`을 선언값과 비교(공차 1e-6 m). 초과 시 패널 · 리프트 · 실제값 · 입력값과 함께 생산계획 FAILED. 자동 분할 · 상한 상향 · V1 복귀 없음. 안정성 판정값이 아님 |
| 일정 | 생산 작업 3N + 2G(V1은 5N). PREP는 첫 구간, CURE는 마지막 구간에 연결. 패널 직렬 · 패널 슬롯 · 블록 순서 선행조건을 주기 CURE로 표현 |
| 하나의 계약 | `mining/methods/fill_cycle_contract.py`가 계획에서 기대 작업 집합을 만들고 풀린 일정을 대조. 생성기 · 저장본 판독 · 분석 · MineExchange가 같은 검사를 사용. 생성기의 집계식은 `tasks_per_unit × units + tasks_per_cycle × cycles`(주기 없는 일정은 기존과 동일) |
| 타임라인 · 4D | `production.fillCycleMode` · `fillCycles[]`(`releaseDay = CURE.endDay`) · `metrics.fillCycleCount` — V2만. 구간은 자기 BACKFILL 종료에 BACKFILLED, 주기는 CURE 종료에 해제 |
| 교환 | MineExchange는 1.3.1 유지. V2 번들만 `manifest.extensions.cutFillFillCycles` 1.0.0을 선언(필드 추가만). AnyLogic 패키지는 그런 번들에서만 `data/fill_cycles.csv` 작성 |
| UI | 채광법 카드에서 ‘구간별 충전(기존)’ / ‘패널·리프트별 충전(연구용)’ 선택. V2 두 수치는 빈칸에서 시작하고 둘 다 유효해야 적용 가능. 생산 · 일정 · 분석 행과 4D 주기 현황 |
| 재현 | `scripts/e1_compare_cut_fill_cycles.py --output-dir "$OUT" --sensitivity` — D · L · C1 · C2 생성, 작업 목록만 읽는 독립 재검산, 임계경로 분해, OAT 민감도 |

### 22.3 기준 광산에서 잰 것

| | L (Longhole, 수갱 없음) | C1 (`PER_CUT_V1`) | C2 (`PANEL_LIFT_V2`, 준비 5일 · 상한 60 m) |
|---|---:|---:|---:|
| 생산 객체 | 204 stope | 3,360 구간 | 3,360 구간(동일 형상) |
| 충전 주기(시멘트) | — | 3,360 (440) | 840 (110) |
| 생산 작업 | 1,020 | 16,800 | 11,760 = 3 × 3,360 + 2 × 840 |
| 설계 채굴량 | 5,470,725 t | 6,436,147 t | 6,436,147 t |
| 최초 STOPING 시작 | 390.06일 | 394.83일 | 394.83일 |
| 최종 MUCKING 종료 | 1,068.88일 | 32,824.77일 | 14,235.67일 |
| 일정 종료 | 1,095.04일 | 32,833.14일 | 14,248.14일 |
| 임계경로: 준비 | 5 | 8,400 | 2,100 |
| 임계경로: 일반 대기 / 시멘트층 대기 | 7 / 0 | 10,220 / 6,160 | 2,555 / 1,540 |
| 임계경로: 개발 · 채굴 · 반출 · 충전 | 1,019.19 · 26.82 · 17.88 · 19.16 | 391.06 · 3,218.07 · 2,145.38 · 2,298.62 | C1과 동일 |
| 독립 재검산 최대 차이 | 0.0일 | 0.0일 | 0.0일 |

- C1 − C2 = 18,585.00일 = 준비 6,300 + 일반 대기 7,665 + 시멘트층 대기 4,620. 개발과 채굴 · 반출 · 충전 일수는 끝자리까지 같다.
- C1 임계경로의 고정 시간(준비 + 대기)은 24,780일(75.5 %)이다. 지시서의 20,160일은 모든 대기를 7일로 본 하한이며, 임계경로의 시멘트층 대기 220회(28일)를 반영하면 24,780일이 된다.
- 실제 형상에서 `cutLengthM`을 7.5 · 15 · 30 m로 바꾸면 C2는 주기 840개 · 종료 14,248.14일로 변하지 않고(최초 반출 시각만 396.42 / 398.02 / 401.21일), C1은 57,613.14 / 32,833.14 / 20,443.14일이 된다.
- C1 · C2의 물량과 물량 기반 비용은 같다. 차이는 고정 운영비 371,700,000 USD = 18,585일 × 20,000 USD/일이며 비할인 순현금흐름 차이의 전부다. 계획 NPV(데모 가정)는 −160.74 M → −134.19 M USD로 둘 다 음수다.
- 수갱은 Longhole 데모의 임계경로에 없다(수갱 유무와 무관하게 1,095.037728049466일).
- OAT 34건 · 검사 32건 모두 성립. 실험 전후 저장소 파일 해시 동일.

### 22.4 하지 않은 것 · 남은 판단

- 하향식, drift-and-fill, 전역 장비 배차, 지보 · 강도 설계, 원가 단가 재보정, 순위 · 추천, V2 기본 전환은 범위 밖이다.
- `PANEL_LIFT_V2`는 연구 시나리오다. 60 m 전폭 개방, 준비 5일, 대기 7 · 28일, 생산속도는 문헌이 보증하지 않는다. 동선 · 충전 중 탈출 · 충전 플랜트와 장비의 동시 가용성은 모델에 없다.
- 열린 결정: ① V1의 표현을 "필드 누락" 하나로 둘지 ② V2 번들을 확장 선언(1.3.1 유지)으로 둘지 버전을 분리할지 ③ 필수 브라우저 게이트에 시험 1건 추가 ④ 현장 보정(작업장 경계, 리프트별 재접근 일지, 채굴 · 반출 실적, 충전 일지와 재진입 기준, 작업조 · 장비 · 플랜트 동시 가용성).

### 22.5 PR #65 독립 검증 보완 — B1–B3 (fix/e1-cycle-integrity-and-verification, base main `92fe0c8`, 규칙 233)

독립 검증 결과는 "공정 모델 PASS · 데이터 무결성 수락 보류"였다. 정상 사용 중 저장본이 손상된 사례는 아니고, 손으로 고친 시험용 사본에서 재현한 세 건이다. 공정 모델 · 단가 · 기본값 · 앱이 쓰는 문서는 바꾸지 않았다(V1 · Longhole · Room & Pillar 문서에 키 추가 없음). 사용자 파일을 고치거나 자동 복구하지 않는다.

| 항목 | 수정 전(main `92fe0c8`에서 재현) | 수정 |
|---|---|---|
| **B1** 시나리오 ↔ 결과 | 시나리오 50 m · 저장 계획 51 m: 생산 · 일정 · 장면 · 분석 · 시계열 200, What-if 200(본문 FAILED). V2 시나리오에서 생산의 계획과 일정의 주기 표시가 모두 사라지면 V1처럼 서비스(작업은 여전히 1,176개) | 판독기 스냅샷이 `stopes.json`을 관찰할 때 `scenario.json` 바이트를 **같은 잠금 범위**에서 함께 잡는다(`ArtifactSnapshot.scenario_data`). 선언 모드 · 준비 일수 · 길이 상한 ↔ 저장 계획을 `fill_cycle_declaration_mismatch` 하나로 대조. 생산 단독 조회 포함 모든 읽기 409 `ARTIFACT_MALFORMED`, 장면은 `SCENE_ARTIFACT_INVALID`. 역방향(V1 시나리오 + 계획)도 거부. FAILED 생산계획 · 생성 전 · 레거시 · 정상 V1은 그대로 |
| **B2** 종료일 · 집계값 | `endDay`만 +10일: 분석 200, 종료일 1,539.685055(원래 1,529.685055), 고정 운영비 30,793,701.10(원래 30,593,701.10), 계획 NPV −25,033,707.84(원래 −24,900,033.74). `metrics.fillCycleCount`만 삭제: 모든 경로 200 | `scheduling/integrity.py`가 작업 목록만으로 `startDay` 0 · `endDay` = `metrics.endDay` = `max(tasks[].endDay)` · 작업 수 · 최초 STOPING을 다시 계산(모든 공법, 공법별 생략 규칙, 기존 일수 공차 abs 1e-9 · rel 1e-12). 일정과 종속 경로는 계산 전에 409, 생산 단독 조회는 200. V2는 정수 `fillCycleCount` 필수 |
| **B3** 재현 스크립트 | `--rows C2 --fill-prep-days -1`: NOT_APPLICABLE · 종료 코드 0. 모든 행에서 예외: 일정 0건인데 종료 코드 0 | 입력은 생성 전에 검증(종료 2). 저장된 생산 결과의 구조화된 코드 `FILL_CYCLE_STRIKE_LIMIT_EXCEEDED`만 적용 불가(종료 3, PASS 아님). 요청 행 누락 · 예상 밖 실패 · 검증한 일정 0건 · 요청한 민감도 누락은 종료 1. `run.json`에 `verdict` · `exitCode` · 사유 |

검토서 부록의 독립 점검(저장 상태 7개 × 경로 8개 = 기대 56개): main에서 불일치 26개 · 종료 1 → 수정 후 불일치 0개 · 종료 0. 기존 T5(계획 누락) 시험은 "더 이른 경계에서 먼저 막힌다"는 것을 메시지까지 고정하고, 뒤의 쌍 검사가 여전히 유효함과 복구 경로(생산 재생성 → 일정 재생성)를 함께 시험한다. 시험을 끄거나 200을 허용하지 않았다.


## 23. E2 — 공법별 생산능력 비교: 작업조 · 적재 · 충전 한도를 적용한 일정과 경제성 (engineering/e2-production-capacity, base main `bf2513e`)

Park의 E2 독립 PR 개발지시서(2026-12-28 KST). **첫 질문**: 같은 광체와 같은 작업 속도에서 동시에 준비 · 채광 · 적재 · 충전할 수 있는 작업 수를 같게 제한하면 공법별 마지막 적재일과 전체 종료일이 어떻게 달라지는가? 생산을 앞당기면 어느 단계에 미처리 물량이 쌓이는가? 기준 일정은 선후관계만 따르는 최조 시작 일정(규칙 82)이라 작업조나 설비 개념이 없다 — Longhole은 기준 광산에서 채광을 최대 11곳 동시에 하고, Cut & Fill은 자체 규칙으로 패널 2개, Room & Pillar는 한 줄이다. E2는 이 기준 일정과 계약(규칙 82 · 232 · 233)은 그대로 두고, **읽기 전용 비교**만 더했다(규칙 234). 용어는 검토 용어집(v3)을 따라 화면에서 '채광' · '적재'로 쓴다(지시서의 '채굴' · '반출').

### 23.1 구현

| 항목 | 위치 |
|---|---|
| 요청 | `POST /api/v1/scenarios/{id}/analysis/capacity` — `{policy: "FIFO_NONPREEMPTIVE_V1", limits: {preparation, stoping, mucking, backfill}}`. 모든 필드 필수, 1 ~ 1,000,000의 엄격한 정수(불리언 · 문자열 · 소수 · 0 · 음수 · 누락 · null · 추가 키 · 다른 정책은 422). 기본값과 '무제한' 값은 없다. 같은 경로의 `GET`은 한도를 적용할 대상(공법 · 충전 주기 · 작업 속도 · 기준 동시 작업 수 · 한도 범위)을 알려 준다 |
| 대기열 | `backend/src/minegen/analysis/capacity/queue.py` — 준비 시각은 선행 작업의 **한도 적용 후** 종료 시각, 순서는 `(readyDay, taskId)`, 단위는 `(availableDay, 번호)`가 가장 작은 것, 반개구간, 중단 · 분할 · 선점 없음. `PANEL_LIFT_V2` 한 주기의 충전은 단위 하나를 끊김 없이 쓰고 마지막 충전이 끝나면 돌려준다(양생 종료가 아님). 양생과 굴진 작업은 자원을 쓰지 않는다 |
| 독립 검산 | `verify.py` — 결과를 내보내기 전에 선후관계 + 단위 선행 작업으로 모든 구간을 다시 계산하고 한도 초과 · 중첩을 이벤트 순회로 본다. 실패하면 `NOT_AVAILABLE`(`CAPACITY_RESULT_INVALID`)이며 수치를 보이지 않는다. 한도 적용 전에는 기준 일정이 자기 선후관계의 최조 시작인지, 저장된 상태 경계가 작업 경계와 맞는지도 확인한다(아니면 409) |
| 경제성 | 기존 원장(`analysis/builder.economics_ledger`)에 `windows` 인자 하나를 더해 같은 작업 · 같은 물량을 두 시간 집합에서 계산. 인자가 없으면 결과는 예전과 같다 |
| 화면 | Analysis → Schedule → '생산능력 비교 / Production capacity' (`CapacityPanel.tsx`, 상태 기계 `capacityRun.ts`, 메모리 전용 `capacityStore.ts`) |
| 재현 | `scripts/e2_compare_capacity.py` — L · C1 · C2 · R, 자체 검산(시간 이벤트 시뮬레이션 포함), 종료 코드 0 PASS · 1 FAILED · 2 사용법 |

결과 형식 `CapacityPayload`는 요약이며 `TimelinePayload`가 아니다(작업 목록 · 상태 전이 · 해제일 없음). 저장하지 않고, 4D · MineExchange · AnyLogic · 기존 분석 응답에 섞이지 않는다. 새 의존성은 없다.

### 23.2 기준 광산에서 잰 것

`python scripts/e2_compare_capacity.py --output-dir "$OUT"` (BASELINE · seed 1 · 단층 1 · 수갱 없음, 4행 × 13사례 = 52사례, 검사 1,058개 모두 성립, 판정 PASS · 종료 0, 커밋 `bb2de55`의 깨끗한 트리에서 516.0 s).

| 한도(준비 / 채광 / 적재 / 충전) | L 종료일 | C1 종료일 | C2 종료일 | R 종료일 |
|---|---:|---:|---:|---:|
| 기준(한도 없음) | 1,095.037728 | 32,833.139528 | 14,248.139528 | 41,316.272964 |
| 1 / 1 / 1 / 1 | 5,904.818045 | 32,836.906205 | 14,941.601455 | 41,316.272964 |
| 2 / 2 / 2 / 1 | 4,349.415813 | 32,833.274434 | 14,252.379120 | 41,316.272964 |
| 2 / 2 / 2 / 2 | 3,175.222176 | 32,833.139528 | 14,248.139528 | 41,316.272964 |
| 4 / 4 / 4 / 4 | 1,814.540903 | 32,833.139528 | 14,248.139528 | 41,316.272964 |

- 지시서 사전 계산 12개 값(L · C1 · C2)과 모두 10⁻⁶일 이내로 일치(최대 차이 4.4 × 10⁻⁷일). 기준 동시 작업 수도 일치: L 4 / 11 / 8 / 9, C1 · C2 2 / 2 / 2 / 2. R은 1 / 1 / 1 / 0.
- **L, 충전 한도 1 → 2**: 마지막 적재는 둘 다 3,149.066976일. 종료는 4,349.42 → 3,175.22일(1,174.19일 단축), 최대 미충전 채굴장 63 → 2개, 최대 미충전 체적 596,674 → 16,272 m³. 2 / 2 / 2 / 1에서는 충전 204건 중 203건이 대기하고 종료를 결정한 경로가 충전 단위를 203번 뒤따른다. 63곳을 열어 두는 일정의 현장 적합성은 판단하지 않았다.
- **L, 채광만 2 → 4**(2 / 4 / 2 / 2): 종료 3,175.22 → 2,401.35일로 줄지만 적체가 뒤로 옮겨 간다 — 미충전 2 → 16개, 16,272 → 145,250 m³, 적재 202건 · 충전 202건 대기. 적재 · 충전 · 준비만 4로 늘리면 아무것도 바뀌지 않는다(채광이 병목).
- **C&F**: 자체 규칙으로 패널 2개를 동시에 가동하므로 한도 2는 기준 일정과 같다. 1 / 1 / 1 / 1에서 C1은 +3.77일(준비 1건이 한 번 대기), C2는 +693.46일(채광 1,681건 · 충전 주기 420건 대기). C1은 컷마다 준비 → 채광 → 적재 → 충전 → 양생을 끝내므로 두 패널이 한 번 어긋나면 다시 겹치지 않고, C2는 한 주기 안에서 컷의 채광 · 적재가 연달아 이어져 두 패널이 채광 단위를 계속 다툰다.
- **R&P**: 공법 계약상 한 줄이고 충전이 없다. 모든 한도에서 기준 일정 그대로이며 충전 한도는 '적용 대상 없음'으로 표시한다. 가상 충전 작업을 만들지 않는다.
- **한도를 늘렸는데 늦어지는 경우**: C2는 1 / 1 / 1 / 1에서 14,941.60일, 2 / 1 / 2 / 2에서 15,053.34일(111.74일 늦음). 선착순 대기열은 한도에 대해 단조롭지 않다. 5개 작업의 손계산 사례를 시험에 고정했다. 어떤 결과도 최적안이나 추천으로 제시하지 않는다.
- **경제성**: 물량 기반 비용 · 굴진비 · 자본비 · 수익은 양쪽이 같고, 고정 운영비 차이 = 늘어난 일수 × 20,000/일, 할인 전 순현금흐름 차이는 그 반대 부호. L 2 / 2 / 2 / 1의 계획 NPV는 170.96 M → 81.45 M. C1 2 / 2 / 2 / 1은 +8 — 남은 현금흐름이 음수인 광산은 늦출수록 NPV가 조금 오른다는 산술일 뿐이다. 작업조 · 장비 추가 비용은 모델에 없다.
- **시간 · 크기**(2 / 2 / 2 / 1, 3회 중앙값, 커밋 `bb2de55`의 한 번 실행): L 0.11 s · 9.6 kB · 18.4 MB, C1 1.15 s · 34.7 kB · 140 MB, C2 1.90 s · 19.2 kB · 135 MB, R 1.65 s · 37.8 kB · 183 MB(최대 Python 할당량). 초와 MB는 실행마다 달라지고 작업 수 · 응답 크기 · 검사 수는 달라지지 않는다. 승인된 성능 목표가 없어 합격 기준으로 쓰지 않았다.

상세: `docs/findings/e2-production-capacity.md`.

### 23.3 검증

- 대기열 손계산 E2-01 ~ E2-04, 입력 순서 무관, 동률, 긴 작업, 빈 자원군, 큰 한도(할당 없음), 독립 검산기의 변조 탐지: `test_capacity_queue.py`.
- 손으로 계산한 광산(채굴장 2개)의 시점 · 자원 사용 · 지배 경로 · 적체 · 버킷별 NPV, 요청 검증, 패키지 경계(계산 코어에 FastAPI · 파일 I/O 없음, 서비스 · 라우터만 가져다 씀): `test_capacity_builder.py`. 프런트엔드 시험이 쓰는 `capacity.fixture.json`은 이 광산의 실제 API 응답이며 백엔드 시험이 같음을 고정한다.
- 실제 4개 공법 스택(Longhole · C&F V1 · V2 · R&P): 기준 동시 작업 수 이상의 한도는 모든 작업 시각 · 상태 경계 · 해제일 · 비용이 그대로, 한도가 걸릴 때 수직 게이트 · 패널 상한 · 양쪽 접근 · 직렬 순서 유지, 굴진 작업 이동 0건 · 기준보다 이른 작업 0건 · 단위 중첩 0건, 별도의 시간 이벤트 시뮬레이션과 순서 일치, 422 · 409 · 읽기 도중 변경, 파일 해시 · 다른 읽기 경로 · 재시작 후 동일: `test_capacity_api.py`.
- 재현 스크립트: 자체 검산 함수와 판정 규칙(`test_e2_compare_script.py`), 소형 광산에서 실제 명령줄 실행(`test_e2_compare_cli.py`).
- 화면: `CapacityPanel.test.tsx` · `capacityRun.test.ts`, 브라우저 시험 `test_production_capacity_is_compared_in_the_browser_and_changes_nothing`(한 · 영, 읽기 전용 데모, 늦게 온 응답, 원본 해시).

### 23.4 하지 않은 것 · 남은 판단

- 장비 경로 · 이동 · 교대 · 고장 · 가동률, 작업 간 장비 공유 · 전환, 플랜트 유량 분배, 미충전 체적 임계값에 따른 채광 중단, 개방 작업장 수 · 공간 간섭 · 안정성, 작업조 · 장비 추가 비용, 최적 대수 · 자동 순위는 범위 밖이다.
- 열린 결정: ① 읽기 전용 데모에서도 비교할 수 있도록 데모 보호의 '읽기 전용 POST' 목록에 `analysis/capacity`를 추가했다(What-if와 같은 취급). 보호 규칙 자체는 그대로다 ② 미충전 적체가 중요하면 실제 개방 작업장 수와 노출 허용 기간 자료가 필요하다 ③ 한도 적용 일정의 4D 재생 · AnyLogic 연동은 별도 계약 ④ 필수 브라우저 게이트에 시험 1건이 추가됐다.

### 23.5 PR #67 독립 검증 B1 — 기준 일정을 다시 읽은 뒤 이전 결과가 현재값으로 남던 문제

독립 검증(2026-12-28)의 판정은 머지 보류 · 수정 1건이다. 계산과 원본 보존은 통과했고(독립 참조표 150개 값 일치, 스크립트 1,058 / 1,058), 계산 엔진과 아키텍처는 바꾸지 않았다.

- **증상**: 같은 시나리오 ID의 광산이 다른 창에서 다시 생성되면 이 화면의 장면 · 경제 가정은 그대로라 조회 키와 비교의 식별자가 바뀌지 않는다. Schedule 탭으로 돌아오며 기준 일정을 다시 읽으면 새 기준(B) 아래에 이전 기준(A)의 비교표가 `CURRENT`로 남았다. 응답이 늦게 도착하는 경우에도 같았다 — 요청을 보낸 컴포넌트가 사라지면서 그 컴포넌트의 참조(`onScreen`)는 새로 그려진 기준을 볼 수 없었다.
- **원인**: 응답을 채택하는 순간에만 원본을 비교했고(그것도 한 컴포넌트의 참조로), 그 뒤의 최신성은 한도 일치 여부만 봤다.
- **수정**(`capacityRun.ts` · `CapacityPanel.tsx`, 프런트엔드 한정): 화면에 있는 기준의 원본 5개(`scenarioRevision` · `networkRevision` · `productionRevision` · `timelineRevision` · `economicsRevision`)를 저장소의 실행 상태에 넣었다. 요청은 시작할 때 그 원본을 기록하고, 다시 읽은 기준의 원본이 다르면 완료된 결과와 진행 중 요청을 모두 버린다(`BASELINE` 이벤트). 상태는 렌더에서 바로 계산하므로(`capacityRunOnScreen`) 새 기준을 그리는 그 렌더에 이전 결과가 없다. 그리는 쪽에도 같은 검사를 뒀다(`resultUnder`, 그리고 `CapacityBody`는 기준과 원본이 다른 결과를 그리지 않는다). 원본이 다른 결과는 '입력이 바뀜(STALE)'으로 표시하지 않고 아예 그리지 않으며, 새 비교는 사용자가 직접 실행한다. 입력값은 남고, 버렸다는 사실을 한 줄로 알린다.
- **유지한 동작**: 같은 원본으로 탭을 오가면 결과가 그대로 `CURRENT`, 한도만 바꾸면 `STALE`, 다른 광산을 열면 입력까지 비운다.
- **회귀시험**: 브라우저 시험 `test_a_capacity_comparison_never_outlives_the_baseline_it_was_computed_from` — 실제 API에서 같은 ID의 광산을 Longhole(A) → Cut & Fill(B) → 채광 속도 1/4인 Longhole(A2)로 다시 생성하고, 탭 이탈 · 복귀(실제 언마운트 · 마운트 · 재조회)로 세 순서를 밟는다. 서버가 B에서 계산한 응답을 붙잡아 두었다가 A2가 그려진 뒤 풀어 준다. 모든 DOM 변경과 애니메이션 프레임에서 '기준 정보의 종료일'과 '비교표의 기준 종료일'을 읽어, 서로 다른 조합이 한 번도 없었음을 확인한다. 수정 전 코드에서는 같은 시험이 실패한다(B 아래 489.3 d 표가 `CURRENT`, A2 아래 3,293.7 d 표가 `CURRENT`). 단위 시험: `capacityRun.test.ts`(원본 5개 각각), `CapacityPanel.test.tsx`.
- 기존 표시 시험 2건(경제 가정 없음 · 거부된 비교)은 기준과 결과의 원본이 서로 다른 입력을 쓰고 있었다. 입력을 '그 결과를 계산한 기준'으로 맞췄고 단언은 그대로다.

## 24. A1+A2 — 모듈 경계 검증과 고정 입력 기반 공용 평가 (architecture/a1-a2-evaluation-boundaries, base main `60c47e3`)

Park의 A1+A2 통합 개발 지시서(2026-12-28 KST, 독립 PR 1개). **목표**: 기존 main의 의존 방향과 원본 쓰기 경로를 먼저 검사로 고정하고, 그 경계 안에서 What-if와 민감도 분석이 같은 고정 입력으로 계산하게 한다. 광산을 한 번 캡처한 뒤 기준안과 굴진속도 1.2배를 원본 재조회 없이 평가할 수 있어야 하고, 기존 API의 수치 · 오류 · 표시 · 동시 변경 감지는 그대로여야 한다. 기준 커밋은 E2(#67)와 그 독립 검증 보완 B1이 모두 들어간 main `60c47e3`이며, 그 커밋의 main CI(FULL frontend · FULL e2e · FULL backend · Release Authority)가 모두 통과한 것을 확인하고 시작했다. 규칙 235(A1) · 236(A2).

### 24.1 순서와 커밋

| 순서 | 내용 | 커밋 |
|---|---|---|
| 0 | 변경 전 main에서 응답 · 파일 상태 · 시간 · 메모리 수집 (`scripts/a2_api_baseline.py collect`, 깨끗한 `60c47e3`) | — (저장소 밖 보관) |
| 1 · A1 | 양 언어 검사기 · 정책 · 문서 · 무변경 시험. **제품 소스 변경 0건** | `ca07613` |
| 2–3 · A2 | 쓰기 없는 결합 읽기, 캡처, 고정 입력, 공용 평가 진입점, 기존 단건 · 민감도 연결, 시험 | `bfa3eab` |
| 4 | 같은 검사기로 최종 코드 재검사, 응답 전후 대조, 성능, E2 회귀, 이 절 | `68c9ed8` (문서만) |
| 4′ | 최종 게이트 1차 실행에서 FAST가 잡은 것 1건: 기존 원본 읽기 검사(`test_no_raw_artifact_reads.py`)의 명시적 허용 목록에 `ScenarioStore.read_bound`를 사유와 함께 등록 | `ef6bbaf` (시험 1개 파일 + 문서) |
| 4″ | PR을 열기 전, 결론을 알려 주지 않은 별도 읽기(독립 검토)에서 확인된 새 표면의 결함 수정 — 아래 | `909a628` |
| 5 · R1 | PR #68 독립 검토(판정 HOLD) 보완 — 입력과 출처 기록이 서로 다른 스냅샷 거부 (§24.8) | `22aa814` |
| 6 · R2 + R4 | 백엔드 검사기 — 별칭 · 파일 교체 해석, 공개 이름은 `__all__` 하나 (§24.8). 제품 소스 변경 0건 | `a683809` |
| 7 · R3 | 프런트엔드 검사기 — FE-02를 구문 트리로 (§24.8). 제품 소스 변경 0건 | `5325af7` |
| 8 | 위 보완의 문서 | 이 커밋 (문서만) |

`68c9ed8`에서 돌린 FAST는 2,171건 통과 · 1건 실패였다. 실패한 것은 새 시험이 아니라 기존 격리 시험이다: 저장소 전체에서 파일을 직접 읽는 함수는 이름으로 등록된 것만 허용되는데(종전 `scenario_service.py`는 `get` 하나), A2가 더한 `read_bound`가 `scenario.json`을 읽으면서 등록되지 않았다. `read_bound`는 `get`과 같은 문서를 같은 소유자가 읽는 것이고 `derived/` 아래는 읽지 않으므로(파생물은 종전대로 `ArtifactReader`만 읽는다) 그 목록에 이름 하나를 사유와 함께 더했다. 검사 자체와 다른 항목은 그대로다. `bfa3eab` 단독으로는 이 시험 1건이 실패한다는 점을 기록해 둔다.

`ef6bbaf`에서 게이트를 다시 돌리는 동안 A2 제품 코드 4개 파일을 선입견 없이 한 번 더 읽게 했다(부모와의 제어 흐름 비교, 경쟁, 공유 상태, 인자 변경 여부). 실시간 경로의 동작 변화 · 캡처의 쓰기 · 넘긴 객체의 참조 누수 · 공유 입력의 변경은 발견되지 않았고, 새로 만든 표면에서 다음이 확인되어 고쳤다(각각 시험 추가).

| 확인된 것 | 고친 것 |
|---|---|
| LEGACY 램프에서 `content_id()`가 내용만의 값이 아니었다 — 유효 램프 계약이 램프 문서에 붙이는 `sourceRevision`(그 파일의 stat 리비전)이 해시에 들어가, 같은 바이트를 다시 쓰면 식별값이 달라졌다 | 그 키 하나를 해시에서 제외(출처는 `provenance`가 기록한다). 실제 LEGACY 광산에서 같은 바이트를 다시 쓴 뒤 캡처하면 출처는 다르고 식별값과 결과는 같다 |
| `read_bound`가 `scenario.json` 자리에 디렉터리가 있으면 `IsADirectoryError`를 냈다(`get`은 `ScenarioNotFoundError`). 또 존재하지 않는 ID에도 잠금 객체를 먼저 만들었다 | 잠금 전에 `is_file()`로 판정(`get`과 같은 답, 모르는 ID에 잠금을 남기지 않음) |
| 구버전 **데모**의 거부 문구가 '응용 프로그램으로 한 번 열라'였다 — 데모는 누구도 그 자리에서 마이그레이션하지 않는다 | 데모이면 '데모를 다시 굽는다'로 안내(`demo` 속성). 신버전 문서에 대한 설명도 저장 광산 · 데모를 구분해 고쳤다 |
| `EvaluationSnapshot`을 pickle하면 잠금 객체 오류가 났다 | 직렬화하지 않는 객체임을 명시한 `TypeError`(보관하려면 `inputs()` · `provenance`를 저장) |
| `content_id()`가 비유한 리터럴이 든 외부 문서에서 `ValueError`를 낼 수 있었다 | 식별값은 항상 계산된다(토큰으로 기록) |
| 결과의 `factors`가 항상 9개 필드를 '명시됨'으로 표시했다(응답 JSON은 동일, 프로세스 안의 호출자만 구분 가능) | 요청이 명시한 필드만 다시 검증해 종전과 같은 표시 유지 |
| `provenance.files`에 list를 넘기면 그 list를 공유했다 | 생성 시 tuple로 고정 |

아래 측정값은 `bfa3eab`의 제품 코드에서 잰 것이다. 그 뒤의 제품 코드 변경은 위 표뿐이며 실시간 요청이 지나는 계산은 같다(`read_bound`는 독립 캡처만 쓴다). 최종 커밋에서 같은 명령으로 다시 수집 · 대조한 결과는 PR 본문에 적는다.

예외 목록은 A2 코드를 쓰기 전에 `ca07613`에서 확정했다. A2 제품 코드는 그 정책을 한 줄도 바꾸지 않은 상태에서 문제 0건으로 통과했고, 그 뒤 정책에 더한 것은 `analysis/evaluation.py`를 평가 경계에 넣는 한 줄과 공개 평가 진입점으로 지정하는 한 줄뿐이다. 예외 · 순환 · 쓰기 권한 목록은 그대로다.

### 24.2 A1 — 무엇을 검사하는가

상세는 `docs/architecture/module-boundaries.md`. 검사기는 시험 전용이며(`ast` + NetworkX, TypeScript 컴파일러 API — 새 의존성 없음) 제품을 실행하지 않고 소스만 읽는다. 같은 함수가 임의의 루트를 검사하므로, 위반 주입 시험은 실제 트리가 통과하는 바로 그 검사기를 통해 실패한다.

| 항목 | 백엔드 `backend/src/minegen` | 프런트엔드 `frontend/src` |
|---|---:|---:|
| 제품 소스 파일 (기준 → 최종) | 217 → 218 | 218 → 218 |
| 제품 그래프 밖(시험 · fixture · 검사 도우미) | — | 110 |
| 소유자 | 25 (+ 예약 2) | 13 (+ 예약 1) |
| 내부 참조(파일 쌍) | 921 → 929 | 821 |
| … 즉시 / 지연 전용 / 타입 전용 | 903 → 911 / 8 / 8 | 648 / 3 / 170 |
| 해석 불가 | 0 | 0 |
| import 시점 순환 | 0 | 0 |
| 지연 참조를 거치는 순환 | 4 (기록) | 0 |
| 규칙 위반 = 예외 | 심벌 18개, 파일 쌍 6개 = 예외 6건 | 8건 = 예외 8건 |
| 쓰기 · 삭제에 도달하는 함수 | 80 (21개 파일, 그중 조건부 2) | — |
| 평가 경계(EV-01) | 4개 모듈 · 도달 함수 136개(23개 파일) → 5개 · 158개(24개 파일), 발견 0건 | — |

- **방향 규칙** BE-01 ~ BE-05, FE-00 ~ FE-03. 즉시 · 지연 import 모두에 적용하고 재수출을 따라간다. 타입 전용 참조는 보고만 한다.
- **예외**는 `규칙 + 출발 + 도착 + 종류`에 심벌까지 좁힌 한 건이며 사유 · 기준 커밋 · 해소 조건을 갖는다. 폴더 면제 · 총량 한도 · CI 중 재생성은 없다. 쓰이지 않게 된 예외, 사라진 순환, 더는 쓰지 않는 쓰기 함수는 목록에서 지울 때까지 실패한다.
- **쓰기 권한**: `publish_text / publish_bytes / publish_npz`, `unlink`, `rmdir`, `rmtree`에 해석 가능한 호출로 도달하는 함수 80개를 `파일::함수`로 고정했다. 조회 중 마이그레이션(`ScenarioStore.get`)과 장면 조회 중 구형 산출물 정리(`WorldService._migrate_legacy_artifacts`)는 **조건부 쓰기**로 기록했다 — 조회라는 이름이 무변경을 보장하지 않는다는 사실 그대로. 분석 · What-if · 민감도 · 생산능력 · 시계열 · 레이아웃 비교의 서비스 함수와 라우트는 80개에 없다.
- **평가 경계 EV-01**(지시서의 '통합 시 추가 규칙'): 계산 모듈은 서비스 · API · 저장소 · 아티팩트 리더 · `analysis/economics.py`의 저장 함수 3개를 import하지도, 해석 가능한 호출로 도달하지도 않고, 파일 시스템 호출도 하지 않는다. 예외 장치가 없다. `production_rate` 사용은 통과, 같은 함수가 `write_economics`를 부르면 호출 사슬과 함께 실패.
- **정적 검사가 따라가지 못하는 것**(클래스가 선언되지 않은 객체를 통한 호출)은 주장하지 않고, 파일 자체로 확인한다(A1-09): 실제 광산에서 분석 · 시계열 · What-if · 민감도 · 생산능력 · 레이아웃 비교 요청의 성공과 거부(422 · 404 · 409 · NOT_AVAILABLE · NOT_CONFIGURED) 뒤 파일 목록 · 크기 · SHA-256 · 수정 시각 · 리비전이 모두 같고, `os` 수준에서 센 쓰기 호출이 0건이다. 구버전 문서의 조회 중 마이그레이션은 별도 사본에서 실행해 현재 동작을 기록했다(문서 1회 게시, 배열과 파생물 전부 삭제, 경제 가정 파일은 유지).

### 24.3 A2 — 구현

| 내부 계약 | 위치 | 동작 |
|---|---|---|
| `AnalysisService.capture_evaluation(scenario_id, expected_scenario_revision=None) → EvaluationSnapshot` | `services/analysis_service.py` | 기존 읽기 범위(`SENSITIVITY_ARTIFACTS`, 결합된 리비전에서 `ArtifactReader.snapshot` 1회, 유효 램프 판정과 짝 검증, 레벨 · 레벨 진입갱도 · 수갱, 경제 가정)를 읽고 검증해 고정한다. **쓰지 않는다.** 넘기기 직전에 관찰한 파일 전체를 다시 관찰해 비교한다 |
| `ScenarioStore.read_bound(scenario_id) → (Scenario, revision)` | `services/scenario_service.py` | 저장소 잠금 안에서 stat → 바이트 읽기 → stat. 버전 판별에 쓴 바로 그 바이트와 리비전을 묶는다. 구버전은 **쓰기 전에** `ScenarioUpgradeRequiredError`(내부 사유 `SCENARIO_UPGRADE_REQUIRED`, 라우트 · 오류 목록 추가 없음), 신버전은 기존 `UnsupportedSchemaVersionError` |
| `evaluate_case(snapshot, factors) → WhatIfOutcome` · `evaluate_sensitivity(snapshot, perturbations_pct=None) → SensitivityPayload` | `analysis/evaluation.py` (공개 평가 진입점) | 스냅샷과 배수만으로 계산. 계산식은 기존 `sensitivity.evaluate_what_if` · `build_sensitivity` 그대로이며 복사하지 않았다 |
| `AnalysisService.what_if` · `sensitivity` | 같은 서비스 | 캡처 → 위 두 함수 → 같은 범위의 원본 재관찰 → 기존 응답 또는 409 `READ_SNAPSHOT_CHANGED` |

- **격리**: 캡처는 자신이 읽은 바이트에서 파싱한 객체를 스냅샷에 넘기고 참조를 남기지 않는다(`adopting`). 호출자가 계속 들고 있는 객체로 만들 때는 생성자가 깊은 복사를 한다. 스냅샷은 변경 가능한 자기 자료를 내주지 않고(`provenance` 불변, `sources`는 읽을 때마다 새 객체, `inputs()`는 깊은 복사) 속성 대입이 거부된다. 배수는 평가마다 새 객체로 재검증하고 결과는 매번 새로 만든다.
- **변경 감지 범위**: 시나리오 문서 · 배열 · world 게시 기록 · 읽기 범위의 파생 파일 각각의 존재와 리비전 · 경제 **파일** 리비전. 응답에 보이는 다섯 리비전만 비교하지 않는다. 같은 내용을 다시 게시해 파일 리비전만 바뀐 경우도 변경이다.
- **55개 사본을 만들지 않는다**: 기준안과 54개 케이스가 같은 입력과 같은 '검증된 기준'(`VerifiedBase`)을 읽는다. 종전에는 케이스마다 반복하던 일관성 검증(`verify_network` · `verify_production` · `verify_fill_cycle_declaration` · `verify_timeline`)을 입력 한 벌당 한 번으로 줄였다. 일정 배수 케이스만 메모리 일정을 하나 만들고 끝나면 버린다.
- **내용 식별값** `content_id()`: 계산이 실제로 읽는 내용과 부재 상태의 SHA-256(키 정렬, 목록 순서 유지, 리비전 · 경로 · 시각 제외). 처음 요청할 때 계산하며 어떤 응답에도 넣지 않았다.
- 전역 캐시, 새 영속 형식, 실험 ID, 새 HTTP API, 새 응답 필드, 새 의존성은 없다. E2 생산능력 비교의 읽기 범위와 결과 모델은 손대지 않았다.

### 24.4 기준 광산에서 잰 것

기준 광산은 E2 재현 스크립트의 저장소(L · C1 · C2 · R, 데모 경제 설정). 같은 스크립트(`scripts/a2_api_baseline.py`, sha256 `0f28b6b5…`)를 부모와 A2 커밋에서 그대로 실행했고, 요청은 수정 시각까지 보존한 사본에서 수행했다.

**응답 대조 (부모 `60c47e3` ↔ `bfa3eab`, 두 실행 모두 깨끗한 트리)** — `compare` 판정 **EQUAL**(종료 코드 0): 단건 What-if 20건(4행 × BASE · D120 · M120 · MIX · DR120), 기본 민감도 4건(216개 케이스), 추가 9건(경제 설정 없음 · 일정 없음 · 경제 파일 손상 · 입력 검증: 200 · 200 · 200 · 200 · 409 · 409 · 422 · 422 · 200), OpenAPI 문서(sha256 `52dcbfe2…` 동일), 원본 파일 84개의 요청 전후 상태. 값 · 상태 · 사유 · 순서 · 개수 · null · 출처 리비전을 모두 정확히 비교했다(허용오차 없음). 지시서 동봉 JSON과의 `reference` 대조도 기록된 30개 응답 전부 EQUAL(다른 장비의 stat 리비전만 제외, 수치는 상대 1e-9 · 절대 1e-6).

| 행 | 요청 | 최초 생산일 | 전체 종료일 | 계획 NPV (USD) | 계획 IRR |
|---|---|---:|---:|---:|---|
| L | BASE | 390.059566 | 1,095.037728 | 170,961,788.14 | NOT_DEFINED |
| L | D120 | 325.882972 | 925.173218 | 179,155,585.09 | NOT_DEFINED |
| C1 | BASE | 394.826243 | 32,833.139528 | -160,741,258.59 | NOT_DEFINED |
| C1 | D120 | 329.855203 | 32,767.962934 | -161,838,942.97 | NOT_DEFINED |
| C2 | BASE | 394.826243 | 14,248.139528 | -134,186,791.43 | NOT_DEFINED |
| C2 | D120 | 329.855203 | 14,182.962934 | -134,906,641.96 | NOT_DEFINED |
| R | BASE | 652.847484 | 41,316.272964 | -131,626,214.76 | NOT_DEFINED |
| R | D120 | 544.872903 | 41,207.408903 | -131,881,642.12 | NOT_DEFINED |

**요청 한 건의 비용** — 준비 실행 뒤 5회, 중앙값(초). 메모리는 별도 실행에서 `tracemalloc` 피크(파이썬 할당, MB). 관찰 횟수는 함수 자체에서 센 값.

| 요청 | 부모 중앙값 | A2 중앙값 | 피크 메모리 부모 → A2 | 아티팩트 스냅샷 | 시나리오 읽기 | 경제 관찰 | 일정 빌더 |
|---|---:|---:|---:|---:|---:|---:|---:|
| L BASE | 0.100 | 0.099 | 25.6 → 21.8 | 2 | 1 | 2 | 0 |
| L D120 | 0.148 | 0.158 | 25.7 → 21.8 | 2 | 1 | 2 | 1 |
| C2 BASE | 1.291 | 1.460 | 137.8 → 137.8 | 2 | 1 | 2 | 0 |
| C2 D120 | 2.403 | 2.458 | 181.4 → 164.6 | 2 | 1 | 2 | 1 |
| L 기본 민감도 | 1.303 | 1.195 | 25.9 → 21.8 | 2 | 1 | 2 | 12 |

관찰 횟수는 부모와 같다: 캡처 1회 + 마지막 재관찰 1회(스냅샷 2 · 경제 2), 문서 읽기 1회, 일정 빌더는 일정 배수 케이스 수만큼. 민감도 55회 평가에서도 광산 입력 확보는 한 번이다.

5회 중앙값은 이 장비에서 실행마다 ±10 ~ 20% 흔들려(C2 BASE 개별값: 부모 1.19 ~ 1.36, A2 1.26 ~ 1.63) 위 표만으로 단건의 차이를 말할 수 없었다. 그래서 부모와 A2 코드를 **번갈아** 실행해 세 번 더 쟀다(서비스 직접 호출, 같은 사본).

| 표본 | 요청 | 부모 최솟값 / 중앙값 | A2 최솟값 / 중앙값 |
|---|---|---:|---:|
| 15회씩 | C2 BASE | 1.178 / 1.288 | 1.177 / 1.399 |
| 15회씩 | C2 D120 | 2.132 / 2.433 | 2.185 / 2.514 |
| 15회씩 | L 기본 민감도 | 1.051 / 1.176 | 0.771 / 0.912 |
| 32회씩 | C2 BASE | 1.148 / 1.325 | 1.103 / 1.338 |
| 32회씩 | C2 D120 | 2.193 / 2.424 | 2.260 / 2.605 |
| 24회씩(구간 분리) | C2 BASE | 1.189 / 1.365 | 1.057 / 1.270 |
| 24회씩(구간 분리) | C2 D120 | 2.046 / 2.908 | 2.041 / 2.316 |

단건은 표본마다 중앙값 차이의 부호가 바뀌고(C2 D120: +3% · +7% · −20%), 최솟값 차이도 한쪽으로 모이지 않는다(C2 D120: +2.5% · +3.1% · −0.2%, C2 BASE: −0.1% · −3.9% · −11%). 구간을 나눠 잰 표본에서 캡처 · 계산 · 재관찰 각각의 최솟값(C2 D120: 0.691 → 0.676, 1.300 → 1.336, 0.0037 → 0.0036초)과 GC 수집 횟수(요청당 858.5회, 양쪽 동일)에도 체계적인 차이가 없다. **단건 요청의 시간은 측정 잡음 안에서 같다**고 판단한다. 민감도는 검증을 한 번만 하게 되어 두 측정 모두 빨라졌다(L: 스크립트 5회 중앙값 −8%, 교차 15회 중앙값 −22% · 최솟값 −27%). 케이스당 검증이 무거운 광산일수록 차이가 크다 — C2에서는 종전 평가 한 건(0.263초)의 거의 전부가 일관성 검증이었다(부모 코드에서 따로 잰 검증 세 단계의 합 0.266초, 각각 3회 중 최솟값).

피크 메모리가 줄어든 것은 캡처가 끝나면 원본 JSON 바이트(아티팩트 스냅샷)를 놓기 때문이다. 캡처 시 전체를 한 번 더 복사하는 방식(pickle 왕복: L 56 ms, C2 708 ms — 요청의 +83% · +58%)은 측정 후 채택하지 않았다: 캡처가 방금 파싱해 혼자 가진 객체는 복사할 대상이 없다.

**E2 회귀** — `scripts/e2_compare_capacity.py --reuse-store`(같은 기준 광산, `bfa3eab`, 깨끗한 트리): 판정 **PASS**(종료 코드 0, 279.6초), 52개 사례 · 1,058개 검사, 기준표 대조 적용, 재사용한 저장소 무변경.

| E2 기준 광산 | 2/2/2/1 종료일 | 2/2/2/2 종료일 |
|---|---:|---:|
| 장공 개방 채광법 | 4,349.415813 | 3,175.222176 |
| 충전 채광법 PER_CUT_V1 | 32,833.274434 | 32,833.139528 |
| 충전 채광법 PANEL_LIFT_V2 | 14,252.379120 | 14,248.139528 |
| 주방식 채광법 | 41,316.272964 | 41,316.272964 |

### 24.5 수락 항목과 시험

| ID | 시험 |
|---|---|
| A1-01 · 02 · 03 · 06 · 07 | `backend/tests/test_module_boundaries.py::test_a1_01_* … test_a1_07_*` (프런트엔드 절반: `frontend/src/moduleBoundaries.test.ts` "A1-01 (frontend)" · "A1-06 (frontend)") |
| A1-04 · 05 · 08 | `frontend/src/moduleBoundaries.test.ts` "A1-04" · "A1-05" · "A1-08", 백엔드 `test_be_05_*` |
| EV-01 | `test_module_boundaries.py::test_ev_01_*` |
| A1-09 | `backend/tests/test_read_only_requests.py::test_a1_09_*` (6건) |
| A1-10 | `scripts/a2_api_baseline.py collect … / compare …` (판정 규칙: `test_a2_api_baseline_script.py` 16건) |
| A2-01 | `test_evaluation_snapshot.py::test_a2_01_*` — BASE → D120 → BASE와 기본 민감도 동안 저장소 메서드 · 파일 시스템 호출 · 소켓 연결 0건, 일정 빌더는 D120에서 1회 |
| A2-02 | `test_evaluation_contract.py::test_a2_02_*` (얕은 복사면 실패하는 대조 포함) · `test_the_content_id_*` · `test_a_snapshot_is_built_once_and_stays_in_its_process`, `test_evaluation_snapshot.py::test_a2_02_*` |
| A2-03 | `test_evaluation_contract.py::test_a2_03_*`, `test_evaluation_snapshot.py::test_a2_03_*` |
| A2-04 | `test_a2_04_assumptions_replaced_after_the_capture`, `test_a2_04_the_mine_is_gone_and_the_snapshot_still_evaluates` |
| A2-05 | `test_a2_05_a_capture_that_is_not_of_one_state_is_not_handed_out`, `test_a2_05_a_live_request_whose_mine_becomes_b_while_it_computes_a_is_a_409[what-if · sensitivity]` |
| A2-06 | `test_a2_06_*[legacy_shaft · layout_shaft]` — 관찰 파일 14개를 하나씩(같은 바이트 재기록 · 삭제 · 생성 · 경제 가정 동내용 재게시), 캡처와 실시간 요청 양쪽에서 |
| A2-07 | `test_evaluation_snapshot.py::test_a2_07_*` 3건 — 구버전 · 신버전 · 손상 문서, 같은 ID의 다른 문서, 데모, PER_CUT_V1; `test_evaluation_contract.py::test_a2_07_read_bound_*` 2건 — 결합 읽기 자체(없는 ID, 디렉터리, 데모, 읽는 중 교체) |
| A2-08 | `test_a2_08_every_factor_set_is_the_existing_calculation[5개 광산]` — 9개 배수 조합 × (스냅샷 평가 = 기존 계산기 = 실시간 API) |
| A2-09 | `test_evaluation_contract.py::test_a2_09_*`, `test_evaluation_snapshot.py::test_a2_09_*` |
| A2-10 | `test_a2_10_*` 2건 |
| A2-11 | `test_a2_11_*` (PANEL_LIFT_V2 결함 6종 + 재일정 · E2 보존). B1 재조회 회귀는 기존 프런트엔드 시험과 브라우저 게이트가 그대로 실행한다 |
| A2-12 | `test_module_boundaries.py::test_a2_12_*` (실제 모듈에 금지 접근 6종 주입, 가상 실험 모듈), 위 대조 · 성능 |

새 시험은 `909a628`까지 백엔드 123건(FAST 88건: 경계 59 · 계약 13 · 스크립트 16, FULL `e2e` 35건: 무변경 6 · 스냅샷 29), 프런트엔드 35건(FULL 프런트엔드 Vitest)이었고, 검토 보완(§24.8) 뒤에는 백엔드 193건(FAST 154건: 경계 87 · 계약 51 · 스크립트 16, FULL `e2e` 39건: 무변경 6 · 스냅샷 33), 프런트엔드 44건이다(§24.8의 CI 보완으로 41 → 44). FAST에는 프런트엔드 검사가 들어가지 않는다. 실제 광산 6개(Longhole · C&F V1 · V2 · R&P, 수갱이 있는 LEGACY · LAYOUT_V2)는 세션 픽스처 하나로 한 번만 만들고 바꾸지 않으며, 세션이 끝날 때 만든 직후의 상태와 대조한다.

### 24.6 하지 않은 것 · 남은 판단 · 되돌리기

- 범위 밖 그대로: 신규 HTTP API, 실험 저장소 · 실행 이력 · 배치 · 취소 · 최적화, UI · 용어, 서버 · 런타임 의존성, 설계 재생성, 마이그레이션 정책, E2 대기열과 평가기의 통합. What-if에 동시 투입 한도 인자를 더하지 않았다.
- 정적 검사의 한계: 선언되지 않은 수신자, 값으로 넘긴 **패키지 내부** 함수, 의존성 주입 객체를 통한 호출, 객체에 대한 리플렉션(`__globals__`)은 따라가지 않는다. 프런트엔드는 비교 모듈이 부르는 **다른 모듈의 함수** 안쪽을 따라가지 않는다. 그 경로는 A1-09와 A2-01의 실행 시험, 용량 비교의 브라우저 시험이 맡는다. 보이지 않는 것은 검사기마다 시험 하나로 고정해 두었고(`…_does_not_follow`, "said, not hidden"), 한계를 닫으면 그 시험에서 빠진다.
- 스냅샷의 '외부에서 접근할 수 없음'은 파이썬의 관례 수준이다(비공개 슬롯, 대입 거부, 내주는 것은 사본). 비공개 속성을 직접 고치는 코드는 막지 못하며 `is_intact()`가 그런 변경을 드러낸다.
- 기존 부채는 해소하지 않고 기록만 했다: `analysis/economics.py`의 계산 · 저장 혼재, `results/store.py`의 저장소 의존, 데모 생성기의 순환(16개 모듈). 각 예외에 해소 조건이 있다.
- 되돌리기: `bfa3eab`를 되돌리면 서비스가 종전 연결로 돌아가고(API 응답은 이미 동일) A1 검사는 `ca07613` 상태로 남는다. 광산 데이터의 삭제 · 변환은 어느 방향에도 없다.

### 24.7 24A 인계 — 기준안과 D120을 저장하고 재시작 후 다시 보려면

이번 PR이 주는 것은 호출 가능한 내부 계약(`capture_evaluation` → `evaluate_case` / `evaluate_sensitivity`)과 그 증거다. 저장 계층은 없다. 24A에서 영속화할 것:

1. **무엇을 평가했는가(입력의 신원)** — `snapshot.content_id()`와 `snapshot.provenance` 전체: 시나리오 ID, `scenario.json` 리비전, 배열 리비전, world 게시 기록, 관찰한 파생 파일별 존재 여부와 리비전, 경제 가정의 파일 리비전과 내용 리비전, 활성 램프 원본. 리비전만 저장하면 원본이 바뀐 뒤에는 재현할 수 없고, 내용 식별값만 저장하면 어느 파일에서 왔는지 알 수 없다. 둘은 용도가 다르다.
2. **무엇을 물었는가** — `WhatIfFactors` 9개 값 전부(기본값 1 포함), 민감도라면 변동률 목록을 받은 순서 그대로.
3. **무엇이 나왔는가** — `WhatIfOutcome` 전체(상태 · 사유 · `scheduleRebuilt` · 계획 NPV · IRR의 status / annualRate / reason / convention / bracket · 기간 · 최초 생산일 · 종료일 · 비할인 순현금흐름)를 null까지 그대로. FAILED · NOT_AVAILABLE도 결과다.
4. **어떤 계약으로 계산했는가** — 레코드 형식 버전, 평가 계약 버전(계산이 달라지는 커밋에서 올리는 명시적 번호; 커밋 SHA는 기록용), 시나리오 `schemaVersion`, 경제 설정 `version`, 충전 주기 방식(PER_CUT_V1 / PANEL_LIFT_V2). 과거 결과를 현재 계약의 결과처럼 보이지 않게 하는 근거다.
5. **지금도 그 광산인가는 저장하지 않는다** — 조회할 때 `provenance.fingerprint()`와 현재 관찰을 비교해 계산하는 파생 상태다(E2의 '기준이 바뀜' 표시와 같은 원칙). 저장된 결과는 캡처 당시의 값으로만 보여 준다.
6. **재시작 후 '다시 계산'까지 하려면 입력 문서 자체가 필요하다** — 시나리오 문서, network · stopes · timeline · 유효 램프 · levels · level accesses · shafts의 raw, 경제 설정(C2 기준 원본 JSON 합계 약 14 MB). 결과의 재조회만이면 1 ~ 4로 충분하다. 저장한 문서로 스냅샷을 다시 만들 때는 캡처와 같은 검증(아티팩트 리더의 타입 · 짝 · 유효 램프 검증, 분석의 일관성 검증)을 통과시켜야 하며, 검증하지 않은 문서로 `EvaluationSnapshot(...)`을 만들지 않는다.

Park이 정할 것: ① 재조회만(결과 저장)인가 재계산까지(입력 저장)인가 ② 평가 계약 버전의 표기와 올리는 기준 ③ 실험의 '기준이 바뀜' 표시를 E2와 같은 문구로 할지.

PR #68 독립 검토가 이 세 가지에 붙인 **의견**(결정이 아니다 — 24A에서 Park이 정한다): 결과는 재시작 직후 열 수 있게 저장한다 · 재계산용 입력 문서는 검증을 통과한 것을 내용 식별값마다 한 번만 저장한다 · 평가 계약 표기는 `evaluation-v1`에서 시작한다 · `ScenarioUpgradeRequiredError`는 당분간 내부 오류로 둔다(이번 PR에서도 새 경로 · 새 응답 코드가 없다). 6번의 "검증하지 않은 문서로 스냅샷을 만들지 않는다"에 더해, R1 이후에는 **입력과 맞지 않는 출처 기록**으로는 스냅샷이 만들어지지 않는다(§24.8). 저장한 `inputs()` · `provenance` 한 쌍을 그대로 넘기면 같은 스냅샷이 다시 만들어진다.

### 24.8 PR #68 독립 검토 보완 — R1 ~ R4

검토 판정은 HOLD였다. 네 결함은 모두 재현되었다. 순서는 검토가 정한 대로다: 재현 사례를 자동 시험으로 먼저 추가 → `909a628`의 코드에서 그 시험이 의도한 이유로 실패하는 것을 기록 → 수정 → 통과 기록. 기존 검사를 약화하지 않았고 예외를 추가하지 않았다. 계산식 · E1/E2 동작 · 용어 · UI · HTTP 스키마는 그대로이며 24A 저장 기능은 넣지 않았다.

| | 검토가 확인한 것 | 수정 전 (`909a628`) | 수정 | 수정 후 |
|---|---|---|---|---|
| R1 · A2 | `EvaluationSnapshot(a.inputs(), b.provenance)`(L의 입력 + C2의 출처)가 만들어지고 `verify()`를 통과. 표시 id는 C2, 데이터는 L | 기준 저장소에서 그대로 재현(종료 코드 1). `test_evaluation_contract.py -k r1` 35건 실패 · 3건 통과, `test_evaluation_snapshot.py -k r1` 2건 실패 · 2건 통과 — 실패는 전부 "거부되지 않음" | 두 생성 경로가 공유하는 한 지점(`_take`)에서 입력과 출처를 대조. 불일치면 `EvaluationProvenanceMismatchError` | 같은 재현이 5개 불일치를 이름과 함께 거부(종료 코드 0). 51건 · 39건 통과 |
| R2 · A1-07 / A2-12 | `analysis/evaluation.py`에 심었을 때 `os.remove`만 검출. `import os as fs; fs.remove`, `from os import remove as discard`, `Path(p).replace(q)`, `fs.replace`, `from builtins import open as read_file`은 종료 코드 0 | `test_module_boundaries.py -k "r2 or r4"` 22건 실패 · 6건 통과 — 실패는 전부 보고 내용에 대한 단언 | 호출을 **무엇을 가리키는가**로 판정(import 바인딩을 범위별로 해석 → 이름 대입 · `getattr` · 이름으로 불러온 모듈). 파일 교체를 쓰기로. 쓰기 검사와 평가기 접근 검사가 **하나의 분류**(`file_access`)를 읽는다 | 87건 통과(파일 전체). 다섯 사례 모두 두 규칙에 같은 문구로 보고 |
| R4 · BE-05 | 공개 모듈을 거쳐 `evaluate_what_if` · `verified_base` import, `evaluation as engine` 뒤 `engine.evaluate_what_if` 통과 | (위 22건에 포함) | 밑줄 판정 분기를 없애고 진입점의 리터럴 `__all__`을 유일한 기준으로. 직접 import와 모듈 별칭의 멤버 접근에 똑같이 적용 | (위 87건에 포함) |
| R3 · A1-08 / FE-02 | 실제 정책 + 임시 `CapacityPanel.tsx`: `getState()` 구조분해, selector로 얻은 `setScene`, `const client = api` 통과. 문자열 `"useScenarioStore.setState(…)"`는 오검출 | `moduleBoundaries.test.ts -t R3` 5건 실패 · 1건 통과 — 23개 표기 중 4개만 보고, 문자열 보고 | 정규식 6개를 버리고 TypeScript 구문 트리와 컴파일러 심벌로 별칭 · 구조분해 · selector를 추적 | 44건 통과(파일 전체), 프런트엔드 게이트 통과(861건 · 105개 파일) — `1cb5724`에서는 41건 · 858건, 아래 'CI에서 드러난 것' |

**R1 — 무엇을 비교하는가.** 양쪽이 모두 말하는 것만 메모리에서 비교한다: 시나리오 ID와 `scenario.json` 리비전, world 생성 여부, network · production · timeline의 존재와 파일 리비전, 경제성 가정의 **내용** 리비전(입력이 든 설정에서 다시 계산)과 설정 ⇔ 파일 기록, 활성 램프 원본과 소유 파일, LEGACY 램프가 지닌 파일 리비전, levels · level accesses · shafts의 존재. **입력으로 알 수 없는 파일 상태는 추측하지 않는다**: 경제성 가정의 **파일** 리비전(같은 내용을 다시 쓰면 파일 리비전만 달라진다 — 내용은 비교하고 파일은 기록만 한다), world 배열과 게시 기록, 램프 원본 스위치와 카탈로그, 리비전을 지니지 않는 문서(levels · level accesses · shafts · LAYOUT_V2 선택), 읽기 집합 밖의 파일. 거부는 결과가 나오기 전이고 파일을 다시 읽지 않으며(시험이 저장소 · 파일 · 소켓 호출 0건을 센다) `content_id()`에 출처는 여전히 들어가지 않는다. 직접 생성자는 공개로 두었다 — 그것이 안전한 복원 경로다: `EvaluationSnapshot(snapshot.inputs(), snapshot.provenance)`는 같은 스냅샷이고, 원본 광산을 지운 뒤에도 반복 평가된다. 실시간 요청이 거부를 만날 수 없도록 캡처는 **읽은 문서가 지닌 ID**를 출처에 기록한다(저장소는 시나리오를 자기 ID 아래에 둔다). 제품 코드 변경은 이 R1뿐이다: `analysis/evaluation.py`와 `services/analysis_service.py` 한 줄.

**R2 — 검토 목록보다 넓힌 것.** 별칭 다섯 가지 외에: 함수 안의 import, `from os import *`, 이름 대입(`gone = os.remove`, `also = fs`), `getattr(os, "remove")`, `__import__("os")` · `import_module("shutil")` · `sys.modules["os"]`, 이름을 바꿔 대입한 패키지 내부 함수, 그리고 **호출하지 않고 넘기는** 쓰기 · 열기 함수(`map(os.remove, …)`, `partial(fs.replace, p)`). 경로 객체 판정은 `pathlib` 클래스로 만든 값, 그렇게 선언된 매개변수 · 지역 변수 · 클래스 속성 · 반환형, `/`와 `.parent` · `.with_suffix()` 등으로 파생한 값이다. `str.replace`, `dataclasses.replace`, 패키지 클래스의 `replace` 메서드, 같은 이름의 지역 함수, 같은 이름의 매개변수는 허용된다. A1이 시작한 표기 규칙은 모두 그대로 두었다 — 전에 보고되던 것이 덜 보고되는 경우는 없다.

**R4 — 검토 목록보다 넓힌 것.** `engine.x` 외에 점 표기(`minegen.analysis.evaluation.x`), 모듈의 두 번째 이름, `getattr(engine, "x")`, 이름으로 불러온 모듈, `sys.modules`, `engine.__dict__`. 모듈 별칭을 거친 **내부 모듈의 멤버**는 어느 규칙에서든 `from module import name`과 같이 판정하므로 `import minegen` 뒤 `minegen.analysis.sensitivity.evaluate_what_if`도 BE-05다. 리터럴 `__all__`이 없거나(없음 · 계산식 · 여러 번에 나눠 구성) 자신이 바인딩하지 않는 이름을 나열하면 정책 문제이고 그 진입점의 어떤 이름도 공개가 아니다. 별표 import는 정확히 `__all__`을 바인딩하므로 허용된다. `evaluate_case` · `evaluate_sensitivity`와 요청 · 결과 형식은 그대로 허용, `minegen.analysis.sensitivity`에서의 직접 import는 그대로 차단이다. 공개 이름은 9개다(R1의 오류 형식 하나가 더해졌다).

**R3 — 검토 목록보다 넓힌 것.** 23개 표기를 실제 트리 사본의 비교 패널과 가상 `experiments/whatIfRun.ts` 양쪽에 심는다: import 별칭, 상태의 지역 이름, 인자 없는 훅, selector가 돌려주는 객체 · 배열, 함수 선언 selector, 구조분해한 selector 매개변수, `subscribe`, 멤버 별칭, 리터럴 키, `await import()`, 계산된 키, 클라이언트 통째 전달, 키로 접근한 저장소, 그리고 **호출하지 않고 넘기는 것**(`mutationFn: api.putEconomicsConfig`) — 버튼이나 mutation에 넘긴 함수는 넘기는 파일에서 호출되지 않으므로, 금지된 멤버는 **가져가는 자리**에서 보고한다. 상태의 어느 멤버가 함수인지는 정책이 이름을 적은 스토어 모듈(생성자 객체와 상태 형식)에서 읽고, 읽을 수 없는 모듈을 적은 정책은 실패한다. 정책 항목은 패턴 문자열에서 형식 있는 항목(`method` · `store` · `global`)으로 바뀌었고, 금지 내용은 종전 여섯 가지에 하나를 더했다: 비교 모듈은 API 클라이언트를 통해서만 서버에 닿는다(`fetch` · `XMLHttpRequest` · `WebSocket` · `EventSource`). scene 읽기, 설명 문자열 · 템플릿 · 주석, 같은 이름의 자기 객체, 정상 편집 화면(`AnalysisPanel`의 PUT)은 허용된다.

**실제 트리에 미친 영향.** 없다 — 그리고 그것이 확인 대상이었다. 백엔드: 218개 파일, 위반 18건 = 예외 6건, 순환 4개, 쓰기 함수 80개, 문제 0건(내부 참조는 R1이 아티팩트 이름 상수를 import해 929 → 930). 백엔드 정책 파일은 한 줄도 바뀌지 않았다. 프런트엔드: 위반 8건 = 예외 8건, 문제 0건. `ResultStore.delete`는 이제 `rmtree` 한 줄 앞의 `os.rename`(결과가 사라지는 지점)으로 쓰기 함수다.

**CI에서 드러난 것 — 시험 하나에 트리 전체 읽기 다섯 번.** `1cb5724`의 PR CI에서 FULL frontend가 실패했다: R3 시험 `in the comparison panel of the real tree: every way of writing it is reported` 1건이 Vitest 기본 제한 5초를 넘겼다(857건 통과 · 1건 실패). 검사기의 판정이 틀린 것이 아니라 시험이 끝나기 전에 시간이 다했다 — 이 시험은 실제 `src` 사본 네 개를 만들고 트리 전체를 TypeScript 컴파일러로 다섯 번 읽는다(읽기 한 번은 한가한 기계에서 약 0.6초; 시험 전체는 단독 3.0초, 로컬 전체 실행 중 2.7초). CI 러너의 Vitest 전체 시간은 로컬의 약 2배였다(30.2초 대 15.1초). 로컬 재현: 전체 스위트 세 개를 동시에 실행하면 `1cb5724`의 시험은 세 번 모두 같은 1건이 실패했다(6.6 · 6.9 · 7.5초). 고친 것은 둘이고 단언은 하나도 바꾸지 않았다. ① 시험을 넷으로 나눴다 — 23개 표기를 한꺼번에 심는 시험 하나와, 검토의 세 표기를 하나씩 심는 시험 셋(`it.each`). 이제 어느 시험도 트리를 두 번보다 많이 읽지 않는다(41 → 44건, 전체 858 → 861건). ② 이 시험 파일에 시간 예산 30초를 명시했다(`vi.setConfig({ testTimeout: 30_000 })`). 같은 부하에서 재면 나눈 뒤에도 트리를 두 번 읽는 시험은 — A1부터 있던 `A1-01` 포함 — 3.3 ~ 4.1초여서 기본 5초에 여유가 1초 안팎뿐이었다. 예산은 멈춘 시험을 끊는 한도이고, 시간을 단언하는 시험은 없다. 수정 뒤 같은 부하의 세 번 실행은 모두 861건 통과다. 검사기 · 정책 · 제품 코드는 바뀌지 않았다.

최종 커밋에서의 게이트 · 전후 대조 · 주입 증거(정상 → 위반 주입 → 복구의 진단과 종료 코드)는 PR 본문에 적는다.

## 25. Phase 24 PR 1 — 고정 입력 실험과 영속 실행 · 비동기 배치 (phase24/experiment-runs, base main `6780472`)

Park의 Phase 24 통합 개발 지시서(2026-12-29, 기본안 2 PR 중 첫 번째 = 24A + 24B). **목표**: 한 광산에서 여러 가정을 바꿔 계산한 결과를 저장해 두고, 서버를 다시 시작하거나 원본 광산이 바뀌거나 사라진 뒤에도 같은 근거로 다시 열고 다시 계산한다. 실험을 만들거나 실행하거나 열어도 원본 광산의 설계 · 일정 · 경제 가정 · 선택 후보는 바뀌지 않는다. 화면(24D)과 후보별 설계 재생성(24C)은 PR 2이며 이 PR에는 프런트엔드 변경이 없다. 규칙 237, `docs/architecture.md` "Experiments", `docs/api.md` "Experiments".

### 25.1 선행 확인과 커밋

- 시작 시점: `origin/main` = `6780472`(PR #68 머지 커밋, 2026-12-29 04:50:42Z). #68의 R1–R4는 `22aa814` · `a683809` · `5325af7`로 보완되어 머지됐고, 머지 커밋의 main CI는 FULL frontend · FULL e2e · FULL backend · Release Authority 4건 모두 success(05:40:03Z)였다. R1–R4의 재현 시험은 이 브랜치의 게이트에도 그대로 들어 있다(`test_r1_*`, `test_r2_*`, `test_r4_*`, 프런트엔드 "R3 (PR #68 review)").
- 지시서가 '함께 제공'한다고 한 `MineGen_AI_Phase24_Reference.json`은 **받지 못했다**. §7-5의 순서대로 기준 커밋에서 기존 단건 API를 직접 다시 실행해 기준값을 만들었고(§25.4), 지시서 본문 표의 세 값과는 일치한다. 파일이 오면 `scripts/phase24_reference.py reference`로 그대로 대조한다.

| 순서 | 내용 | 커밋 |
|---|---|---|
| 0 | 변경 전 `6780472`의 깨끗한 트리에서 기존 단건 What-if 40건 수집(세션 광산 4개 → CI 고정 자료, E2 기준 광산 4개 → 저장소 밖 보관) | — |
| 1 | 제품 코드 · 경계 정책 · 시험: `minegen.experiments`, 실험 저장소 · 서비스 · 라우터, 캡처의 관찰 기록과 복원(`analysis_service.py`), `EVALUATION_CONTRACT`. 커밋 전 독립 검토의 보완(§25.7) 포함 | `71c1cae` |
| 2 | 40건 대조 스크립트와 재시작 데모, 스크립트 시험 | `9553d7a` |
| 3 | 문서 · 규칙 237 | 이 커밋 (문서만) |

### 25.2 구현

- **소유 구분** — `minegen.experiments`는 정의 정규화(`definitions`), 기록과 응답 모형(`records` · `views`), 실행 순서와 상태 전이(`runner`), 저장에 필요한 인터페이스(`ports`)만 가진다. 파일 · 디렉터리 · 저장소 · 서비스 · HTTP를 알지 못하고, 엔진 쪽에서는 `analysis/evaluation.py`의 `__all__`만 가져온다(BE-05). 실험 루트에 쓰는 것은 `services/experiment_store.py` 하나, 광산과 잇는 것은 `services/experiment_service.py`다. 원본 광산의 작업 슬롯(`JobService`)을 쓰지 않고, 케이스를 계산하는 동안 원본의 잠금을 잡지 않는다.
- **보관은 캡처가 관찰한 바이트 그대로, 복원은 캡처의 검증을 그대로** — A2의 캡처는 원래 '관찰한 뒤 조립'하는 두 단계였고 뒤 단계(`ArtifactReader.read` · `require_world` · `resolve_effective_ramp`)는 `ArtifactSnapshot`만 보는 순수 함수다. `capture_evaluation_record`는 스냅샷과 함께 관찰한 바이트(`EvaluationObservation`)를 돌려주고, `restore_evaluation(observation)`은 그 바이트에서 같은 검증을 다시 실행한다. 저장 전용 직렬화 형식 · 두 번째 파서 · pickle · 원본 경로 링크가 없다. 경제 가정만은 파일 바이트가 아니라 검증된 설정의 정규 형식(`write_economics`가 쓰는 형식)으로 보관하며 그 SHA-256이 경제 내용 리비전이다. 보관 대상은 실시간 What-if가 읽는 13개 항목(`scenario.json`, `world.json`, `network.json`, `stopes.json`, `timeline.json`, 유효 램프 해석 파일 5개, `levels.json`, `shafts.json`, `economics.json`)이며 없던 파일은 '없음'으로 기록한다. GLB와 배열은 평가가 읽지 않으므로 보관하지 않는다.
- **내용과 출처는 별개의 기록** — 바이트는 SHA-256 이름으로 한 번만 보관하고(`blobs/<aa>/<sha256>`), 캡처마다 출처 기록(`snapshots/<id>.json`: 파일별 존재 · 리비전 · 크기 · 다이제스트, 시나리오 · 배열 · world 리비전, 경제 파일 · 내용 리비전, 활성 램프 원본, seed, schemaVersion, 채광법, 충전 주기 방식, 캡처 시각)을 따로 남긴다. 이미 보관된 바이트는 검증한 뒤 재사용한다. 복원은 파일별 다이제스트, 복원된 스냅샷의 `content_id()`, 출처 기록 세 가지가 모두 기록과 같을 때만 받아들이고, 아니면 `EXPERIMENT_INPUTS_DAMAGED`다. 현재 광산으로 대체하지 않는다.
- **정의** — `WhatIfFactors`의 9개 키, `0 < 배율 ≤ 10`, JSON 숫자만(`true` · `"1.2"` 거부). 명시 목록 또는 축 중 하나. 축은 우측이 가장 빨리 변한다(예제의 기준은 5번째, D120은 8번째). 기준안은 요청에 정확히 한 번 있어야 하며 추가하지 않는다. 상한(100)은 축의 크기에서 판정하고 조합을 만들지 않는다. `caseId`는 종류와 9개 숫자만으로 정하며 저장되는 값이라 기준안 · D120의 실제 값을 시험에 고정했다.
- **실행** — 실행은 디스크에 등록한 뒤 202를 돌려준다. 케이스 결과를 한 번만 원자적으로 게시한 다음 집계하고, `final.json`을 마지막에 게시한다('끝났다'의 정의). 취소와 최종 기록은 한 잠금에서 순서가 정해진다. 실행 상태(QUEUED → RUNNING → SUCCEEDED / PARTIAL / FAILED / CANCELLED), 평가 상태(AVAILABLE / NOT_AVAILABLE / FAILED), 케이스 실행 상태(COMPLETED / ERROR / NOT_RUN)를 분리했다. 실행기가 결과를 얻지 못한 케이스는 예외 코드와 단계만 기록하고 다음 케이스를 계속한다. 단건 응답의 delta는 그대로 두고 실험 기준 대비 차이는 별도 필드(`difference`)다.
- **한 프로세스 소유와 재시작** — `.owner.lock`의 권고 잠금으로 한 서버 프로세스만 저장소를 소유한다. 소유한 프로세스는 최종 기록 없이 남은 실행을 FAILED / PROCESS_INTERRUPTED로 마감하고 게시된 케이스는 보존한다. 재개 · 자동 재실행은 없다. 소유하지 않은 프로세스는 조회만 하고 생성 · 실행 · 취소는 503으로 거부한다. 조회는 저장소를 쓰지 않는다.
- **요청 키** — `Idempotency-Key`와 정규화한 요청의 결합을 자원을 만들기 전에 기록한다. 같은 키 · 같은 내용은 최초 자원을 200으로 돌려주고(재시작 뒤, 첫 실행이 끝난 뒤에도), 같은 키 · 다른 내용은 409다.
- **버전 3개** — 저장 형식 `experiment-store-v1`, 평가 계약 `evaluation-v1`(`analysis/evaluation.EVALUATION_CONTRACT`), 엔진 커밋(`MINEGEN_ENGINE_SHA`, 없으면 수정되지 않은 체크아웃의 커밋, 그것도 아니면 null).
- **A1 정책** — 예외 추가 0건. `experiments` 소유자를 사용 중으로 바꾸고, 서비스 · API · 조립 지점이 그것을 가져올 수 있게 했으며, 쓰기 권한 표에 21개 함수를 이름으로 등록했다(기존 80 → 101). 위반 18건 · 예외 6건 · 순환 4개는 그대로이고 데모 순환에 새 라우터가 구성원으로 들어갔다. 기존 정적 검사 두 개에는 저장소의 원시 읽기 1개(`_bytes`)와 잠금 파일 열기 1개(`_open_owner_lock`)를 사유와 함께 등록했다.

### 25.3 수락 시험

| ID | 시험 | 계층 |
|---|---|---|
| A01 | `test_experiments_api.py::test_a01_*`(정의 · 실행 · 재시작 · 조회 · 재실행, 캡처 1회 · 조회 중 평가 0회), `test_experiment_process.py::test_a01_*`(실제 두 서버 프로세스) | FULL (`e2e`) |
| A02 | `test_experiments_api.py::test_a02_*` — 경제 설정을 같은 내용으로 재저장 · 변경 · 삭제, 광산 삭제 | FULL |
| A03 | `test_experiments_api.py::test_a03_*` — 기대 리비전 불일치, 캡처 중 교체, 구버전 문서, 데모, 손상된 원본, world · 경제 설정 없음 | FULL |
| A04 | `test_experiments_api.py::test_a04_*`, `test_experiment_store.py::test_a04_*` — 다른 광산 · 다른 리비전의 기록과 바이트 교차, 누락 · 훼손, 저장 결과 변조, 입력 공유 | FULL · FAST |
| A05 | `test_module_boundaries.py::test_a05_*`(정적), `test_experiment_store.py::test_a05_*`(경로 · 심볼릭 링크 · 하드링크, 쓰기와 읽기), `test_experiments_api.py::test_a05_*`(실행 중 쓰기 감시와 고의 누출 대조) | FAST · FULL |
| B01 | `test_experiment_runs_api.py::test_b01_*` — 광산 4개 × (3×3 + 경제 대조), 실시간 단건 경로와 정확히 일치 · 기준 커밋 고정 자료와 허용 오차 안, 일정 재생성 8회 / 0회, 광산 생성기 호출 0회 | FULL |
| B02 | `test_experiment_definitions.py::test_b02_*`, `test_experiment_runs_api.py::test_b02_*`, `test_experiment_store.py::test_b02_*` — 거부 사례, 상한, 요청 키, 동시 8건 | FAST · FULL |
| B03 | `test_experiment_runner.py::test_b03_*`, `test_experiment_runs_api.py::test_b03_*` — 대기 취소, 3건 뒤 취소, 마지막 결과와 경합, 중복 · 완료 후 취소 | FAST · FULL |
| B04 | `test_experiment_runner.py::test_b04_*`, `test_experiment_runs_api.py::test_b04_*` — 케이스 오류, 일정 없는 광산, IRR 미정의, 전체 실패, 집계 | FAST · FULL |
| B05 | `test_experiment_process.py::test_b05_*`(SIGKILL: 등록 직후 · 3번째 결과 직후 · 최종 기록 직전 · 직후, 두 번째 프로세스), `test_experiment_runs_api.py::test_b05_*`, `test_experiment_store.py::test_b05_*` | FULL · FAST |
| B06 | `test_experiment_runs_api.py::test_b06_*`, `test_experiment_runner.py::test_b06_*`, `test_experiment_store.py::test_b06_*` — 공간 부족, 게시 실패, 같은 입력을 쓰는 두 실행, 실행 중 원본 요청 | FULL · FAST |

FAST 계층에 새로 들어간 시험은 120건(정의 36 · 실행기 29 · 저장소 35 · 대조 스크립트 7 · 경계 13), `e2e` 계층은 44건(API 13 · 실행 제어 25 · 실제 프로세스 6)이다.

**시험이 실제로 실패하는지** — 제품의 검사를 하나씩 제거한 22개 변조를 각각 해당 시험에 돌렸다(저장소 밖 스크립트, 매번 원본 복구 후 작업 트리 동일 확인). 21개는 처음부터 시험이 실패했고, 1개(케이스 식별값에서 배율 하나를 뺀 변조)는 통과해 시험 공백이었다 — 9개 배율이 각각 식별값을 바꾸는지와 저장된 식별값 두 개를 고정하는 시험을 추가했고, 추가 뒤 그 변조도 실패한다. 변조 목록: 복원 시 내용 식별값 · 출처 대조 제거, 보관 바이트 다이제스트 확인 제거, 완료 뒤 취소 수락, 취소 무시, 재시작 회수 제거, 요청 키 조회 제거, 축 순서 뒤집기, 기대 리비전 미전달, 심볼릭 링크 통과, 케이스 예외 전파, 원본 관계 고정, 공간 확인 제거, 중복 게시 허용, 최종 기록 대조 제거, 소유 잠금 제거, bool · 문자열 숫자 허용, 상한 제거, 데모 차단 제거, 미실행 건수 무시, 식별값 변경, 손상 입력으로 실행 허용.

### 25.4 기준 광산 40건 대조

기준 광산은 E2 재현 스크립트의 저장소(L · C1 · C2 · R, seed 1, 데모 경제 설정). 요청은 크기 · 바이트 · 수정 시각을 보존한 사본에서 수행했고 저장소와 사본의 파일 84개를 전후로 비교했다(변경 0).

- `scripts/phase24_reference.py single` — **깨끗한 `6780472`**의 기존 단건 경로(`POST …/analysis/what-if`) 40건.
- `scripts/phase24_reference.py experiments` — 최종 커밋의 실험 경로(광산당 3×3 격자 1개 + 기준 · 경제 대조 1개)로 같은 40건. 결과는 서비스를 닫고 **새 서비스**로 같은 디렉터리를 열어 읽었다.
- `compare`(정확 비교, 허용 오차 없음) 판정 **EQUAL** — 상태 · 사유 · null · 불리언 · `sources` 리비전까지 40건 전부.
- `table` — 지시서 §7 표의 세 값과 일치: L 기준 1,095.037728 d / 170,961,788.14, L D120 925.173218 d / 179,155,585.09, L 경제 대조(developmentCost 1.2) 1,095.037728 d / 157,040,320.43. L 기준 IRR은 NOT_DEFINED / MULTIPLE_SIGN_CHANGES, 첫 번째 축 0.8 × 두 번째 축 1.0은 DEFINED.
- 실행 계측: 광산마다 격자 9건 중 일정 재생성 8회, 경제 대조 0회, 광산 생성기(world · 설계 · 형상 · 메시 · 선택) 호출 0회.
- `selftest` — 비교기가 9번째 자리 변화, 허용 오차의 2배, 상태 · null · 불리언 · 누락 · 순서 · 다른 배율 · 다른 케이스의 대조값 · 광산 누락을 모두 검출한다. **허용 오차가 통과시키는 것도 적었다**: 상대 1e-9는 NPV 1.6억 달러에서 약 0.16달러이므로 1센트 변조는 허용 오차 비교로는 보이지 않고 같은 장비의 정확 비교에서만 보인다. 같은 장비의 대조는 그래서 정확 비교로 했다.
- CI용 소형 고정 자료 `backend/tests/fixtures/phase24/session_reference.json`은 세션 광산 4개의 같은 40건을 깨끗한 `6780472`에서 기존 단건 경로로 수집한 것이다(Phase 24 코드가 없던 시점). 검사 대상 코드의 출력으로 다시 쓰지 않는다.

### 25.5 측정

같은 장비, 준비 실행 뒤 5회, 중앙값(범위), 초. 메모리는 별도 구간의 `tracemalloc` 피크(파이썬 할당). 원본 변경 감시와 실패 시험은 측정과 분리했다(측정 스크립트는 저장소 밖).

| 항목 | L (Longhole) | C2 (Cut & Fill, PANEL_LIFT_V2) |
|---|---:|---:|
| 기존 단건 What-if, 기준안 | 0.091 (0.091–0.142) | 1.178 (1.158–1.309) |
| 기존 단건 What-if, D120 | 0.144 (0.119–0.174) | 2.262 (2.181–2.587) |
| 기존 단건 9건(3×3을 요청 9번으로) | 1.443 (1.319–1.483) | 20.03 (18.79–20.16) |
| 실험 정의(캡처 + 보관) | 0.311 (0.287–0.325) | 2.895 (2.584–3.074) |
| 실험 실행, 9건 | 0.866 (0.739–0.938) | 10.76 (10.26–11.02) |
| 케이스당(45건) | 0.062 (0.002–0.139) | 1.097 (0.023–1.288) |
| `GET /experiments/{id}` | 0.0074 | 0.0074 |
| `GET …/runs/{runId}` | 0.0069 | 0.0064 |
| 새 서비스 시작(저장소 소유 + 회수 점검) | 0.073 | 0.066 |
| 보관 입력 복원(다이제스트 · 검증 · 식별값 대조) | 0.166 (0.160–0.253) | 1.730 (1.638–1.770) |
| 재시작 뒤 재시도 9건 — 결과 동일 | 0.983 | 10.25 |
| 취소 지연(요청 → 최종 기록), 5회 | 0.085 (0.051–0.090) | 0.724 (0.494–0.983) |
| 첫 실험의 디스크 증가 | 5,597,550 B (입력 5,589,864 B, 파일 13개) | 16,761,840 B (입력 16,754,112 B) |
| 같은 입력의 다음 실험 | 7,686 B (기록 2개) | 7,728 B |
| 9건 실행 1회 | 17,557 B (파일 12개) | 17,528 B |
| 공유로 쓰지 않은 양(같은 입력 실험 5개) | 27,949,320 B | 83,770,560 B |
| `tracemalloc` 피크, 정의 / 실행 | 25.7 MB / 25.1 MB | 146.6 MB / 164.8 MB |
| 프로세스 최대 RSS | 247 MB | 838 MB |

- 실험 9건이 단건 요청 9번보다 빠른 것은 계산이 달라서가 아니라 단건 요청이 매번 광산을 다시 읽고 검증하기 때문이다(L 1.44 → 0.87초, C2 20.0 → 10.8초). 결과 값은 §25.4대로 같다.
- 취소 지연은 진행 중인 케이스 하나의 시간 이내다(L 최대 0.09초, C2 최대 0.98초). 취소는 다음 케이스 전에 멈추며 진행 중인 케이스는 끝내고 보존한다.
- 실행 한 번이 쓰는 양은 케이스당 약 1.5 KiB이고, 실행 등록 전 확인하는 상한 추정은 케이스당 4 KiB + 16 KiB다. 한도의 실제 설정: 케이스 100개, 대기 · 실행 중 실행 8개, 동시 실행 1개, 여유 공간 64 MiB.
- **원본 광산의 요청 지연** — 25건 실행이 계산되는 동안 같은 프로세스에서 원본 광산에 보낸 요청(유휴 → 실행 중, 중앙값): L `GET …/analysis` 0.078 → 0.236초, What-if D120 0.152 → 0.380초(표본 6); C2 1.31 → 3.07초, 2.52 → 5.79초(표본 8). **설계 요청** `POST …/design/timeline`(원본의 일정을 다시 생성해 쓰는 동기 요청, 표본 5): L 0.154 → 0.483초, C2 1.242 → 3.118초. 그동안 실행은 25건 모두 성공했고(보관 입력으로 계산) 실험은 원본을 CHANGED(`timeline.json`)로 표시했다. 실행은 원본의 잠금도 작업 슬롯도 잡지 않으므로 요청이 막히지는 않지만, 같은 인터프리터를 쓰므로 CPU를 쓰는 요청은 실행 중 2.5~3배 느려진다. 작업 프로세스 분리는 이 PR의 범위가 아니다(§25.8).

### 25.6 재시작 데모와 원본 보존

`python scripts/phase24_restart_demo.py --store <E2 저장소> --row L` — 제품을 그대로(`uvicorn minegen.main:app`) 띄운 실제 서버 프로세스 두 개로 다음을 차례로 확인한다(25개 확인 전부 ok, 판정 PASS):

1. 기준안 · D120 정의(캡처 1회)와 실행 — 같은 프로세스의 단건 경로와 같은 값. 같은 요청 키의 재요청은 200으로 같은 실험.
2. 5×5 격자를 3건 게시 뒤 취소 → CANCELLED, 게시된 것 보존 · 나머지 미실행, 중복 취소 무변화, 재시도는 25건 전체를 새 실행으로.
3. 다른 실행 도중 서버를 `SIGKILL` — 디스크에 최종 기록 없음.
4. 같은 디렉터리의 새 프로세스: 그 실행은 FAILED / PROCESS_INTERRUPTED, 게시된 결과 보존, 스스로 다시 돌지 않음, 재시작이 쓴 파일은 그 실행의 최종 기록 1개뿐, 이전 실행은 첫 프로세스가 준 응답과 동일, 명시적 재시도는 완주.
5. 원본의 경제 설정 변경 → 실험은 CHANGED와 달라진 파일(`economics.json`)을 표시, 저장된 실행은 그대로, 재시도는 보관 입력의 값(1번과 동일).
6. 원본 광산 삭제 → DELETED, 이력 조회와 재시도 가능.

원본 보존은 수락 시험 전체에서 경로 목록 · 크기 · `mtime_ns` · 내용 해시의 전후 비교로 확인한다(공유 세션 광산은 세션 종료 시 생성 직후 상태와 다시 비교). 원본을 일부러 바꾸는 시험은 수정 시각까지 보존한 사본에서만 한다.

### 25.7 커밋 전 독립 검토와 보완

커밋하기 전에, 결론을 알려 주지 않은 별도 읽기(독립 검토)에 새 제품 코드를 맡겼다 — 계약 10개 항목만 주고 실패 시나리오를 요구했다. 탐침 19개를 실제로 돌린 결과 **결함 14건**이 보고됐다. 원본 광산에 쓰는 경로, 게시된 결과의 유실, 중복 실행은 없었다. 13건을 고쳤고 1건(4번)은 계약 결정이라 한계로 적었다. 각 수정에는 회귀시험을 붙였고, 검토 전 제품 코드로 되돌려 돌리면 **16건이 실패**한다(부하 시험 1건은 비결정적이라 통과; 아래 1번).

| # | 확인된 것 | 고친 것 · 시험 |
|---|---|---|
| 1 | 방금 끝난 실행이 QUEUED로 보일 수 있었다 — 조회가 최종 기록과 진행 기록을 잠금 두 번으로 따로 읽었다 | `RunExecution.state()`가 한 잠금에서 진행 **또는** 최종 기록을 준다. `test_a_run_is_seen_in_one_look_*`(FAST), 실행 20건을 스레드 4개가 지켜보는 `test_b03_a_run_that_has_ended_is_never_shown_as_waiting` |
| 2 | 최종 기록 게시가 실패하면 이 프로세스는 SUCCEEDED로 답하고 재시작 뒤에는 FAILED가 됐다. 재게시도 없었다 | 최종 기록을 게시하지 못한 실행은 이 프로세스에서도 FAILED / STORAGE_FAILED(게시된 케이스 보존)이며, 그 기록을 실행 뒤 · 다음 변경 요청 전 · 종료 시 다시 게시한다(`settle`; 조회는 쓰지 않는다). 디스크에 이미 있는 기록은 그대로 채택한다. `test_b06_a_final_record_that_cannot_be_published_*`, `test_b06_a_complete_run_whose_final_record_*` |
| 3 | 저장소를 잡지 못하면 **응용 프로그램 전체가 시작되지 않았고**, 지연 시작 경로에서는 원인이 사라져도 503이 고정됐다. 회수 중 파일 시스템 오류가 나면 남은 실행이 그 프로세스가 끝날 때까지 방치됐다 | 수명 주기가 실패를 기록만 하고 계속 시작한다. 소유 시도는 요청마다 다시 하며, 회수는 다음 시작에서 이어 간다. `test_b05_a_store_that_cannot_be_taken_*`, `test_b05_a_dead_run_is_ended_whatever_*` |
| 4 | 유효한 정의(일정 배율이 1보다 매우 작은 케이스)가 케이스 하나로 작업자를 오래 점유한다(검토의 탐침: `miningRate` 1e-6에서 150초 넘게 계산 중). 케이스 도중에는 취소 · 종료가 듣지 않는다 | **고치지 않았다.** 배율 범위 `(0, 10]`은 지시서와 기존 What-if의 계약이고 비용 자체는 기존 단건 경로에도 있다. 하한을 두거나 평가기에 예산을 두는 것은 계약 변경이라 Park의 결정으로 남긴다(§25.8, 규칙 237 (n)) |
| 5 | 종료와 실행 등록이 겹치면 500이 나고, 저장소 소유를 놓은 뒤에 실행이 디스크에 등록됐다 | 등록은 종료가 잡는 잠금 안에서 다시 판정한다(503, 아무것도 쓰지 않음). 종료는 진행 중인 정의 게시가 끝난 뒤 소유를 놓는다. `test_b05_a_server_that_is_stopping_registers_nothing_more` |
| 6 | 정의 검사가 상한 판정 전에 값 목록을 제곱 시간으로 훑었다 | 크기(축 수 ≤ 9, 조합 수 ≤ 상한)를 먼저 판정하고 중복은 한 번 훑는다. `test_b02_a_request_is_refused_for_its_size_*` |
| 7 | 엔진 커밋: 다른 저장소 아래에 설치된(무시된) 패키지가 그 저장소의 HEAD로 기록될 수 있었고, `git status`가 체크아웃의 인덱스를 다시 썼다 | 패키지가 그 체크아웃에서 **추적되는** 경우만 인정하고 `--no-optional-locks`로 묻는다. `test_the_commit_of_the_code_*` |
| 8 | `progress.json`이 읽히지 않는 죽은 실행은 영영 회수되지 않았다 | 진행 기록은 시각 두 개만 주므로 없으면 없는 대로 마감한다. `test_b05_a_dead_run_is_ended_whatever_*` |
| 9 | `execute()` 밖으로 예외가 나가면 실행이 RUNNING으로 남아 대기열 자리를 계속 차지하고 조회가 500이었다(찾아낸 유발 조건: 차이값 overflow) | 실행기 자체 오류는 FAILED / INTERNAL_ERROR로 마감한다. 유한하지 않은 차이는 없는 값이다. 끝내 마감하지 못한 실행은 이 프로세스가 놓는다(경고 표시, 다음 소유자가 회수). `test_a_run_always_ends_*`, `test_a_difference_that_is_not_a_number_*`, `test_b06_a_run_that_could_not_even_end_*` |
| 10 | 커서가 가리키던 기록을 못 읽게 되면 목록이 조용히 빈 마지막 쪽으로 끝났다 | 커서는 `(createdAt, id)` 순서의 **위치**다. `test_b02_*_the_pages_of_the_list` |
| 11 | 수명 주기가 의존성 재정의로 받은 서비스를 닫았고, 닫힌 서비스가 다시 저장소를 잡았다 | 응용 프로그램은 자기가 만든 서비스만 닫고, 닫힌 서비스는 닫힌 채로 있다. 3번과 같은 시험 |
| 12 | 케이스 상한 설정에 위 한계가 없었다(결과 파일명은 네 자리 순번) | 설정 상한 9999. `test_the_case_limit_is_bounded_*` |
| 13 | 잠금의 모든 오류를 '다른 프로세스가 소유'로 답했고, `fcntl`이 없는 플랫폼에서는 잠금 없이 소유를 줬다 | '다른 프로세스가 소유'는 잠금의 답 하나뿐이다. 그 밖은 오류이며 잠금 없는 소유는 없다. `test_b05_a_lock_that_cannot_be_asked_for_*` |
| 14 | 실행 중 취소가 접수된 뒤 진행 기록 쓰기가 실패하면 500이었다 | 취소는 접수된 그대로다. `test_b03_a_cancellation_is_accepted_even_when_*` |

보완 뒤 다시 확인한 것: 경계 검사 문제 0건(쓰기 함수 101개 · 위반 18건 · 순환 4개 그대로), 40건 대조 EQUAL, 재시작 데모 PASS. §25.5의 측정값은 보완 전 제품 코드에서 잰 것이다 — 보완은 케이스 계산 경로를 바꾸지 않았다(상태 조회 · 종료 · 회수 · 정의 검사 순서 · 엔진 커밋 조회).

### 25.8 하지 않은 것 · 남은 판단 · 되돌리기

- **배율 하한 → 계산량 예산으로 결정됨(§25.9)** — 최초 제출 때는 판단을 요청한 항목이다. 일정 배율이 1보다 매우 작으면 평가 한 번이 매우 길고(L, `miningRate` 1e-4 1.68초 · 1e-5 16.25초 뒤 `OverflowError`) 그 케이스가 하나뿐인 작업자를 점유했다. Park의 결정: 배율 범위 `(0, 10]`은 그대로 두고 실험 실행에 계산량 예산을 둔다. 구현과 측정은 §25.9.

- 범위 밖: 후보별 설계 재생성과 실험 화면 · 내보내기(PR 2), 자동 순위 · 추천 · 최적화, E2 동시 투입 한도를 배율로 쓰는 것, 외부 시뮬레이터, 작업 프로세스 분리와 동시 실행 2개 이상, DB · 브로커.
- 저장소는 아무것도 지우지 않는다. 중단된 게시가 남긴 `.tmp-*` 디렉터리와 어떤 기록도 가리키지 않는 바이트는 읽히지 않지만 남는다(수거 기능 없음). `progress.json`은 `final.json` 옆에 남고 최종 기록이 있으면 읽지 않는다.
- 한 프로세스 소유는 같은 호스트 · 같은 파일 시스템의 권고 잠금이다. 네트워크 볼륨을 공유하는 여러 호스트는 보장하지 않는다.
- 조회 시 `inputs.state`는 존재와 크기만 본다. 다이제스트는 실행이 복원할 때 확인하며, 크기가 같은 변조는 그때 발견되어 평가 0회로 FAILED / INPUTS_DAMAGED가 된다.
- 정적 쓰기 권한 표는 '누가 쓰기에 닿는가'를 고정하고 '어디에 쓰는가'는 고정하지 않는다. 이 한계는 시험 하나로 적어 두었고 실행 중 쓰기 감시와 원본 전후 비교가 맡는다.
- 재시작 데모 스크립트는 E2 기준 저장소가 필요해 CI에서 실행하지 않는다. 같은 동작의 CI 시험은 `test_experiment_process.py`다.
- 되돌리기: 신규 실행을 먼저 막고(서버 종료 시 진행 중 실행은 FAILED / SERVER_STOPPED로 마감된다) 이 PR을 되돌리면 라우트 6개가 사라질 뿐 광산 데이터의 변환 · 삭제는 어느 방향에도 없다. `<data>/experiments/`는 그대로 남으며 지우지 않는다. `analysis_service.py`의 캡처 분리는 실시간 경로의 응답을 바꾸지 않는다(기존 A2 · A1-09 시험과 40건 대조).

### 25.9 PR #69 독립 검증(HOLD) 보완 — 69-01 … 69-04와 계산량 예산

독립 검증 보고서(2026-12-29)의 판정은 HOLD였다: 기준값 40건 · 원본 84개 파일 보존 · #68 경계 · 백엔드 시험은 통과, 결함 4건(69-01 … 69-04)과 설계 의견 1건(계산량 예산). Park의 지시: 네 건을 같은 PR에서 고치고, 첨부한 재현 스크립트로 수정 전후를 확인하고 정식 회귀시험에 넣는다. 일정 배율은 기존 계약을 유지하고 계산량 예산을 둔다. PR 2와 머지는 보류.

**재현(수정 전, `23d5d45`).** 리뷰어의 스크립트를 고치지 않고 저장소 밖 사본으로 실행했다 — `PYTHONPATH=backend/src python MineGen_AI_PR69_Probes.py --store <E2 store>`, 종료 코드 1.

| 항목 | 수정 전 출력 | 판정 |
|---|---|---|
| cold | `services 2`, 요청 `[(503, None), (201, …)]`, 이후 재시도 3건 모두 503 | false |
| snapshotId | 조회 200, `scenarioId` L · `snapshot.scenarioId` C2인데 `source.relation: SAME`. 재시도 SUCCEEDED, 종료일 14,248.139528 / 14,182.962934(C2의 값) | false |
| factors | 이전 실행의 2번 행이 `factors 1.4` 옆에 `outcome.factors 1.2`. 재시도 SUCCEEDED, 1.4로 계산(803.841425일) | false |
| version | `evaluation-v0`으로 바꾼 실험의 재시도 SUCCEEDED | false |
| restored | 원래 기록으로 되돌리면 원래와 같은 결과 | true |

**수정 후.** 같은 스크립트, 같은 명령: 다섯 항목 모두 true, 종료 코드 0. 스크립트는 한 글자도 바꾸지 않았다(저장 형식은 바뀌었지만 스크립트가 고치는 세 필드와 서비스 공급 함수의 이름은 그대로다).

**원인과 수정.**

| # | 원인 | 수정 |
|---|---|---|
| 69-01 | `lru_cache`는 캐시가 빈 것을 본 호출자마다 함수를 실행하고 결과 하나만 남긴다. 첫 요청 둘이 서비스를 둘 만들었고, 남지 않은 쪽이 저장소 잠금을 잡으면 이후 모든 요청이 받는 쪽은 프로세스가 끝날 때까지 503이었다 | `api/deps.py`: 잠금 안에서 다시 확인하고 한 번만 만든다. 만드는 것만으로는 디렉터리가 생기지 않는다(실험을 쓰지 않는 앱은 그대로). `close_experiment_service()`가 그 프로세스의 **그** 인스턴스를 닫고(작업자 · 잠금) 잊으며 수명 주기가 호출한다. 재시도 반복이나 파일 잠금 제거가 아니다 |
| 69-02 | 저장소는 기록 하나하나의 형식 · 스키마 · 경로의 식별자만 확인했다. 실험이 가리키는 캡처가 **그 실험의 캡처인지**는 아무도 보지 않았다 | 실험 기록에 캡처 기록 전체의 SHA-256(`snapshotDigest`)을 둔다. 읽을 때마다 캡처 기록의 다이제스트 · `scenarioId` · `contentId` · 통화 · 보관 크기 · provenance의 시나리오를 실험과 대조한다. 다른 광산 · 같은 광산의 다른 리비전 · 같은 내용의 두 번째 캡처 모두 걸린다. 같은 내용의 보관 바이트 공유(중복 제거)는 그대로다 |
| 69-03 | 저장된 정의를 스키마만 보고 믿었고, 실행의 행을 **현재** 실험 정의로 만들었다 | 정의를 읽을 때 다시 검증한다(`definitions.verify`: 아홉 숫자에서 `caseId` 재계산, 순번, 중복, 기준 케이스 하나, 축의 곱 — 크기 먼저). 실험 기록에 정의 다이제스트를 둔다. 실행 기록은 등록 당시 정의의 **사본**을 갖고, 저장된 결과는 그 사본의 케이스(순번 · 배율 · 기준 표시 · 결과가 말하는 배율)와 대조한다. 조회 화면(`run_view`)은 실험 기록을 아예 받지 않는다 |
| 69-04 | 저장된 `evaluationContract`를 기록만 하고 읽지 않았다 | 실험 기록과 재시도 부모 실행의 계약을 현재 엔진이 평가하는 계약 집합과 대조한다. 모르는 계약은 읽기 전용(조회 200 + 경고, 실행 · 재시도 409 `EXPERIMENT_CONTRACT_UNSUPPORTED`). 엔진 커밋만 다른 경우는 계약 위반이 아니다 — 허용하고, 새 실행에 그 커밋을 기록하며, 재시도 조회에 두 커밋을 알린다 |

판정은 한 곳에 있다: `experiments/integrity.py`(순수 함수 — 기록을 받아 어긋난 점의 목록을 준다)와 서비스의 단일 경로 `ExperimentService._bound`. 어긋나면 어디서나 같다 — 조회는 저장된 그대로 + `integrity: DAMAGED`와 사유, 자기 것으로 확인되지 않은 캡처에서는 아무것도 파생하지 않음(`source.relation` · `inputs.state` UNKNOWN), 실행 · 재시도는 실행 기록 · 대기열 · 평가가 생기기 **전에** 409 `EXPERIMENT_RECORD_DAMAGED`, 이전 실행은 자기 기록(정의 사본 · `scenarioId` · `snapshotId` · `contentId`)으로 경고와 함께 읽힌다. 아무것도 고쳐 쓰지 않는다. 죽은 실행의 회수는 실행 기록만으로 한다(실험 기록이 깨져도 마감된다).

**계산량 예산.** 평가 한 번에서 배율에 따라 한없이 커지는 양은 현금흐름 구간 수 하나다(일정 배율이 작으면 광산 수명이 늘고, 원장 · 할인 · IRR 탐색이 모두 구간 수에 비례한다). 이 수는 원장을 만들기 전에 알 수 있으므로 **그 지점에서** 판정한다(`EvaluationBudget.charge`, `evaluate_what_if`의 `economics_ledger` 직전). 시계도, 계산 중인 채 남는 스레드도 없고, 어느 장비에서나 같은 답이다.

측정(E2 기준 저장소, 케이스 하나의 구간 수):

| 광산 | 기준 | 3 × 3 최대 | `miningRate` 0.5 / 0.25 / 0.1 | 두 일정 배율 0.1 |
|---|---|---|---|---|
| L | 37 | 46 | 38 / 41 / 50 | 356 |
| C1 | 1,095 | 1,143 | 1,274 / 1,631 / 2,704 | 2,821 |
| C2 | 475 | 523 | 654 / 1,012 / 2,084 | 2,202 |
| R | 1,378 | 1,459 | 1,681 / 2,287 / 4,107 | 4,314 |

L에서 구간 수와 평가 시간: 184개 0.100초 · 532개 0.107초 · 1,525개 0.225초 · 3,015개 0.423초 · 5,002개 0.694초 · 7,485개 1.032초 · 14,934개 1.997초 — 구간당 약 0.13 ms에 재일정 약 0.05초. 리뷰어가 잰 구간 수(1 → 37, 0.01 → 184, 0.001 → 1,525, 0.0001 → 14,934)와 같다.

기본값: 케이스당 20,000(측정된 최대 4,314의 4.6배, 한 코어 약 3초), 실행당 500,000(`MINEGEN_EXPERIMENTS_CASE_BUDGET` · `MINEGEN_EXPERIMENTS_RUN_BUDGET`). 실행을 등록할 때 `RunRecord.budget`에 기록하고 그 뒤로는 그 실행의 것이다. 케이스가 받는 한도는 `min(케이스 한도, 실행 한도의 남은 양)`. 넘으면 그 케이스는 `execution: ERROR` · `error {code: EVALUATION_BUDGET_EXCEEDED, stage: BUDGET, needed, limit, scope: CASE | RUN}` · 결과 없음 · 사용량 0이고 **실행은 다음 케이스로 간다**. 예산 20,000에서 L의 `miningRate` 1e-5는 149,020개가 필요해 0.086초에, 1e-7은 14,898,524개가 필요해 0.046초에 거절된다(예산이 없던 때: 1e-5에서 16.25초 뒤 `OverflowError`). 취소 확인 지점은 그대로(케이스 사이)이고 거절된 케이스는 원장을 만들지 않고 곧바로 작업자를 돌려준다.

바뀌지 않은 것: 배율 범위 `(0, 10]`과 정의 검사, 예산 없이 부르는 평가(실시간 What-if · 민감도), 평가 계약 `evaluation-v1`. 예산이 세지 않는 것: 원장 앞의 메모리 내 재일정(광산의 작업 수가 정하고 배율과 무관, L 약 0.05초).

**API · 기록의 변화(모두 추가).** `ExperimentView.integrity {state, problems}` · `newRuns {allowed, code, reasons, budget}`, 목록 항목의 `integrity`, `inputs.state`의 `UNKNOWN`, `RunView.scenarioId · snapshotId · contentId · budget · workUnits`, `cases[].workUnits`, `error.needed · limit · scope`(`stage: BUDGET`), 오류 코드 `EXPERIMENT_CONTRACT_UNSUPPORTED`(409). 기록: 실험에 `snapshotDigest` · `definitionDigest`, 실행에 `scenarioId` · `contentId` · `snapshotDigest` · `definition`(사본) · `definitionDigest` · `budget`, 결과와 최종 기록에 `workUnits`. 저장 형식 이름은 `experiment-store-v1` 그대로다 — 이전 모양으로 머지된 빌드가 없다. 이 PR의 앞선 커밋이 쓴 저장소는 검증에 걸려 409 `EXPERIMENT_RECORD_DAMAGED`로 답한다.

**시험.**

| 무엇 | 어디 | 수 |
|---|---|---|
| 광산 없이: 서비스 하나(동시 첫 호출 8개) · 닫을 때 잠금 반환, 실험 ↔ 캡처, 저장된 정의의 재검증(스키마가 통과시키는 변조 14종 · 10^27 조합의 축), 실행의 정의 사본, 결과 ↔ 케이스, 최종 기록, 계약과 엔진 커밋, 평가 안의 예산(경계 포함 · 원장 전 거절) · 실행의 예산(다음 케이스 진행 · 실행 한도 공유 · 취소 지점) | `test_experiment_integrity.py` (FAST) | 51 |
| 실제 광산 · API: 리뷰어의 변조 4종과 그 이상 — 다른 광산의 캡처, 같은 광산의 다른 리비전, 같은 내용의 두 번째 캡처(바이트 공유 유지), 바뀐 정의(식별자까지 다시 계산한 경우 · 전부 다시 계산한 경우 포함), 실행 기록 · 결과 · 최종 기록의 변조, 모르는 계약 · 부모 실행의 계약 · 다른 엔진 커밋, 예산 아래의 일정 배율과 실시간 What-if | `test_experiment_records_api.py` (FULL) | 6 |
| 실제 서버 프로세스: 빈 저장소에서 동시 첫 요청 2건 → 201 · 200 같은 ID, 이후 생성 · 실행 · 취소, 종료 뒤 잠금 반환, 재시작 뒤 같은 키 → 같은 ID. 끼어들기 조정판(별도 인터프리터)과 조정 없는 판 | `test_experiment_process.py::test_69_01_*` (FULL) | 2 |

거절된 요청마다 평가 0회와 저장소 파일 무변화(경로 · 크기 · `mtime_ns`)를 함께 확인한다. 기존 시험 가운데 기대값이 바뀐 것은 하나다 — `test_a04_the_record_of_one_mine_over_the_kept_bytes_of_another_is_never_evaluated`: 캡처 기록을 고친 아홉 경우가 전에는 실행을 등록한 뒤 복원 단계에서 FAILED / INPUTS_DAMAGED(평가 0회)였고, 이제는 등록 전에 409(평가 0회 · 등록 없음)다. 복원 단계의 검사는 그대로 두었고 기록을 직접 넘겨 따로 확인한다(두 번째 방어선). 나머지 변경은 호출 형태(실행기 · 조회 함수가 실험 기록을 받지 않음)와 새 필드다.

수정 전 코드(`23d5d45`)에서 새 프로세스 시험 2건: 조정판은 `servicesBuilt 2`, 응답 201 · 503. 조정 없는 실제 서버 판도 201 · 503 — 2건 모두 실패. 변이 검사: 이번 보완의 판정 28곳을 한 곳씩 되돌려 해당 시험을 실행 — 28곳 모두 시험이 실패(생존 0), 작업 트리 무변화.

**측정(L, 3 × 3 실험, 보완 전 `23d5d45` → 보완 후, 두 번씩).** 정의 생성 0.22초 → 0.22초. 9건 실행 0.95 – 1.04초 → 0.97 – 1.05초. 실험 조회 6.7 → 8.6 ms, 실행 조회 4.3 → 5.3 ms, 목록(5건) 6.6 → 10.5 ms(항목마다 캡처 기록을 읽어 대조한다). `run.json` 458 → 3,838 B(정의 사본 9건), `experiment.json` 3,750 → 3,882 B. 실행 한 건의 크기 추정에 케이스당 1,024 B를 더했다.

**다시 확인한 것(보완 뒤).** 40건 대조 EQUAL(정확히 일치), 원본 84개 파일 무변경, 지시서 표와 일치. 재시작 데모 PASS(25개 확인). 경계 검사: 파일 229 · 내부 참조 982(즉시 964) · 소유자 26 · 위반 18(6쌍) · 순환 4 · 쓰기 함수 101 — 예외 추가 없음, 새 쓰기 함수 없음, 평가 경계 도달 168개 함수 / 24개 파일, 문제 0건. 공개 평가 진입점의 이름은 12개(`EvaluationBudget` · `EvaluationBudgetExceededError` 추가).

**한계.** 기록 대조는 서명이 아니다 — 실험 기록 · 다이제스트 · 식별자를 일관되게 다시 쓰면 그것은 다른 실험이며, 그 실험으로 실행되고 이전 실행은 그 실험의 것이 아니라고 구분되어 재시도되지 않는다. 실시간 What-if에는 예산이 없다(기존 계약 그대로: 매우 작은 일정 배율은 전과 같이 오래 걸린다). 후보별 설계 재생성과 화면(PR 2)은 이 보완에 섞지 않았다.

## 26. Phase 24 PR 2 — 설계 후보 재평가와 실험 작업공간 (phase24/design-comparison, base main `580023c`)

지시서 `MineGen-AI · Phase 24C + 24D 통합 개발 지시서`를 하나의 PR로 구현했다. 규칙은 CLAUDE.md 238, 구조는 `docs/architecture.md` "Design experiments", API는 `docs/api.md` "Design experiments and run export", 수락 시험 위치는 `docs/verification.md`에 있다. 이 절은 무엇을 확인했고 무엇을 측정했는지, 그리고 하지 않은 것을 기록한다.

### 26.1 선행 확인과 커밋

- PR #69 머지 커밋 `580023c`의 main CI는 FULL frontend · FULL e2e · FULL backend · Release Authority 모두 성공이었다. 그 커밋에서 브랜치를 만들었다.
- 구현 전에 base 코드만으로 격리 가능성을 확인했다(다섯 파일을 시각 보존 복사한 별도 루트에서 기존 서비스를 순서대로 호출): L의 순위 1 · 3 후보가 독립 기준 JSON의 두 설계 사례와 일치했다. 새 계산식 없이 기존 서비스만으로 재설계가 가능하다는 근거다.
- 커밋은 아홉이다(⑤ · ⑥ · ⑦은 26.7 — 최종 검증 중 수동 흐름 · 독립 검토 · 게이트가 찾은 것의 수정. ⑧ · ⑨는 26.8 — PR을 연 뒤 독립 검증이 지적한 70-01 · 70-02의 보완과 그 문서). ① 설계 실험의 계약과 PR #69 기록 호환 ② 후보별 전용 루트 재설계와 기준 대조 ③ 실험 작업공간(이력 · 정의 · 실행 관리 · 비교 화면) ④ 설계 기능 스위치 · 브라우저 수락 시험 · 문서. 지시서의 ③ · ④ 구분과 달리 비교 화면은 ③에 넣었다(실험 화면이 비교 화면을 직접 포함하므로 ③ 단독으로 빌드되게 하기 위해서다). 중간 커밋은 개별 게이트를 돌리지 않았고 최종 SHA만 전체 검증했다.

### 26.2 구현

| 영역 | 내용 |
|---|---|
| 종류 | `LAYOUT_CANDIDATE` 추가. `WHAT_IF`는 요청 · 상태 코드 · 저장 기록 · 응답이 바이트 단위로 그대로다(`tests/fixtures/phase24/pr69` — PR #69 코드가 쓴 저장소를 그대로 읽고 다시 실행). 종류별 모델을 따로 두었고 WHAT_IF 기록 · 응답에 필드를 추가하지 않았다. |
| 정의 | 같은 카탈로그의 후보 정확히 두 개와 명시 기준. 케이스 식별값 = 종류 + 설계 입력 ID + 카탈로그 SHA-256 + 후보 ID. 순서 · 기준 · 라벨과 무관하다. 부적합 후보는 이름을 들어 거부하고 1순위로 바꾸지 않는다. |
| 캡처 | `scenario.json` · `arrays.npz` · `derived/world.json` · `derived/layout_v2.json` · `economics.json` 다섯 파일을 한 번 관측, 요청이 지정한 두 리비전과 대조, 보관 직전에 다시 관측. 수갱 선언 · 카탈로그 미성공은 422로 거부한다. |
| 재설계 | 후보마다 `<data>/experiments-work/<runId>/<nnnn>-<token>/scenarios/<sid>/` 전용 루트. 보관 바이트를 기록된 `mtime_ns`로 복원한 뒤 기존 서비스를 기존 순서로 호출한다: 활성화 → 레벨 → 네트워크 → capability → 생산 → 일정 → 캡처(규칙 236) → 기본 평가. 원본으로의 링크 · 전역 설정 전환 · 자기 서버 호출 · 수식 복제가 없다. 후보는 한 번에 하나, 끝나면 루트를 지운다. |
| 실패 격리 | 단계 실패는 그 후보의 `ERROR`(단계 기록)이고 다른 후보는 단독일 때와 같다. 보관 입력 손상은 실행을 멈춘다. 취소는 단계 사이에서만 받아들이고 중단된 후보의 결과는 남기지 않는다. |
| 내보내기 | `GET /experiments/{id}/runs/{runId}/export?format=csv\|json` — 종료된 실행 하나 전체를 저장 기록만으로. 실행 중이면 409. 고정 열, 단위 포함, 결측은 빈 칸과 사유, 수식 실행 방지. |
| 스위치 | `MINEGEN_EXPERIMENTS_DESIGN_ENABLED=0` — 새 설계 정의 · 실행 · 재시도를 403으로 거부. 저장된 기록의 조회 · 내보내기와 WHAT_IF는 그대로다. |
| 화면 | 6 분석 리본과 탭 줄에 `실험 / Experiments` 진입점 하나. 광산 없이도 열리는 유일한 분석 탭이며, 열어도 단계가 완료되지 않는다. `frontend/src/experiments/`는 탭을 처음 열 때 받는 별도 청크다. |

### 26.3 수락 시험

C01–C06과 D01–D06의 위치와 계층은 `docs/verification.md` 표에 있다. 브라우저 시험(`backend/tests/test_shell_e2e.py`의 세 시험)은 실제 서버에서 입력 고정 → 실행 → 조회 → 파일 저장을 수행하고, 응답 유실 · 늦은 응답은 요청 가로채기로 결정적으로 재현한다. 개발 중에 시험이 실제로 잡아낸 것:

| 발견 | 조치 |
|---|---|
| 실험 청크가 포맷 함수 다섯 개 때문에 차트 청크(약 392 kB)를 함께 받았다 | 실험 전용 읽기 함수를 두고 Analysis 쪽과의 일치를 시험으로 고정. 실험 청크는 진입 청크만 가져온다 |
| 실행 중에 자동으로 열린 행(기준)이 완료 뒤에도 그대로였다 | 사용자가 고르기 전까지는 열린 행이 실행을 따라간다 |
| 실행 등록 응답 직후 목록 갱신 전의 짧은 틈에 두 번째 실행이 가능했다 | 등록한 실행이 실험 목록에 나타날 때까지 실행 버튼을 잠근다 |
| 진행 중 실행의 상태가 `RUNNING`이어도 목록의 요약이 오래되어 "다시 실행"이 열려 있었다 | 열린 실행의 상태를 함께 본다 |
| 산점도 눈금이 좁은 범위에서 같은 글자로 찍혔다 | 눈금 간격에 필요한 소수 자릿수로 표기 |

### 26.4 기준 자료 40 + 2건 대조

기준 JSON(`MineGen_AI_Phase24_Reference.json`, SHA-256 `4d642e17…91b8f`)은 프로그램 밖에서 받은 자료이며 저장소에 넣지 않았고 어떤 스크립트도 쓰지 않는다. 배율 40건은 PR 1의 명령으로, 설계 2건은 이번에 추가한 `scripts/phase24_reference.py design` / `design-reference` / `design-selftest`로 대조한다. 설계 2건은 정순 · 역순 · 기준 교체의 세 실행에서 후보 ID로 짝지어 비교하며 판정은 EQUAL이다(L, 순위 1 `SPIRAL-n1-CCW-e+0-g0.120`과 순위 3 `SPIRAL-n1-CCW-e+0-g0.100`: 후보 3 − 후보 1 = 계획 NPV −11,967,325.63 USD, 최초 생산일 +62.748294일, 전체 종료 +177.259388일; 두 후보 모두 계획 IRR `NOT_DEFINED / MULTIPLE_SIGN_CHANGES`). 자가 점검은 심어 둔 변경 26건을 모두 검출한다. 최종 SHA에서 다시 실행한 결과는 PR 본문에 적는다.

### 26.5 측정

기준 광산 네 개(E2 최종 저장소의 L · C1 · C2 · R), 순위 1 대 순위 3, 순위 1이 기준. 같은 프로세스에서 실제 애플리케이션(FastAPI)을 통해 실행했고, 설계가 도는 동안 같은 광산의 `GET /scenarios/{id}/analysis`를 0.4초 간격으로 계속 요청했다(그래서 후보별 시간은 "동시 요청이 있는 상태"의 값이다 — L을 요청 없이 단독 실행하면 후보당 약 17–20초). 한 번씩 측정했다.

| 항목 | L (Longhole) | C1 (Cut & Fill) | C2 (PANEL_LIFT_V2) | R (Room & Pillar) |
|---|---:|---:|---:|---:|
| 입력 고정(캡처 + 보관), 초 | 0.080 | 0.082 | 0.078 | 0.074 |
| 보관 입력 크기, 바이트 | 13,023,994 | 13,022,895 | 13,023,051 | 13,023,256 |
| 실행 전체(후보 2), 초 | 44.58 | 106.86 | 152.97 | 137.97 |
| 후보 1 / 후보 3, 초 | 22.27 / 21.84 | 51.33 / 52.33 | 74.31 / 75.24 | 67.52 / 66.99 |
| … 그중 활성화(배치 탐색), 초 | 21.13 / 20.76 | 42.64 / 43.55 | 61.38 / 62.03 | 50.50 / 50.81 |
| … 생산 + 일정 + 캡처, 초 | 0.50 / 0.40 | 8.22 / 7.70 | 11.13 / 11.60 | 15.78 / 15.12 |
| 후보 전용 루트 최대 크기, 바이트 | 16,078,749 | 27,806,162 | 27,097,354 | 31,525,842 |
| 실행 뒤 작업 루트, 바이트 | 0 | 0 | 0 | 0 |
| 프로세스 최대 상주 메모리, MiB (시작 → 실행 뒤) | 133.7 → 240.6 | 129.9 → 517.2 | 129.8 → 475.3 | 129.8 → 555.6 |
| 분석 요청 지연, 평소 (중앙값 / 최대), ms | 63.6 / 118.2 | 642.9 / 751.0 | 1,130.0 / 1,236.1 | 970.6 / 1,208.4 |
| 분석 요청 지연, 설계 중 (중앙값 / p95 / 최대), ms | 78.8 / 153.0 / 302.5 | 652.5 / 963.1 / 1,606.2 | 1,164.2 / 1,767.9 / 2,508.8 | 925.3 / 1,051.2 / 2,102.7 |
| 취소 지연(활성화 시작 직후 요청 → CANCELLED), 초 | 20.10 | 20.12 | 19.56 | 18.53 |
| 원본 광산 21개 파일(크기 · `mtime_ns` · SHA-256) | 불변 | 불변 | 불변 | 불변 |

읽는 법. 시간의 대부분은 활성화(기존 `LayoutV2Search` 재실행)다. 취소는 단계 사이에서만 받아들이므로 지연은 진행 중이던 단계의 남은 길이다. 가장 긴 단계는 활성화이고, 표의 취소 지연(약 20초)은 **분석 요청을 함께 보내지 않고** 잰 값이다 — 같은 프로세스가 무거운 요청을 함께 처리하면 활성화가 길어지고 취소도 그만큼 늦어진다(아래 재측정: 20–64초). 설계는 워커 하나에서 후보를 하나씩 처리하므로 임시 디스크는 후보 하나 분량(16–32 MB)이 최대이고 실행 뒤에는 0이다. 같은 프로세스의 다른 요청은 중앙값이 거의 그대로이고 최대값이 1.7–2.6배까지 늘었다. 현금흐름 구간 예산(케이스당 20,000 · 실행당 500,000)은 설계 엔진의 시간 · 메모리 · 디스크 한도가 아니다 — 설계에는 병렬 1과 사전 공간 점검만 둔다.

재측정(PR을 연 뒤, SHA `69939c1`, 다른 작업이 없는 장비, 광산별 한 번). "부하"는 위와 같은 분석 요청(0.4초 간격)이다. 처음 표는 다른 작업과 함께 돌린 "부하 중" 측정이라 실행 전체가 10–26% 길었다. 후보별 계획 NPV는 세 측정에서 같고, 임시 디스크 최대치와 메모리도 사실상 같다.

| 항목 | L | C1 | C2 | R |
|---|---:|---:|---:|---:|
| 부하 없음 — 실행 전체(후보 2), 초 | 33.37 | 39.59 | 43.12 | 46.57 |
| 부하 없음 — 활성화(후보 1 / 후보 3), 초 | 15.49 / 15.85 | 15.32 / 15.59 | 16.28 / 16.39 | 16.19 / 16.32 |
| 부하 중 — 실행 전체(후보 2), 초 | 37.39 | 91.33 | 121.01 | 125.32 |
| 부하 중 — 활성화(후보 1 / 후보 3), 초 | 17.24 / 17.90 | 37.19 / 35.91 | 47.48 / 48.81 | 41.61 / 50.05 |
| 취소 지연, 부하 없음(활성화 시작 직후 요청 → CANCELLED), 초 | 16.78 | 17.13 | 16.72 | 18.79 |
| 취소 지연, 부하 중(같은 시점에 요청), 초 | 20.30 | 42.12 | 63.62 | 57.25 |

부하가 없으면 활성화는 네 광산 모두 15–16초다. C1 · C2 · R의 분석 요청은 건당 0.5–1초라 0.4초 간격이면 프로세스가 거의 쉬지 않고, 한 프로세스가 설계와 그 요청을 번갈아 처리하므로 활성화가 36–50초로 늘어난다. 어느 경우든 중지 요청은 즉시 접수되고(응답은 아직 `RUNNING`), 끝나면 `CANCELLED`가 되며 작업 루트는 0이다.

번들(같은 장비, `npm run build`, 최종 트리): 진입 청크 411.76 → 433.99 kB(gzip 129.03 → 136.83). 늘어난 22.23 kB는 한국어 사전 234개 항목(`ko.ts` 원본 기준 +21.9 kB)과 거의 같다. 실험 작업공간은 새 청크 85.66 kB(gzip 24.03)이고 진입 청크와 React 청크만 가져온다. Analysis 청크는 114.88 → 115.60 kB, CSS는 220.26 → 224.35 kB.

### 26.6 하지 않은 것 · 제한 · 되돌리기

- 후보는 정확히 두 개, 기준 하나. 수갱이 있는 광산은 거부한다. 후보 병렬 설계는 없다.
- 취소는 단계 사이에서만 받아들인다. 활성화가 시작된 직후의 중지 요청은 그 단계가 끝날 때 반영된다: 부하 없이 17–19초, 같은 광산의 분석 요청이 계속 도는 동안 20–64초(26.5).
- 후보의 순위 매기기 · 추천 · 최적화는 없다. 화면은 어떤 케이스도 최적 · 우승 · 추천이라 부르지 않는다. 24E(목적 지표, Pareto, 가중치)는 별도 결정이다.
- `evaluationContentId`는 같은 후보를 두 번 설계해도 같지 않다(재생성 산출물이 파일 시각에서 온 리비전을 담는다). 결과 수치는 같다. 케이스 식별값은 산출물이 아니라 요청 내용으로 만든다.
- 실험 목록은 실험별 최신 실행만 답한다(실행 수는 실험을 열면 보인다). PR #69 응답을 바꾸지 않기 위해 목록에 필드를 추가하지 않았다.
- 실험 탭은 기존 Analysis 작업공간 안에 있으므로, 탭에 가려면 기존처럼 Analysis 청크와 차트 청크를 받는다. 실험 청크 자체는 차트를 가져오지 않는다.
- 한국어 사전이 진입 청크에 있어 진입 청크가 약 22 kB 늘었다. 사전을 청크별로 나누는 것은 용어집 한 파일 원칙과 맞바꾸는 결정이라 이번에는 하지 않았다.
- 되돌리기: `MINEGEN_EXPERIMENTS_DESIGN_ENABLED=0`이면 새 설계 정의와 실행부터 막힌다. 실행 중이던 작업은 서버가 멈출 때 기존 회수 절차(다음 소유자가 FAILED / PROCESS_INTERRUPTED로 종료, 작업 루트 정리)로 끝난다. 기존 WHAT_IF 조회 · 재실행과 실험 외 기능은 영향이 없다. 이 PR 이전 버전은 새 종류의 기록을 읽지 못하지만 기록은 그대로 보존된다 — 원본 광산과 실험 기록을 지우거나 변환하지 않는다.
- 다음 단계는 Park의 수동 수락과 24E 설계 검토다. 이 PR은 머지 승인이나 다음 단계 착수 승인을 전제로 하지 않는다.

### 26.7 최종 검증 중에 찾은 것 (커밋 ⑤)

네 커밋의 최종 SHA `cebf814`에서 게이트를 돌리는 동안 세 경로가 결함을 찾았다. 모두 이 PR에서 고쳤고, 고친 뒤의 SHA에서 전체 검증을 처음부터 다시 했다.

**게이트.** `python scripts/verify.py full --frontend-only`가 `fe-prettier`에서 실패했다 — `src/api/client.ts`의 한 줄이 포맷 규칙과 달랐다(FAST에는 prettier가 없다). 포맷만 고쳤다.

커밋 ⑤의 SHA `e38b2ea`에서는 FAST(2,453건) · frontend(949건)가 통과하고 `python scripts/verify.py full --e2e-only`가 실패했다(7건 통과, 운영 번들 시험 13건이 준비 단계에서 오류). 원인은 이 변경이 아니라 브라우저 시험 하네스였다: 서버 세 개의 포트를 어느 서버도 뜨기 전에 뽑는데, 커널이 같은 빈 포트를 두 번 답해 백엔드와 운영 번들 서버가 한 주소(45101)가 됐고 번들 서버가 뜨지 못했다(하드닝 PR-1부터 있던 잠재 결함). 다시 돌려 넘기지 않고 하네스가 내준 포트를 기억해 같은 포트를 두 번 내주지 않게 했다(커밋 ⑥, 시험 파일만 변경).

커밋 ⑥의 SHA `cbaacba`에서는 FAST(2,453건) · frontend(949건)가 통과하고 e2e가 19건 통과 · 1건 실패였다: `test_d05_d06_…`이 이력 서랍 안의 초점을 30초 기다리다 실패했다. 이번에는 제품 코드, 그것도 커밋 ⑤에서 넣은 F7 수정의 결함이다. 서랍을 닫을 때 초점을 `setTimeout(…, 0)`으로 되돌렸는데, 페이지가 바쁘면 그 콜백이 사용자의 다음 동작 뒤에 도착한다 — 곧바로 다시 연 서랍에서 초점을 연 버튼으로 가져가 버렸다. 개별 실행에서는 통과하고 전체 게이트의 부하에서만 드러났다. 타이머를 없앴다: 서랍은 열릴 때 초점을 갖고 있던 요소를 기억했다가 사라질 때(레이아웃 효과의 정리) 되돌리고, 상세를 닫을 때의 행 초점은 `CompareView`의 레이아웃 효과에서 준다 — 둘 다 화면이 바뀌는 그 커밋 안에서 일어난다. 결정적 회귀시험을 넣었다(같은 턴 안에서 닫고 다시 열기 → 400ms 뒤에도 초점이 서랍 안; 수정 전 코드에서 실패). 커밋 ⑦. 그 SHA에서 전체 검증을 다시 했다.

**지시서 §9의 수동 흐름**(기준 광산 L의 복사본, 운영 번들, 한국어, 실제 브라우저)이 찾은 것:

| 발견 | 원인 | 조치 | 고정한 시험 |
|---|---|---|---|
| 한 실험에서 실행을 등록한 뒤 다른 실험을 열면 실행 버튼이 "등록 중…"으로 잠긴 채 남았다(§9의 1 → 2 순서 그대로 재현) | 등록한 실행 ID만 기억하고 어느 실험의 것인지는 기억하지 않아, 그 실행을 영영 나열하지 않는 다른 실험에서도 잠금이 풀리지 않았다 | 잠금을 그 실행의 실험에 묶었다(`model.ts::awaitsListing`) | 단위 `model.test.ts`, 브라우저 `test_d01_d02_…`(A에서 등록 → B의 첫 실행 등록 → A) |
| 결과표의 케이스 열이 41px로 눌려 제목이 한 글자씩 줄바꿈됐다(네 폭 모두 행 높이 211–240px) | 어디서나 끊길 수 있는 제목 열이, 줄바꿈하지 않는 다른 열들에 밀려 최소 폭이 됐다 | 케이스 열에 자기 폭(`min(190px, 표 상자의 45 %)`). 고친 뒤 열 203px · 행 53–67px, 210px 상자에서는 열 108px · 행 85–93px | 브라우저 `test_d01_d03_d04_…`(열 ≥ 150px, 행 ≤ 110px) |

**독립 검토**(구현 내용을 모르는 읽기 전용 검토 두 건 — 프런트엔드, 백엔드)가 찾은 것 가운데 확인된 것:

| # | 발견 | 조치 | 고정한 시험 |
|---|---|---|---|
| F2 | 실행 중인 실행이 아닌 이전 실행을 열어 둔 사이 실행이 끝나면, 아무도 그 실행을 묻지 않아 "다시 실행"이 계속 막혀 있었다 | 열려 있지 않은 실행이 진행 중인 동안에는 실험 자체를 다시 묻고, 실행 상태가 바뀌면 이력도 다시 읽는다 | 브라우저 `test_d01_d02_…` |
| F3 | 실행 등록의 응답이 유실된 뒤 화면이 그 실행을 이미 본 상태에서 "다시 실행"을 누르면, 같은 요청 키가 다시 나가 새 실행이 만들어지지 않았다 | 실행 요청의 정체에 "요청 당시 알고 있던 가장 최근 실행"을 포함한다. 응답 유실 뒤 그대로 다시 보내면 같은 키, 그 실행을 본 뒤의 요청은 다른 키 | 단위 `draft.test.ts` |
| F4 | 열려 있는 실험의 재조회가 거부(409 · 404)되면 예전 응답이 현재인 것처럼 남았고, 거부된 실행은 8초마다 끝없이 다시 물었다 | 거부를 마지막 응답 위에 알린다. 서버가 거부로 답한 실행은 자동으로 다시 묻지 않는다 | 단위 · 렌더 시험, 브라우저 `test_d01_d03_d04_…`(409 주입) |
| F5 | 다른 광산으로 옮긴 뒤 도착한 입력 고정 거부가 새 광산의 마법사에 표시됐다 | 요청한 광산이 지금 광산일 때만 표시(성공 경로와 같은 조건) | 코드 확인만(전용 시험 없음) |
| F6 | 산점도 눈금 계산이 1–2 ulp만 다른 값에서 끝나지 않았다(검토자가 실제 값으로 재현) | 분해할 수 없는 범위는 한 값으로 다루고 눈금은 덧셈 누적이 아니라 순번으로 만든다 | 단위 `model.test.ts`(재현 값 포함) |
| F7 | 서랍(이력 · 상세)이 열릴 때 키보드 초점이 들어가지 않아 Escape가 듣지 않았고, 배율 행은 배율을 바꿀 때마다 다시 만들어져 초점을 잃었다 | 서랍이 열리면 초점이 서랍으로 가고 닫히면 연 곳으로 돌아온다. 행은 위치로 식별한다 | 브라우저 `test_d05_d06_…`(스크립트로 초점을 옮기지 않고 키보드만) |
| F8 | 격자가 행을 위치로만 놓고 행의 배율이 칸의 배율과 같은지 보지 않았다 | 모든 행이 자기 배율 아래에 있을 때만 격자를 만든다(아니면 격자 없음 — 표와 산점도) | 단위 `model.test.ts` |
| F9 | 마법사가 축 3개 · 목록 24건으로 제한해 서버가 받는 정의(축 9개 · 100건)를 만들 수 없었다 | 축은 배율 수만큼, 목록은 100건까지. 케이스 수 한도는 서버가 판정한다 | 단위 `draft.test.ts` |
| B1 | 캡처 기록의 `scenarioId`가 검사 없이 전용 루트의 경로 성분으로 쓰였다. 캡처 기록과 실험 기록을 일관되게 고치고 다이제스트(단순 SHA-256)를 다시 계산하면 설계 실행의 RESTORE가 보관 파일을 **원본 광산 디렉터리에** 썼다(검토자가 실제로 재현: 캡처 뒤에 바뀐 `scenario.json`이 보관본으로 되돌아감). API만으로는 만들 수 없는 상태다 | 시나리오 ID는 디렉터리 이름 하나여야 한다(`experiments/design.py::is_directory_name`). 아니면 정합성 `DAMAGED` — 실행 · 재시도 409, 설계 0회. 워크숍 자체도 그 이름의 디렉터리를 만들지 않고(`INPUTS_DAMAGED`), 복원하는 파일마다 전용 루트 안인지 확인한다 | FAST `test_c05_a_scenario_id_in_a_kept_record_is_a_name_never_a_path`, 실제 광산 `test_c05_a_scenario_id_rewritten_into_a_path_designs_nothing_and_writes_nothing`(검토자의 재현 그대로) |
| B2 | `final.json`만 고치면(차이 · 상태 · 집계) 조회와 내보내기가 고친 값을 경고 없이 답했다 — 기존 검사는 케이스 목록 · 기준 · 총수만 보았다. PR #69의 `WHAT_IF`부터 있던 동작이고 설계 실행과 새 내보내기에도 적용됐다 | 최종 기록이 **도출하는** 모든 것(케이스별 종료 · 차이 · 집계 · 작업량 · 실행 종료 상태)을 게시된 케이스 결과에서 `build_final`로 다시 도출해 대조한다(`integrity.py::final_content_problems`). 다르면 그 실행은 409 `EXPERIMENT_RECORD_DAMAGED`(조회 · 내보내기 · 재시도). 읽을 수 없는 케이스가 있으면 그 케이스는 DAMAGED로 표시하고 총계는 판정하지 않는다. 손대지 않은 저장소의 응답은 그대로다(PR #69 저장소 시험) | FAST `test_c05_a_final_record_says_what_its_published_cases_say_or_it_is_not_the_run`(두 종류), 실제 광산 `test_c05_two_mines_…` |
| B3 | 생성 요청을 `kind`로 구분하는 합집합으로 선언해, 검증에 실패한 `WHAT_IF` 본문의 422 응답이 달라졌다(`loc`에 `WHAT_IF`가 끼고, `kind` 누락 · 오류의 종류가 바뀜). 상태 코드는 같았다 | `kind: LAYOUT_CANDIDATE`만 설계 요청으로, 나머지는 전부 PR #69와 같은 모델 · 같은 방식으로 검증한다. PR #69가 선언한 경로와 나란히 두고 13개 본문과 비 JSON 본문의 응답을 바이트 단위로 대조 | FAST `test_c04_a_what_if_body_that_is_refused_is_answered_as_before_a_second_kind_existed` |
| B4 | 기준 케이스의 저장 결과가 손상되면 다른 행의 CSV에는 수치는 있고 차이는 비어 있는데 사유가 어디에도 없었다(JSON에는 `warnings`로 있음) | 수치는 있고 차이가 없는 행은 `difference.reason`에 사유를 적는다 | FAST `test_d04_each_ended_state_…`, 실제 광산 `test_c05_two_mines_…` |
| B5 | 작업 디렉터리를 만들 수 없을 때(파일이 그 자리에 있음 · 쓰기 불가) 실행 등록이 코드 없는 500이었다 | 저장소의 디렉터리 실패와 같은 `EXPERIMENT_STORAGE_FAILED`(500), 등록 0건 | FAST `test_c03_a_work_directory_that_cannot_be_used_is_a_typed_refusal`, 실제 광산 `test_c03_a_cancellation_…` |
| B6 | 생성 단계 가운데 CAPABILITY만 `FAILED` 응답을 단계 실패로 다루지 않아, capability 검증에 실패한 후보가 평가까지 진행될 수 있었다(재현은 못 함 — 코드 경로 확인) | 다른 생성 단계와 같이 `FAILED`면 그 후보의 `ERROR / CAPABILITY_FAILED @ CAPABILITY`, 다른 후보는 단독일 때와 같다 | 실제 광산 `test_c03_a_capability_graph_that_failed_is_that_candidates_failure` |

수정 전 코드에서 새 단언이 실패하는 것을 확인했다: 잠금("REGISTERING…"), 표 열 폭(작은 시험 광산에서 72px · 행 119px), 다른 실행의 종료 미반영(30초 시간 초과), 서랍 초점(30초 시간 초과). 고치지 않은 것: 실험이 마지막으로 본 분석 탭이면 6 분석 단계를 눌러도 실험 탭이 열리고 단계가 완료되지 않는다 — "실험을 여는 것은 아무것도 완료하지 않는다"는 규칙 그대로의 동작이며, 다른 분석 탭을 누르면 완료된다.

### 26.8 독립 검증 보완 — 70-01 · 70-02 (커밋 ⑧ · ⑨)

PR #70의 CI가 통과한 뒤 독립 검증이 두 가지를 지적했다. 재현 스크립트(`MineGen_AI_PR70_Probes.py`)는 PR #69 저장소 고정 자료에서 SUCCEEDED 실행의 `run.json`을 한 곳씩 고친 뒤 JSON 내보내기 · CSV 내보내기 · 재시도를 요청하고, 고친 경우 셋 다 409를 기대한다. 보고서 본문은 이 환경에서 열리지 않아 스크립트의 조건을 수락 기준으로 삼았다.

| # | 수정 전 (`69939c1`) | 원인 | 수정 |
|---|---|---|---|
| 70-01 | `scenarioId`를 다른 광산으로, `contentId`를 다른 값으로 고치면 두 내보내기가 200으로 답하고 모든 행에 고친 값이 실렸다(경고 1건). 재시도만 409였다 | 실행 기록이 실험 기록과 다르면 "실험이 그 뒤에 바뀐 것"으로만 다뤘다(69-02 · 69-03의 결정: 실행은 자기 기록으로 읽힌다). 실행 기록 **자신이** 바뀐 경우를 구분하지 않았다 | 실행이 말하는 입력(캡처 · 시나리오 · 콘텐츠)을 그 기록이 가리키는 기록과 대조한다(`integrity.run_inputs_problems`). 실험 기록과 그 캡처가 온전하면 그것이 그 실험의 모든 실행의 입력이다. 실험이 말할 수 없으면(읽히지 않음 · 캡처 참조가 깨짐) 실행이 가리키는 캡처가 — 등록 당시의 그 캡처일 때 — 기준이다. 그것도 없고 실험이 같은 캡처를 가리키면 둘이 같은 말을 해야 한다. 어긋나면 그 실행의 조회 · 두 내보내기 · 재시도가 409 `EXPERIMENT_RECORD_DAMAGED`다. 한 필드만이 아니라 입력 필드 전부를 다른 캡처의 것으로 맞춰 고쳐도 같다 |
| 70-02 | `parentRunId`를 자기 자신이나 다른 실험의 실행으로 고치면 두 내보내기가 200(그 부모가 모든 행에), 재시도가 202로 등록되어 SUCCEEDED였다 | 부모는 재시도를 등록할 때만 확인했고, 저장된 기록의 부모는 어디서도 대조하지 않았다 | (1) 실행 기록에 있는 요청 다이제스트(실험 ID + 재시도 대상 — PR #69부터 모든 기록에 있는 값)를 다시 계산해 대조한다(`run_record_problems`). (2) 다이제스트까지 맞춰 고친 경우: 자기 자신, 그 실험에 없는 실행, 다른 입력이나 다른 정의로 등록된 실행(`run_parent_problems`), 재시도 사슬이 자기에게 돌아오는 경우를 거부한다 |

**어느 기록이 바뀌었는지가 판정을 가른다.** 실험 기록이 그 뒤에 바뀐 실행, 캡처 기록이 없어진 실행, 부모 기록이 바뀌었거나 읽히지 않는 재시도는 여전히 등록된 그 실행이다 — 자기 기록으로 읽히고 그 사실을 경고로 알린다(69-02 · 69-03의 동작 그대로). 거부되는 것은 실행 기록 자신이 등록된 기록이 아닐 때다. 거부할 때는 아무것도 평가 · 설계 · 기록하지 않고, 실험은 계속 답하며 그 실행을 목록에 넣지 않는다.

**PR #69 기록 호환.** 손대지 않은 저장소의 응답은 그대로다: PR #69 저장소 고정 자료의 세 실행은 새 검사를 모두 통과하고(요청 다이제스트 포함), 조회 응답은 PR #69 코드가 답한 문서와 키 단위로 같으며, 재시도는 새 실행으로 등록되어 끝난다(`test_experiment_pr69_records.py` 무변경 통과). 저장 형식 · 필드 · 다이제스트는 바뀌지 않았다. 한 요청에서 실행 기록은 한 번씩만 읽는다(재시도 사슬이 길어도).

**시험.** 두 종류 모두, 수정 전 실패 · 수정 후 통과.

| 단계 | 시험 | 내용 |
|---|---|---|
| FAST | `tests/test_experiment_run_records.py` (25건) | `WHAT_IF`는 PR #69 저장소 고정 자료의 복사본, `LAYOUT_CANDIDATE`는 실제 저장소 · 실제 실행기로 디스크에 만든 설계 실행(광산 없음). 검증 스크립트의 여섯 조건을 그대로 옮긴 시험, 입력 필드 한 개 · 여러 개 · 전부를 고친 경우, 캡처 기록을 지운 경우, 실험 기록이 말할 수 없는 경우, 부모를 다이제스트와 함께 · 따로 고친 경우, 사슬의 순환, 부모 기록 손상, 그리고 "다른 기록이 바뀐" 경우에 실행이 그대로 읽히는 것. 판정 함수는 기록만으로 따로 시험한다 |
| 실제 광산 | `test_experiment_records_api.py::test_70_…` | 두 광산(Longhole · Cut & Fill)을 한 저장소에 두고 Longhole 실행의 기록을 Cut & Fill의 시나리오 · 콘텐츠 · 캡처로 고침, 재시도 세 번의 사슬과 순환 |
| 실제 광산 | `test_experiment_design_api.py::test_c05_two_mines_…` | 실제 설계 실행의 기록을 같은 방식으로 고침: 조회 · 두 내보내기 · 재시도 409, 설계 0회, 저장소 · 작업 루트 무변경 |

검증 스크립트(무수정): 수정 전 `HOLD: scenarioId, contentId, selfParent, foreignParent`(종료 코드 1) → 수정 후 `PASS`(종료 코드 0). 서비스만 수정 전으로 되돌리면 새 시험 25건 중 8건이 실패한다(나머지는 판정 함수와 손대지 않은 저장소에 대한 시험이다).

**한계.** 서명이 없으므로 여러 기록을 서로 맞게 전부 고친 것은 구분하지 못한다(예: 요청 다이제스트를 다시 계산하고 같은 실험의 다른 종료된 실행을 부모로 적은 기록). 부모 기록이 읽히지 않거나 그 자체가 등록된 기록이 아닐 때 재시도는 거부되지 않고 경고와 함께 읽힌다 — 재시도 자신의 기록이 틀렸다는 근거가 없기 때문이다.


## 27. Phase 24E — 저장된 실험 결과의 목적 지표 비교 (phase24/experiment-objectives, base main `ffbd9dc`)

지시서 `MineGen-AI · Phase 24E 개발 지시서`를 하나의 PR로 구현했다. 규칙은 CLAUDE.md 239, 구조는 `docs/architecture.md` "Objectives of an ended run", API(지원 · 미지원 지표, 조건의 단위, 오류와 복구)는 `docs/api.md` "Objectives of an ended run", 수락 시험 위치는 `docs/verification.md`에 있다. 이 절은 무엇을 확인했고 무엇을 측정했는지, 그리고 하지 않은 것을 기록한다.

### 27.1 착수 조건과 커밋

- PR #70 머지 커밋 `ffbd9dc`의 main CI는 FULL frontend · FULL e2e · FULL backend · Release Authority 모두 성공이었다. 그 커밋에서 브랜치를 만들었다.
- 지시서 §1의 착수 조건 가운데 **수정된 #70의 독립 재검증 결과**와 **24C · 24D의 Park 수동 수락**은 개발 측에 전달된 기록이 없다. Park의 착수 지시("24E 개발 착수해")를 그 판단으로 받아 진행했다. 이 PR은 두 항목을 대신 확인하지 않는다.
- 구현 전에 기준 파일(`MineGen_AI_Phase24E_Reference.json`, SHA-256 `67e679ab…5bd045`)의 저장 결과 42건을 입력으로 순수 판정 초안을 돌려 기준 파일의 54개 정답과 대조했다: 불일치 0(READY 36, INSUFFICIENT 18). 이 대조는 판정 규칙을 확인한 것이고, 실제 실행에 대한 대조는 27.4다.
- 커밋은 일곱이다. ① 순수 판정과 시험 ② 검증된 조회 경로와 API ③ 실험 탭의 비교 화면과 분석 JSON ④ 기준 대조 도구 · 브라우저 수락 시험 · 문서 ⑤ 이 절(측정 기록) ⑥ 독립 검토가 찾은 것의 수정(27.8) ⑦ PR을 연 뒤 받은 독립 검증 71-01 · 71-02의 수정(27.9). ⑤의 SHA `5b96b00`에서 시작한 최종 게이트는 검토 결과가 나온 시점에 중단했고, ⑥ 뒤의 SHA `2bcff87`에서 처음부터 다시 돌려 모두 통과한 뒤 PR #71을 열었다. ⑦ 뒤의 SHA에서 다시 돌린 게이트와 기준 대조의 결과는 PR 본문에 적는다(이 문서는 그 커밋 안에 있다).

### 27.2 구현

| 영역 | 내용 |
|---|---|
| 비교 단위 | 종료된 실행 **하나**. 실행 간 · 실험 간 비교는 없다. 종료되지 않은 실행은 409 `EXPERIMENT_RUN_NOT_FINISHED`로 거부한다(부분 응답 없음). |
| 지표 사전 | 저장 결과 다섯 개: `firstProductionDay`(작을수록) · `planningNpv`(클수록) · `undiscountedNetCashflow`(클수록) · `planningIrr`(클수록, 상태가 `DEFINED`일 때만 수치) · `mineDurationDays`(작을수록). 채굴량 · 품위 · 회수율 · 희석률 · 단위 원가 · 통기 · 에너지 · 탄소 · 안전 · 지반 안정성 · 장비 가동률은 사유(`NO_COMPARABLE_RESULT_IN_RUN`)와 함께 **미지원**으로 나열하고 다른 수치로 추정하지 않는다. |
| 행 판정 | 자료 부족(`UNAVAILABLE`) → 조건 제외(`OUTSIDE`) → 적격(`ELIGIBLE`) 순서로 처음 해당하는 것. `전체 = 자료 부족 + 조건 제외 + 적격`. 결측은 0이 아니며 어떤 값도 수치로 바꾸지 않는다. 사유는 저장된 그대로(오류 코드 · 단계, 결과 상태, IRR 미정의 사유). |
| 조건 | 계획 NPV 하한(이상, 실행의 통화)과 최초 생산일 상한(이하, 일). 경계값 포함, 생략은 조건 없음, 0은 조건, 둘 다 지정하면 둘 다 만족. 어떤 지표를 고르든 적용한다. |
| 지배 판정 | 적격 행끼리, 저장된 원시값 그대로: 두 지표 모두 같거나 좋고 하나는 엄격히 좋으면 지배. 반올림 · 허용오차 · 정규화 · 기준 대비 차이 · 가중치 · 점수 · 순위 없음. 같은 값의 행은 모두 남는다. 지배된 행은 지배자를 **전부** 실행 순서로 적는다. 적격이 2건 미만이면 `INSUFFICIENT` — 아무것도 판정하지 않는다. |
| 조회 경로 | `GET /api/v1/experiments/{experimentId}/runs/{runId}/objectives` 하나. 실행을 보여 주고 내보낼 때와 같은 검증된 읽기(`ExperimentService._shown`)를 거친다. 평가 0회, 광산 읽기 0회, 쓰기 0회. 새 기록 형식 · 설정 · 작업 · 작업자 · 패키지 · 브라우저 저장소 없음. |
| 비교만의 거부 | 이 빌드가 읽지 않는 저장 형식 · 평가 계약의 실행, 캡처 기록을 읽을 수 없어 통화를 확정할 수 없는 실행은 409 `EXPERIMENT_OBJECTIVES_UNAVAILABLE`(`reasonCode`: `CONTRACT_UNSUPPORTED` / `CURRENCY_NOT_ESTABLISHED`). 실행 조회 · 이력 · 내보내기는 그대로다. 경고 문구가 아니라 기록 자체를 검사해 판정한다. |
| 질의 검증 | 서로 다른 지원 지표 두 개, 경계값은 JSON 숫자 하나(공백 · `+` · 구분 기호 · `inf` · `nan` 불가, 일수는 음수 불가), 이 질문에 없는 매개변수와 중복 매개변수는 422. |
| 화면 | 분석 → 실험 → 종료된 실행 → "목적 지표 비교"를 **사용자가 열 때만** 조회한다. 새 리본 단계 · 상시 로딩 화면 없음. 판정은 서버 응답을 그리기만 한다(방향을 라벨 외의 용도로 읽으면 실패하는 구조 시험). 조회 키에 실험 · 실행 · 두 축의 순서 · 두 조건의 값과 유무가 모두 들어가고, 화면의 질문에 대한 응답일 때만 표시하며, 화면을 떠나면 보관하지 않고, 포커스나 타이머로 다시 묻지 않는다. |
| 분석 JSON | "분석 JSON 저장"은 화면에 있는 서버 응답의 바이트 그대로다. 브라우저에서 두 번째 문서를 만들지 않는다. 입력한 조건이 적용한 조건과 다르면 저장할 수 없다. 기존 CSV · JSON 내보내기는 그대로다. |

### 27.3 수락 시험

E01–E10의 위치와 계층은 `docs/verification.md` 표에 있다. 개발 중에 시험이 실제로 잡아낸 것:

| 발견 | 조치 |
|---|---|
| 플롯에서 14px 떨어진 두 케이스 중 하나를 누를 수 없었다. 선택되지 않은 점의 선택 고리(반지름 14, 투명 선)가 옆 점의 중심을 덮고 클릭을 가져갔다(실제 브라우저 시험의 첫 실행) | 선택 고리 · 기준 테두리 · 라벨은 포인터 이벤트를 받지 않고, 점은 자기 자리(반지름 9)에서만 반응한다. 수정 전 실패하는 단위 시험 추가 |
| 화면 코드에 지표 방향의 기본값이 하드코딩되어 있었다(서버 응답 전에 "작을수록 좋음"을 표시) — 구조 시험이 검출 | 방향은 서버의 지표 사전에서만 읽는다. 응답 전에는 방향 문구가 없다 |
| 두 저장값이 "같은 수인지"를 반올림한 **문자열**로 비교해 `-0`과 `0`을 다른 값으로 표시했다 | 반올림한 수로 비교하고, 같지 않으면 원시값을 그대로 보여 준다 |
| 화면의 새 문구 66개에 한국어 항목이 없었다 — 사전 시험이 검출 | `ko.ts`에 항목 추가(실험 화면의 모든 문구는 한국어 항목이 있어야 통과) |
| 순수 판정 · 서비스 · 라우트 · 응답 조립에 고의로 넣은 변형 23개(방향 반전, 경계 포함 여부, 판정 순서, 지배자 누락, 통화 검사 생략 등) | 23개 모두 기존 시험이 실패로 검출(변형은 시험 뒤 되돌림) |

브라우저 시험에서 확인한 기존 동작 하나: 언어를 바꾸면 애플리케이션 전체가 다시 그려지므로(24E 이전부터) 열려 있던 목적 지표 비교는 닫히고, 열려 있던 실험과 실행은 다시 찾아진다. 비교 화면은 사용자가 다시 열면 같은 실행에 대해 새로 묻는다. 분석 단계를 떠났다가 돌아올 때도 같다.

### 27.4 기준 자료 42 + 54건 대조

기준 자료는 둘 다 프로그램 밖에서 받은 파일이며 저장소에 넣지 않았고 어떤 스크립트도 쓰지 않는다: Phase 24 기준(`MineGen_AI_Phase24_Reference.json`, SHA-256 `4d642e17…91b8f`, 저장 결과 40 + 2건)과 24E 기준(`MineGen_AI_Phase24E_Reference.json`, SHA-256 `67e679ab…5bd045`, 실행 아홉 개 × 질문 여섯 개 = 54개 정답). 기존 42건의 명령은 고치지 않고 그대로 실행했고, 54건은 이번에 추가한 `scripts/phase24_objectives_reference.py`로 대조한다. 커밋 ④ `f0e3983`(깨끗한 트리)에서, 그 SHA에서 새로 만든 기준 광산 네 개로:

| 명령 | 결과 |
|---|---|
| `python scripts/e2_compare_capacity.py --output-dir "$OUT"` | `verdict PASS (exit 0)` — 기준 광산 L · C1 · C2 · R 재생성(812초) |
| `python scripts/phase24_reference.py experiments --store "$OUT/store" --output "$OUT/exp.json"` | 40 evaluations on 4 mines (84 source files, unchanged: True) |
| `python scripts/phase24_reference.py reference "$OUT/exp.json" "$REF"` | 40건 `verdict EQUAL` |
| `python scripts/phase24_reference.py design --store "$OUT/store" --output "$OUT/design.json"` | 2 candidates of e1-l-longhole designed again in 3 runs (21 source files, unchanged: True) |
| `python scripts/phase24_reference.py design-reference "$OUT/design.json" "$REF"` | 2건 `verdict EQUAL`(정순 · 역순 · 기준 교체) |
| `python scripts/phase24_reference.py design-selftest "$OUT/design.json" "$REF"` | `verdict PASS` |
| `python scripts/phase24_objectives_reference.py --store "$OUT/store" --reference "$REF24E" --output "$OUT/objectives.json"` | 54 answers of 9 runs (READY 36, INSUFFICIENT 18); asking computed 0 things and changed 0 of 215 files; 54 checks of the reference held; self-test noticed 14 of 15 |
| `python scripts/phase24_objectives_reference.py --check "$OUT/objectives.json" --reference "$REF24E"` | 54 checks of the reference held |

54건 도구가 하는 일. 기준 광산의 **복사본**에 실행 아홉 개(3 × 3 격자 넷, 비용 대조 넷, L의 설계 후보 쌍 하나)를 실제로 만들고, 새 서비스로 각 실행에 여섯 질문을 API로 묻는다. 응답마다 세 가지로 대조한다: (1) 실행 조회 JSON에서 이 스크립트가 **따로 작성한** 판정으로 다시 계산한 결과, (2) 기준 파일의 정답 — 상태, 적격 · 자료 부족(저장 사유 포함) · 조건 제외, 비지배 집합, 지배된 케이스별 지배자 전부. 케이스는 배율 아홉 개나 후보 ID로 일대일 대응시키고 ID · 집합 · 순서 · 기준은 정확히, 저장 수치는 상대 1e-9 또는 절대 1e-6 이내로 본다(허용오차는 수치 재현에만 쓰고 판정에는 쓰지 않는다), (3) 자체 시험 — 응답의 복사본에 오류를 하나씩 심어 비교가 실패하는지 본다. 심은 15가지 중 14가지(X · Y 방향 반전, 응답 누락, 케이스 누락, 두 케이스 교체, 지배자 누락, READY를 INSUFFICIENT로, 한 건만 남은 케이스를 판정, 조건 제외를 적격으로, 다른 사유, 자료 부족을 조건 제외로, 기준 이동, 순서 변경, 허용오차를 넘는 수치 변경)는 검출되어야 하고 실제로 검출됐다. 나머지 하나(허용오차 **이내**의 수치 변경)는 검출되지 않아야 하며 검출되지 않았다. 기준 파일 두 개의 SHA-256은 실행 전후가 같다.

질문하는 동안 평가 · 일정 생성 · 후보 설계 · 월드 생성 · 설계 선택/활성화 · 캡처 호출은 0회였고, 광산 파일 84개와 실험 저장소 파일 131개(합 215개)의 경로 · 크기 · `mtime_ns` · SHA-256은 질문 전후가 같았다. 도구 안에서 잰 응답 시간(프로세스 내 호출): 2행 실행 30개 응답의 중앙값 10.6 ms(최대 13.3 ms, 5,154바이트), 9행 실행 24개 응답의 중앙값 12.6 ms(최대 123.7 ms, 11,006바이트).

### 27.5 측정

같은 장비 · 같은 저장소(기준 광산의 복사본, 실제 서버 프로세스 `uvicorn`, 실제 HTTP). 2행은 L의 설계 후보 두 개(순위 3이 기준), 9행은 L · C1의 3 × 3, 100행은 L의 10 × 10(굴진 속도 × 채광 속도)이다. API는 질문 세 종류(일수–NPV, 같은 질문에 두 조건, 수명–비할인 현금흐름)를 각 50회, UI는 운영 번들(1440 × 900, Chromium)에서 7회 반복했다. UI 시간은 시험 프로세스에서 "누름 → 화면에 결과가 나타남"을 잰 값이라 서버 요청과 브라우저 구동기의 왕복이 포함된다.

| 항목 | 2행 | 9행 (L) | 9행 (C1) | 100행 |
|---|---:|---:|---:|---:|
| API 처리 시간, 중앙값 (ms) | 4.9 – 5.3 | 7.0 – 7.7 | 6.9 – 7.7 | 31.5 – 37.1 |
| API 처리 시간, p95 / 최대 (ms) | 9.6 / 14.6 | 10.8 / 15.3 | 9.8 / 14.9 | 42.8 / 158.4 |
| 응답 크기 (바이트) | 5,220 – 5,490 | 11,053 – 11,235 | 10,482 – 12,325 | 113,199 – 193,745 |
| UI: 화면 열기 → 결과 표시, 중앙값 / 최대 (ms) | 89 / 107 | 87 / 97 | — | 177 / 207 |
| UI: 조건 적용 → 새 결과 표시 (ms) | 88 / 109 | 94 / 109 | — | 182 / 310 |
| UI: 표의 마지막 행 선택 → 상세 표시 (ms) | 57 / 77 | 56 / 62 | — | 83 / 98 |
| UI: 검색어 입력 → 목록 갱신 (ms) | 28 / 37 | 29 / 34 | — | 44 / 48 |

읽는 법. 응답 크기는 지배 관계의 수에 비례한다: 100행 실행에서 한 케이스가 나머지를 대부분 지배하면 지배된 행마다 지배자 목록이 길어져 약 194 kB가 된다(지배자를 전부 적는 것이 계약이다). 실험의 케이스 수 한도(100건)가 상한을 정한다. 조건으로 적격이 50건으로 줄면 113 kB다.

번들(`npm run build`, 같은 장비, 커밋 ⑥의 트리): 진입 청크 433.99 → 444.46 kB(gzip 136.83 → 140.32). 늘어난 10.47 kB는 한국어 사전 항목 93개(`ko.ts` +127줄)와 클라이언트 메서드 하나다. 비교 화면은 탭을 처음 열 때 받는 실험 청크에 들어 있다: 85.70 → 126.75 kB(gzip 24.04 → 34.18). Analysis 청크는 115.60 kB 그대로, CSS는 224.35 → 224.97 kB. 위 표의 시간과 응답 크기는 커밋 ④에서 잰 값이다 — ⑥은 조회 경로의 계산을 바꾸지 않는다(경계값 문자열 검사 한 줄과 케이스 결과의 엄격한 읽기). 커밋 ⑦(27.9) 뒤의 번들: 진입 청크 446.20 kB(gzip 140.76), 실험 청크 127.88 kB(gzip 34.53), CSS 225.01 kB — 늘어난 것은 안내 문장 네 개와 그 한국어 항목이다. ⑦도 답하는 질문의 계산은 바꾸지 않는다(답하기 전에 통화 확인 한 번).

파일 상태와 작업자 호출. 기준 대조 도구는 54개 질문을 묻는 동안 평가(`evaluate_case`) · 일정 생성 · 후보 설계 · 월드 생성 · 설계 선택/활성화 · 캡처 호출을 세고, 질문 전후로 광산 네 개와 실험 저장소의 모든 파일(경로 · 크기 · `mtime_ns` · SHA-256)을 비교한다: 호출 0회, 변경 0건(27.4). 수동 흐름에 쓴 서버에서도 100건 실행 · 설계 실행 · 조회 · 화면 조작이 끝난 뒤 L과 C1의 21개 파일이 원본 복사본과 이름 · 크기 · `mtime_ns` · SHA-256까지 같았고 작업 루트는 비어 있었다.

### 27.6 수동 흐름 (지시서 §9, 실제 브라우저 · 운영 번들 · 한국어)

Park의 수동 수락을 대신하지 않는다 — 같은 순서를 자동 구동해 화면이 답한 것을 적는다. 기준 광산의 복사본, 실행은 실제 서버가 만든 것이다.

| 흐름 | 화면이 답한 것 |
|---|---|
| 1. C1의 3 × 3 | 기본: 전체 9 · 자료 부족 0 · 조건 제외 0 · 적격 9 · 비지배 3(#3 · #6 · #9), "적격 케이스의 계획 NPV가 모두 음수입니다." 최소 NPV 0 적용: 조건 제외 9 · 적격 0 · 비지배 "판정 보류". 하한을 지우고 최초 생산 400일 이하 적용: 조건 제외 3(#1–#3) · 적격 6 · 비지배 2(#6 · #9) |
| 2. C1, 조건 초기화 후 Y를 할인 전 순현금흐름으로 | 비지배 1(#9만). 표시를 "지배됨"으로 좁혀 지배자를 숨겨도 8개 행의 판정과 상단 수치는 그대로이고, 선택한 케이스의 상세는 숨긴 지배자까지 8건을 모두 적는다 |
| 3. L의 두 후보, 순위 3이 기준 | 전체 2 · 적격 2 · 비지배 1: 순위 1(`…g0.120`, 390.1 d, USD 170,961,788)이 비지배, 기준인 순위 3(`…g0.100`, 452.8 d, USD 158,994,463)은 #1에 지배됨. 원본 광산 21개 파일은 그대로다 |
| 4. L의 3 × 3, Y를 계획 IRR로 | 자료 부족 8 · 적격 1 · 비지배 "판정 보류". 분석 JSON 저장(11,505바이트, `state: INSUFFICIENT`). 이후 같은 화면에서 광산을 열어 4D와 Walk(`RL 0 m CH 2491 m`)가 동작하고, 실험으로 돌아오면 열려 있던 실험의 결과 9행이 그대로다. 비교 화면까지의 요청 23건은 전부 GET이고, 단계 표시는 전후가 같다(분석 단계는 이 화면으로 완료되지 않는다) |

### 27.7 하지 않은 것 · 제한 · 되돌리기

- 가중합 · 종합 점수 · 비지배 집합 안의 순위 · 추천 · 자동 최적 탐색 · 자동 적용은 없다. 화면과 응답은 어떤 케이스도 최적 · 추천 · 안전하다고 부르지 않는다. 가중치와 선호를 다루려면 회수량 · 경제 가정 · 외부 제약의 비교 가능성을 먼저 정해야 한다(지시서 §9).
- 지표는 저장 결과 다섯 개, 조건은 두 개, 실행은 하나다. 광산 수명이 짧을수록 좋다는 것은 그 지표를 골랐을 때의 방향일 뿐이며, 수명이 다른 두 케이스의 생산량 · 회수가 같다는 뜻이 아니다(화면에 표시).
- 비지배는 **이 실행의 케이스들 안에서**, 고른 두 지표와 조건에 대해서만 성립한다. 실행에 없는 설계나 현장 달성 가능성에 대해서는 아무것도 말하지 않는다.
- 플롯에서 값이 거의 같은(같지는 않은) 점들이 겹치면 위에 그려진 점만 마우스로 눌린다. 모든 케이스는 표와 키보드로 선택할 수 있고, 값이 완전히 같은 케이스는 개수를 표시하고 누를 때마다 차례로 선택된다.
- 언어 전환이나 분석 단계 이탈 뒤에는 비교 화면을 다시 열어야 한다(27.3).
- 진입 청크가 한국어 사전 때문에 약 10 kB 늘었다(26.6과 같은 이유로 사전을 나누지 않았다).
- 실험 화면의 토글 버튼(눌린 상태)을 테두리 + 강조색으로 그리도록 `parts.tsx`를 바꿨다 — 24D의 보기 전환 버튼에도 같은 모양이 적용된다.
- 서명이 없으므로 여러 기록을 서로 맞게 전부 고친 저장소는 구분하지 못한다(26.8의 한계 그대로).
- 되돌리기: `ExperimentDetail.tsx`의 진입 버튼과 조회 라우트를 되돌리면 된다. 저장된 어떤 기록도 24E를 참조하지 않으므로 기존 실험 데이터를 지우거나 변환할 것이 없다.
- 다음 단계는 Park의 수동 수락이다. 이 PR은 머지 승인이나 다음 단계 착수 승인을 전제로 하지 않는다.

### 27.8 독립 검토가 찾은 것 (커밋 ⑥)

커밋 ⑤의 게이트가 도는 동안 구현 내용을 모르는 읽기 전용 검토 두 건(백엔드, 프런트엔드)을 맡겼다. 판정 자체(무작위 2만 건을 검토자가 따로 작성한 판정과 대조, 불일치 0)와 과거 응답이 섞이는 경로(조회 키 · 응답 검사 · 저장 파일)에서는 결함이 나오지 않았다. 가장자리에서 나온 아래 항목은 모두 이 PR에서 고쳤다.

| # | 발견 | 조치 | 고정한 시험 |
|---|---|---|---|
| B1 | 저장된 케이스 결과의 수치 자리에 문자열이나 불리언이 있으면(`"697172.98"`, `true`) 읽는 단계에서 수치로 바뀌어 비교 · 실행 조회 · 내보내기에 수치로 나왔다(케이스 파일과 종료 기록의 해시를 함께 고친 경우 — 해시 검사는 통과한다). 지시서 §4.2-2 "문자열 숫자를 임의 변환하지 않는다"와 어긋난다 | 케이스 결과를 **쓰인 그대로** 읽는다(엄격한 JSON 검증). 그런 결과는 DAMAGED 행이다 — 비교, 실행 조회, 두 내보내기 모두에서. 정상 기록의 읽기는 그대로다(PR #69 저장소 고정 자료와 실제 광산 실험 시험 70건 통과) | `test_experiment_objectives_api.py` `test_e04_a_text_or_a_boolean_that_is_stored_is_never_read_as_a_number`(두 종류 × 일곱 가지, 수정 전 14건 실패), `test_e04_a_number_written_as_a_whole_number_is_the_number` |
| B2 | `maxFirstProductionDay=-1e-400`이 0일로 적용됐다(음수 일수는 422여야 한다). `minPlanningNpv=1e-400`도 0으로 적용됐다 | 쓰인 값은 0이 아닌데 double로는 0이 되는 경계값을 422로 거부한다 | `test_a_question_that_is_not_one_is_422_…`에 5건(수정 전 실패), `test_a_bound_is_applied_as_it_was_written`에 0의 여러 표기와 가장 작은 양수 |
| B3 | 금액이 없는 질문(최초 생산일 대 수명)도 캡처 기록을 읽을 수 없으면 `CURRENCY_NOT_ESTABLISHED`로 거부되는데, 쓰이지 않는 `needs_currency`가 남아 있어 의도가 드러나지 않았다 | 의도한 동작이다 — 모든 응답이 케이스별 계획 NPV · 현금흐름과 음수 여부를 싣는다. 쓰이지 않는 함수를 지우고 API 문서와 시험에 명시했다 | `test_e05_a_capture_that_cannot_be_read_…`에 금액 없는 질문 2건 |
| B4 | 기록이나 디렉터리 자리에 링크가 있으면 500 `EXPERIMENT_STORAGE_FAILED`다(실행 조회와 같은 기존 동작). 거부 표에 없었다 | `docs/api.md`에 명시(코드 변경 없음) | — |
| B5 | 기록 자체의 `formatVersion`이 다르면 `CONTRACT_UNSUPPORTED`가 아니라 `EXPERIMENT_RECORD_DAMAGED`다(#69부터의 저장소 동작). 문서의 설명이 부정확했다 | `docs/api.md` 정정(코드 변경 없음) | — |
| B6 | 순수 판정에 2^1024 이상의 정수를 주면 `OverflowError`가 났다(HTTP로는 닿지 않는 경로) | 유한한 double에 담기지 않는 정수는 값이 아니다(`NOT_FINITE`) | `test_experiment_objectives.py` `test_e04_a_whole_number_too_large_for_a_double_…` |
| F1 | 눈금 간격이 2.5 × 10^k이면 축 눈금 글자가 눈금 위치의 값과 달랐다: 157.5 · 160 · 162.5 자리에 158 · 160 · 163. 지시서 수동 흐름 3(L의 두 후보)의 화면에서 실제로 나온다. 24D 산점도와 함께 쓰는 기존 함수의 결함이다 | 눈금 글자는 간격을 적는 데 필요한 소수 자릿수로 쓴다. 24D 산점도도 함께 고쳐졌다 | `readouts.test.ts`, `objectivesView.test.tsx` "a tick is labelled with the value it stands at"(고정 자료의 모든 응답 · 두 축, 수정 전 실패) |
| F2 | 비교 화면을 연 채 새 실험을 만들면 이전 실험의 축과 조건이 따라갔고, 화면을 연 채 "다시 실행"하면 실행이 끝나는 순간 화면이 저절로 열려 조회했다 | 새 실험은 초기 상태로 시작한다. 실행이 등록되거나 진행 중이면 화면을 닫는다 — 끝나도 저절로 열리지 않고 묻지 않는다 | `objectives.test.ts` 2건, 브라우저 `test_e09_…`(다시 실행 → 종료 뒤에도 결과 화면, 조회 0회 → 직접 열면 새 실행 1회) |
| F3 | 쌍 비교를 연 채 다른 분석 탭에 다녀오면 키보드 초점이 쌍 상자로 끌려갔다 | 사용자가 쌍을 열 때만 초점을 옮긴다 | 브라우저 `test_e09_…` |
| F4 | 플롯에서 키보드로 점을 선택하면 그 점이 그림의 맨 끝으로 옮겨져 Tab 순서가 선택할 때마다 바뀌었다 | 점은 실행 순서를 유지하고, 선택 표시는 버튼이 아닌 별도 층에 그린다 | `objectivesView.test.tsx` "a point keeps its place among the buttons …"(수정 전 실패) |
| F5 | 쌍을 연 행을 필터나 검색으로 가린 뒤 쌍을 닫으면 초점이 사라졌다 | 남아 있는 가장 가까운 요소로 초점을 돌려준다 | 브라우저 `test_e09_…` |
| F6 | 조건에 필요한 수치만 없는 케이스를 "축에 놓을 수치가 없어 그리지 않았다"고 표시했다(두 축 값은 있다) | "이 비교에 필요한 수치가 없어"로 정정 | `objectivesView.test.tsx` |
| F7 | 서버가 404 · 500으로 **응답한** 경우에도 "서버가 응답하지 않았습니다"라고 표시했다 | 무응답일 때만 그 문구를 쓰고, 그 밖에는 "비교 결과 대신 오류를 응답했습니다" | `objectives.test.ts`, `objectivesView.test.tsx` |

브라우저 시험에 넣은 세 단계(F2 · F3 · F5)는 해당 수정을 하나씩 뺀 번들에서 각각 실패하는 것을 확인했다: F3은 다른 탭에 다녀온 뒤 초점이 쌍 상자에 있어서, F5는 남아 있는 요소에 초점이 오지 않아(30초 시간 초과), F2는 실행이 끝난 뒤 화면이 저절로 비교 화면으로 바뀌어서. 확인 뒤 작업 트리는 수정된 상태로 되돌렸다(파일 단위 비교).

B1의 범위. 읽기를 엄격하게 한 곳은 케이스 결과를 읽는 한 지점이며 #69 · #70의 실행 조회와 내보내기도 그 지점을 거친다. 달라지는 것은 제품이 쓴 적 없는 형태의 기록뿐이다: 수치 자리의 문자열 · 불리언은 예전에는 수치로 읽혔고 이제는 그 케이스가 DAMAGED 행이 된다. 기록 형식과 정상 기록의 응답은 바뀌지 않는다.

### 27.9 PR을 연 뒤의 독립 검증: 71-01 · 71-02 (커밋 ⑦)

PR #71(HEAD `2bcff87`)의 독립 검증이 HOLD와 두 건(모두 P2)을 돌려주었다. 평가 엔진, 저장 기록, 판정 함수에서는 결함이 나오지 않았다 — 이번에도 고치지 않았다(`decide` · `dominates` · `_row` · `_missing` · `cases_of`는 `2bcff87`과 글자까지 같고, `analysis/` · 기록 모델 · 저장소 · 러너는 변경 0줄). 두 건 모두 **어떤 조건으로 비교했는지, 왜 비교하지 못했는지가 화면과 파일에서 사라지는** 경로다.

검증자의 재현 스크립트(`MineGen_AI_PR71_Probes.py`, SHA-256 `c765a908…ae08738d`, 저장소에 넣지 않음)를 고치지 않고 저장소 루트에서 그대로 실행했다 — `python -I MineGen_AI_PR71_Probes.py --store "$OUT/store"`, `$OUT`은 27.4에서 만든 기준 광산 네 개다.

| SHA | 결과 |
|---|---|
| `2bcff87`(수정 전) | `Findings: 8`, 종료 코드 1 — 71-01 다섯 건(일수 `1e-400` · `-1e-400` · `-2e-324`, 금액 `1e-400` · `-1e-400`: 화면의 해석은 값 `0` · 오류 없음, 같은 글자의 HTTP 요청은 422), 71-02 세 건(200 `INSUFFICIENT`, 사유 `NO_VALUE`, 조건의 단위 `null`) |
| 수정 뒤 | `Findings: 0`, 종료 코드 0 — 대조군(일수 `0` · `-0` · `-0.0e-400` · `400` · `4e2` · `0.01`, 금액 `0` · `-25.5` · `-0`)은 전후 모두 통과, 금액 없는 질문은 `READY` · 적격 2건, 실행 조회와 두 내보내기는 200 |

| # | 발견 | 원인 | 조치 |
|---|---|---|---|
| 71-01 | 화면의 조건 입력 `-1e-400`이 오류 없이 `maxFirstProductionDay=0`으로 요청되어 비교 대상이 6건에서 0건이 됐다(같은 글자를 API에 보내면 422). 이어서 `1e-400`을 넣으면 이미 적용한 0과 같은 질문으로 보아 "적용"이 꺼지고 이전 응답을 저장할 수 있었다 | `parseBound`가 입력을 수로 바꾸고 **한 가지 표기로 고친 뒤에** 판단했다. double이 0으로 만드는 순간 "0이 아닌 수로 적혔다"는 사실이 없어진다. 커밋 ⑥의 B2는 같은 문제를 서버에서만 막았다 — 화면은 서버가 거부할 글자를 보내지 않고 다른 글자로 바꿔 보냈다 | 입력을 **적힌 그대로** 판단한다: 지수 앞 가수에 1–9가 있는데 수로는 0이면 입력란 옆의 오류다(두 조건 모두). `0` · `-0` · `-0.0e-400`과 정상 지수 표기는 조건이고, 빈칸은 조건 없음이다. 오류가 있는 동안 버튼도 Enter도 요청을 보내지 않고, 아래의 응답은 "이전에 적용한 질문의 응답"으로 표시되며 저장할 수 없다 — 직전 적용값이 0일 때도 같다. 서버의 422는 그대로다 |
| 71-02 | 경제성 가정 없이 캡처된 광산의 실행(저장 사유 `Planning economics is not configured.`)에 금액 지표나 NPV 하한을 물으면 200 `INSUFFICIENT`였다: 모든 행이 `NO_VALUE`, 조건의 단위는 `null`. 계산되지 않은 금액이 0이 되거나 틀린 비지배 결과가 나오지는 않았다. 저장된 원인이 응답에서 사라져 무엇을 보완해야 하는지 알 수 없었다 | 캡처에 통화가 없는 경우를 "행마다 값이 없는 경우"와 같은 길로 처리했다. 커밋 ②의 순수 시험 하나가 그 동작("금액을 물으면 9건 모두 `NO_VALUE`")을 기대값으로 고정하고 있었다 | **금액은 단위가 있어야 답한다**(지시서 §4.1 "필수 단위 불명 → 24E 판정만 거부하고 사유를 반환"). 질문이 금액을 가리키면 — X · Y가 `planningNpv` · `undiscountedNetCashflow`이거나 `minPlanningNpv`가 지정되면(0 포함) — 409 `EXPERIMENT_OBJECTIVES_UNAVAILABLE`, 새 `reasonCode: ECONOMICS_NOT_CONFIGURED`, 금액에 해당하는 이름 `amounts[]`. 금액을 가리키지 않는 질문(일정 지표 둘, 일수 상한, IRR — 행마다 저장된 `NOT_CONFIGURED` 그대로)은 통화 없이 답한다. 캡처 기록을 읽을 수 없는 경우(`CURRENCY_NOT_ESTABLISHED`, 모든 질문 거부)와 구분된다 |

검증 보고서의 수정 기준 밖에서 함께 한 것:

- 통화 없는 캡처인데 결과에 금액이 들어 있는 실행(제품이 만들지 않는 상태)은 모든 질문을 `CURRENCY_NOT_ESTABLISHED`로 거부한다. 일수만 묻는 질문의 응답도 케이스별 NPV · 현금흐름을 싣기 때문이다(27.8의 B3과 같은 이유).
- 순수 모듈도 같은 선을 지킨다: `objectives_view`는 통화 없이 금액이나 그 조건을 답하느니 `ValueError`를 낸다. 그래서 위의 순수 시험 하나(`test_a_run_without_assumptions_has_no_value_of_money_and_still_answers_days`)의 기대를 바꿨다 — 일수 질문은 그대로 답하고, 금액 질문은 답하지 않는다. 기준값이나 임계값을 맞춘 것이 아니라, 검증이 결함으로 판정한 동작을 고정하던 시험이다.
- 화면. 거부 안내(한 · 영)는 원인과 다음 행동을 적는다: "이 실행의 고정 입력에는 계획 경제성 가정이 없어 금액이 저장되지 않았고 통화도 없습니다. … 지표를 최초 생산과 광산 수명으로 고르고 계획 NPV 하한을 비운 뒤 적용하십시오." 손상이 아니므로 경고색이다(다른 거부는 그대로 위험색). 통화 없는 실행의 **응답**에도 금액을 제안하지 않는 이유를 적는다(`objectives-no-economics`). 거부 상태에서 질문을 바꾸면 "아래는 이전에 적용한 질문의 응답"이라는 문장 없이 "아직 적용하지 않았습니다"만 표시한다 — 아래에 응답이 없기 때문이다.
- 화면의 기본 질문(최초 생산 × 계획 NPV)은 바꾸지 않았다. 그런 실행에서 비교 화면을 열면 거부 안내가 먼저 나온다. 실행에 따라 기본 질문을 고르는 것은 브라우저가 판단하는 일이다.

회귀 시험과 "수정 전 실패"의 확인(위치는 `docs/verification.md`):

| 시험 | 수정 전 코드에서 |
|---|---|
| `objectives.test.ts` · `objectivesView.test.tsx` — 새 시험 3건과 고친 기존 시험 2건(전체 129건) | 프런트 세 파일을 `2bcff87`로 되돌리면 5건 실패(`DAYS 1e-400: expected { value: '0', problem: null }` …) |
| `test_experiment_objectives_api.py` `test_71_02_…` 16건(두 종류의 실행) | 백엔드 네 파일을 되돌리면 3건 실패(금액 질문의 거부 × 두 종류, 통화 없는 금액). 나머지 13건은 전후 모두 통과해야 하는 대조군이다 |
| `test_experiment_objectives.py` `test_71_02_…` 3건 | 새 함수 `stores_an_amount`를 가져오므로 모듈이 수집 단계에서 실패 |
| `test_experiments_api.py` `test_review_71_02_…` — 실제 광산을 가정이 있는 채로, 다시 `economics.json`을 지우고 캡처 | 백엔드 네 파일을 되돌리면 실패(`assert 200 == 409`: 가정 없는 캡처의 `firstProductionDay` × `planningNpv`가 200으로 답함) |
| `test_shell_e2e.py` `test_review_71_…` — 운영 번들 · 한국어 · 실제 API, 가정 없이 만든 광산 | 71-01 수정만 끈 번들(입력을 수로 바꾼 뒤 판단)에서 실패: 일수 상한을 적용한 뒤 `-1e-400`을 넣어도 입력란 옆에 오류가 나오지 않아 30초 시간 초과. 확인 뒤 파일은 수정된 상태로 되돌렸다(바이트 비교) |

브라우저 시험이 하는 일. 71-01: 일수 상한을 적용한 뒤 `-1e-400` · `1e-400` · `-2e-324`를, 0을 적용한 뒤 `1e-400` · `-1e-400`을, NPV 하한에 `1e-400` · `-1e-400`을 넣는다 — 매번 입력란 옆에 오류가 나오고, 버튼은 꺼져 있고, Enter를 눌러도 요청이 0건이며, 이전 응답은 그대로이고 저장할 수 없다. `-0.0e-400`은 적용된 0과 같은 질문이라 저장되고, 저장된 파일은 서버의 `maxFirstProductionDay=0` 응답과 바이트 단위로 같다(조건 `value: 0.0`, `unit: "d"`). `-0`은 `minPlanningNpv=0`으로, `-25.5`는 그대로 요청되고 파일의 조건은 `value: -25.5`, `unit: "USD"`다. 화면이 보낸 요청 URL 전체를 모아 `e-400` · `e-324`가 하나도 없고 다섯 질문뿐임을 확인한다. 71-02: 가정 없는 광산(API로 생성, `economics.json` 없음)의 실험을 열면 기본 질문이 거부되고 원인 안내가 나온다("값 없음"이나 `NO_VALUE`는 화면에 없다). Y를 광산 수명으로 고르고 적용하면 서버의 응답 그대로 3건이 비교되고, NPV 하한 0은 다시 거부, 조건 초기화로 돌아오며, 일수 상한 0은 답한다. 저장한 분석은 서버 응답과 같은 바이트이고 통화 · 금액 · 금액 조건이 없다. 결과 화면 3행과 두 내보내기는 그대로이고, 영어로 바꿔 같은 안내를 확인한다. 시험 전후로 두 광산과 실험 저장소의 모든 파일(크기 · `mtime_ns` · SHA-256)이 같다.


## 28. main의 e2e 작업이 제한 시간에서 끊긴 일 — 제한 시간과 진행 출력 (ci/e2e-time-limit, base main `debe0e4`)

PR #71을 머지한 뒤 main의 `Verify FULL`(실행 52921881648, `debe0e4`)이 빨갛게 끝났다: `FULL e2e`가 **cancelled**, 그래서 `Release Authority`가 failure(`MISSING pytest-e2e`, `COMPONENT_SUMMARY_MISSING:components/full-e2e/verification-summary.json`, `GATE_NOT_PASSED_BY_ANY_COMPONENT:pytest-e2e`). FULL backend(54.5분)와 FULL frontend는 성공했다. 시험이 실패했다는 표시는 없다 — e2e 작업의 `timeout-minutes: 60`에서 끊겼고, 게이트는 57.1분을 돌고도 끝나지 않았다. 같은 트리는 PR 실행(`2430025`)에서 42.4분에, 개발 머신에서 1,862초에 통과했다. 측정표와 계약은 `docs/verification.md` "The browser e2e job: its time limit and what it prints"에 있고, 이 절은 무엇을 확인했는지 적는다.

### 28.1 원인

- **러너마다 걸리는 시간이 다르다.** 최근 13회 실행에서 e2e 게이트는 30.6분에서 57분 이상까지 걸렸고, 같은 트리도 러너에 따라 39.4분과 51.5분이었다(`04f89ac`의 PR 실행과 `ffbd9dc`의 main 실행). 이벤트 종류(PR · push)와는 관계가 없다 — main 실행이 30.6분 · 36.0분인 때도 있다.
- **여유가 없어졌다.** 준비 단계가 약 3분이라 60분 작업에서 게이트가 쓸 수 있는 시간은 57분이다. 브라우저 시험이 23건으로 늘면서 느린 러너의 실행이 그 안에 들어가지 않게 됐다.
- **끊긴 실행은 게이트에 대해 아무것도 출력하지 않았다.** 게이트의 출력은 로그 파일로 가고 게이트가 끝나야 한 줄이 찍히기 때문에, 57분 동안의 작업 로그가 비어 있었다. 그래서 "이 러너에서 느렸다"와 "한 시험에서 멈췄다"를 로그로 구분할 수 없었다. 작업이 올린 증거 파일(압축 157바이트)은 이 개발 환경의 네트워크 설정으로 내려받지 못했다 — 위의 판단은 소요 시간의 분포와 같은 트리의 통과 기록에 근거한 것이고, 그 실행에서 한 시험이 멈췄을 가능성을 로그로 배제한 것은 아니다.

### 28.2 바꾼 것

| 대상 | 변경 |
|---|---|
| `.github/workflows/verify-full.yml` | `full-e2e`의 `timeout-minutes` 60 → 90(측정된 가장 느린 실행에 절반을 더한 값). 제한은 끝나지 않는 브라우저 시험이 러너를 6시간 붙잡지 않게 하는 장치이지 시험 시간의 기준이 아니다 |
| `scripts/verify.py` `LogEcho` · `Runner.run(echo=True)` | 실행 중인 게이트의 로그를 2초마다 읽어, 끝난 줄은 한 번, 시작만 한 줄은 `(running)`으로 한 번, 게이트 시작 뒤의 초와 함께 **즉시 flush**하여 출력한다. 중단된 러너는 게이트 프로세스를 함께 끝낸다(`subprocess.run`과 같게) |
| `scripts/verify.py` `e2e_full` | e2e 게이트만 `--verbosity=1`(시험이 시작할 때 ID, 끝날 때 같은 줄에 결과)로 돌리고 echo한다 |
| `scripts/verify.py` `_show_failure_excerpt` | 실패한 게이트의 발췌가 pytest의 `FAILURES` / `ERRORS` 머리줄에서 시작한다(verbosity 1에서는 `FAILED`가 적힌 첫 줄이 진행 줄이다). 그런 머리줄이 없는 로그는 전과 같다 |

바꾸지 않은 것: 시험과 그 순서, 게이트의 판정(종료 코드 · junit 기록 · `E2E_NOT_EXECUTED` / `E2E_SKIPPED:<n>`), 다른 게이트의 명령과 출력, 릴리스 판정 규칙, 제품 코드.

### 28.3 확인

- **회귀 시험 20건**(모두 FAST): `backend/tests/test_verification_echo.py` 18건, `test_verification_workflows.py` 2건. base `debe0e4`의 별도 체크아웃에 시험 파일 둘만 넣으면 8건 실패 · 10건 오류(픽스처가 아직 없는 `ECHO_POLL_SECONDS`를 찾음)이고, 전후 모두 통과해야 하는 대조군 2건(프로젝트 옵션 아래의 verbosity 1, 자체 제한이 있는 작업은 e2e 하나)은 통과한다.
- **변형 8개**(수정된 `verify.py`의 사본에서 한 곳씩): flush 제거 · e2e를 echo하지 않음 · `-q`로 되돌림 · 시작한 줄을 매번 다시 출력 · 중단 시 게이트를 남김 · 종료 뒤 마지막 읽기 생략 · 발췌를 첫 `FAILED`에서 시작 · 오프셋을 디코딩한 글자로 계산 — 여덟 모두 해당 시험이 실패한다. flush 변형은 처음에 잡히지 않았다: 개발 환경에 `PYTHONUNBUFFERED=1`이 있어 대신 flush해 주었기 때문이다. 시험의 자식 프로세스에서 그 변수를 빼고(러너의 `verify.py`와 같은 조건) 다시 확인했다.
- **실제 게이트 시범 실행**(커밋 전 작업 트리): `python scripts/verify.py full --e2e-only` → `PASS pytest-e2e (1170.4 s)`, `e2e: 23 passed, 0 failed, 0 skipped`. 시작 2.0초에 첫 시험의 `(running)` 줄이 나왔고, 23건 모두 시작 줄과 종료 줄이 찍혔다(모두 62줄). 줄 사이의 초로 읽은 시험별 시간: 첫 시험 292초(모듈의 서버 기동과 데모 생성 포함), 그다음 96 · 56 · 54 · 54 · 50초, 합 1,168초.
- 최종 SHA의 FAST · FULL(frontend · e2e · backend) · authority 결과는 PR 본문에 적는다.

### 28.4 하지 않은 것

- 시험을 빠르게 하거나 e2e 작업을 둘로 나누는 일. 제한을 90분으로 올린 것은 러너 편차를 받아내는 조치이고, 시험이 계속 늘면 다시 가까워진다 — 통과한 실행이 제한에 가까워지면 측정표에 행을 더하고 올리되, 2시간을 넘기기 전에 나눈다(`docs/verification.md`).
- backend 작업의 제한 시간(최근 54–89분, GitHub 기본 6시간 아래에서 돈다). 측정 없이 제한을 붙이지 않았다.
- 다른 게이트의 진행 출력. backend 게이트는 3,355건이라 줄 단위 출력이 로그를 덮는다.
- main의 끊긴 실행은 Park의 승인으로 한 번 다시 실행했다(시도 2). 그 결과는 이 커밋과 무관하게 PR 본문에 적는다.

### 28.5 PR #73에서 90분에 다시 끊긴 일 — 90 → 120

PR #73은 브라우저 시험을 23건에서 36건으로 늘렸다(개발 장비에서 36–39분). `815c92c`의 PR 실행은 34건을 71.3분에 통과했고, `8ce132e`의 실행(53222898104)은 90분 제한에서 끊겼다: **88.0분에 34건이 통과했고 실패는 없었으며 35번째 시험을 돌던 중**이었다(§28.2의 진행 출력이 시험별로 남긴 기록). 같은 34건에 이 러너는 앞 실행의 1.24배가 걸렸다(5,277초 대 4,272초). 같은 리비전의 `FULL backend`는 통과했고 `Release Authority`는 e2e 요약이 없어 보류됐다.

| 대상 | 변경 |
|---|---|
| `.github/workflows/verify-full.yml` | `full-e2e`의 `timeout-minutes` 90 → 120. 시험이 허용하는 상한이다 |
| `backend/tests/test_verification_workflows.py` | 제한이 PR #73을 끊은 90분보다 4분의 1 이상 커야 한다는 조건을 더했다(113–120분). 제한을 90으로 되돌리면 실패한다 |
| `docs/verification.md` | 측정표에 네 실행(`9576934` 41.2분, `63bc76c` 32.3분, `815c92c` 71.3분, `8ce132e` 89.3분+ 중단)을 더했다 |

120분이 가장 느린 실행 위에 남기는 여유는 러너 두 대 사이에서 측정된 편차만큼이다. 그래서 다음 조치는 제한을 다시 올리는 것이 아니라 **e2e 작업을 둘로 나누는 것**이다(작업마다 릴리스 판정용 요약을 내도록). 이 커밋에서는 하지 않았다.
