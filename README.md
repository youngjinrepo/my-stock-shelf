# my-stock-shelf

한국(`KR`)과 미국(`US`) 주식의 **배당 성장, 시가배당률(연간 DPS 기준), 시중금리(기준금리 · 국채 3년/10년), 핵심 펀더멘털(매출·EPS·DPS·주주환원·부채)**을 한곳에 모아 1차 재무 분석을 수행하는 개인용 웹 도구입니다.

이 프로젝트는 **SDD(Spec-Driven Development, 스펙 주도 개발)** 방식으로 문서와 코드를 함께 쌓아갑니다.

---

## 현재 진행 현황 (2026-12-30)

- **Phase 1 완료 (`TC-D1 ~ D3`, `TC-V1 ~ V4` 전체 통과)**
  - **도메인 계산 엔진 (`backend/app/domain/`)**: 분할보정 종가 원칙, 연간 DPS 기준 시가배당률, 금리 스프레드, 배당성향·총주주환원율·부채비율 및 예외 규칙(`적자 (계산 불가)`, `미제공 (—)`, `자본잠식`) 구현 + 오프라인 단위 테스트(`14 passed`)
  - **공식 무료 API 어댑터 & SQLite 캐시 (`backend/app/providers/`, `backend/app/storage/`)**: `yfinance` · Open DART · SEC EDGAR · 한국은행 ECOS · FRED 연동 완료, `KR:069960`(현대백화점) · `US:AAPL` 실데이터 통합 테스트 통과(`2 passed`, 경고 0건)
  - **종목 분석 웹 화면 (`backend/app/static/`)**: FastAPI 정적 서빙 + Apache ECharts 통합 차트(기본 `기준금리` · `5년` · `오버레이` ↔ `도킹` 전환 · 단위별 패널 분리 · 동기화 크로스헤어 · 배당률>금리 음영 · **기간별 시가배당률 평균/최고/최저 기준선(`FR-3.6`)**) + **하단 기본 펼침 연도별 상세 숫자표(`FR-4`)** 구현 및 브라우저 검증 완료
- **Phase 2 준비 중 (책장 홈 · 검색 · 저장)**
  - 한·미 종목 검색 방식 확정: DART/SEC 로컬 캐시 기반 **부분 일치 자동완성**
  - 책장 홈 화면(와꾸) 시안 3종 정리 완료 ([03-phase2-shelf-home.md](./docs/brainstorming/03-phase2-shelf-home.md))

---

## 로컬 실행 방법

1. `backend/.env.example`을 복사해 `backend/.env` 생성 후 무료 API 키 입력
   - `DART_API_KEY` ([Open DART](https://opendart.fss.or.kr))
   - `ECOS_API_KEY` ([한국은행 ECOS](https://ecos.bok.or.kr/api/))
   - `FRED_API_KEY` ([FRED API](https://fred.stlouisfed.org/docs/api/api_key.html))
   - `SEC_USER_AGENT`: `MyStockShelf 본인메일@gmail.com` *(SEC 방화벽 특성상 `@naver.com` 도메인은 403 차단됨)*
2. 가상환경 및 패키지 설치 (최초 1회):
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -e ".[dev]"
   ```
3. 테스트 실행:
   ```powershell
   # 오프라인 단위 테스트 (TC-D2, TC-D3, SQLite)
   .\.venv\Scripts\pytest.exe -v -m "not live"

   # 실데이터 통합 테스트 (TC-D1, API 키 필요)
   .\.venv\Scripts\pytest.exe -v -m live
   ```
4. 웹 서버 실행 후 `http://127.0.0.1:8000` 접속:
   ```powershell
   .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
   ```

---

## 다음 단계 (Next Steps — 이어서 할 일)

### 1. Phase 2 — 책장 홈 · 검색 · 저장 (`FR-1`)
- [x] 한·미 종목 검색 방식 확정: DART/SEC 로컬 캐시 기반 **부분 일치 자동완성**
- [ ] [03-phase2-shelf-home.md](./docs/brainstorming/03-phase2-shelf-home.md)의 와꾸 시안(A/B/C), 배당 성장 배지 표기, 5년 평균 기준, 초기 프리셋 확정 후 [spec.md](./docs/specs/spec.md) 5.2절 통과 기준 구체화
- [ ] 한·미 종목 검색 API 구현 (DART `dart_corp_codes.json` + SEC `sec_tickers.json` 로컬 캐시 활용 → 외부 호출 없이 즉시 검색 가능)
- [ ] 책장 홈 화면 구현: 검색창 + 관심/대표 종목 요약 + `★` 저장/해제 (SQLite `shelf_items` 테이블 연동)

### 2. Phase 1 실사용 검증 & 소소한 개선 (필요 시)
- [ ] 다양한 유형 종목 추가 검증: 월배당 ETF(`SCHD`, `O`), 무배당 성장주, 금융주(은행/지주 DART 계정과목 `영업수익` 매핑 확인), 일본/신규상장 등 짧은 이력 종목
- [ ] 필요 시 주별(Weekly)/월별(Monthly) 시계열 요약 토글 및 프론트엔드 Next.js 전환 여부 결정

### 3. 추후 확장 백로그 (Phase 3+)
- 시점 메모(`Annotation`) 및 주요 이벤트 사유 표시(자사주 처분·내부자 정기매도/10b5-1 패턴 구분)
- 종목별 분석 노트(`StockNote`), 기업별 커스텀 지표(`CustomMetric`)

---

## 문서 구조

- **브레인스토밍 (0단계 & 추후 확장)**
  - [초기 브레인스토밍 노트](./docs/brainstorming/01-initial-ideas.md)
  - [화면 구성 & 지표 브레인스토밍](./docs/brainstorming/02-screen-and-metrics.md)
  - [Phase 2 책장 홈 시안 노트](./docs/brainstorming/03-phase2-shelf-home.md)
- **SDD 스펙 (1~2단계)**
  - [도메인 정의서 (`domain.md`)](./docs/specs/domain.md) — 용어 사전, 계산 공식, 예외 규칙
  - [기능 명세서 (`spec.md`)](./docs/specs/spec.md) — v1 범위, 사용자 흐름, 와이어프레임, 통과 기준
  - [기술 설계서 (`plan.md`)](./docs/specs/plan.md) — Phase 1 아키텍처, 무료 공식 API 매핑, ECharts 설계, 구현 순서
