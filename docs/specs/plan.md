# 기술 설계서 (Technical Plan) — `my-stock-shelf` Phase 1

> **SDD 2단계 문서**: 이 문서는 [domain.md](./domain.md)의 규칙과 [spec.md](./spec.md)의 **Phase 1 통과 기준(`TC-D1 ~ D3`, `TC-V1 ~ V4`)**을 만족하기 위한 기술 스택, 외부 무료 데이터 소스 매핑, API·DB 스키마, 검증 전략을 정의합니다.

---

## 1. 아키텍처 & 기술 스택

```mermaid
flowchart LR
  subgraph External["외부 무료 데이터 소스 (어댑터 격리)"]
    DART["Open DART (KR 재무·배당)"]
    ECOS["한국은행 ECOS (KR 금리·환율)"]
    FRED["FRED (US 금리)"]
    SEC["SEC EDGAR (US 10Y 재무)"]
    YF["yfinance (KR/US 시세·US 배당)"]
  end

  subgraph Backend["Backend — Python (FastAPI)"]
    Adapters["providers/* (외부 API → 표준 모델 번역)"]
    DB[("SQLite 로컬 캐시")]
    Calc["domain/calculator.py (순수 계산 엔진)"]
    API["FastAPI REST API"]
  end

  subgraph Frontend["Frontend — Next.js (TypeScript)"]
    Chart["AnalysisChart (Apache ECharts)"]
    Table["AnnualFinancialTable"]
  end

  External --> Adapters --> DB --> Calc --> API --> Frontend
```

| 영역 | 선택 기술 | 선택 이유 |
| :--- | :--- | :--- |
| **Backend** | Python 3.11+ · **FastAPI** · Pydantic v2 · SQLite | 금융 데이터 라이브러리·수치 계산 생태계가 강하고, `domain/calculator.py`를 외부 API와 완전히 분리해 `pytest`로 골든 테스트(`TC-D2~D3`)를 오프라인 검증 가능 |
| **Frontend** | **Phase 1**: FastAPI 정적 웹 앱 (ES Module + CSS + **Apache ECharts**, Node.js 무의존) → **향후 Phase 2 확장 시** Next.js (App Router) 전환 가능 | 로컬 Node.js 설치 없이 단일 FastAPI 서버로 즉시 실행·검증 가능하며, 동일한 REST API 계약(`/api/stocks/...`)을 사용해 추후 프론트엔드 프레임워크 교체 비용 최소화 |
| **차트 라이브러리** | **Apache ECharts (`echarts`)** | 단일 인스턴스 내 다중 `grid` + `axisPointer.link`로 **오버레이 ↔ 도킹 전환**, **다중 Y축 스케일 보호**, **X축 크로스헤어 동기화**(`TC-V3`)를 네이티브로 구현 가능 |
| **로컬 저장소** | **SQLite** (`data/stock_shelf.db`, `.gitignore` 제외) | 별도 DB 서버 없이 로컬 파일 하나로 캐시·영속화 가능. 외부 API 호출 횟수 절감 및 응답 속도 확보 |

---

## 2. 외부 무료 데이터 소스 매핑 (공식 무료 API 조합)

> **핵심 설계 원칙 (어댑터 패턴)**: 외부 API의 필드명·단위·결측 형태 차이는 모두 `backend/app/providers/` 어댑터 계층에서 흡수해 `domain.md` 표준 모델로 정규화한다.

| 도메인 데이터 | 한국 (`KR`, 예: `069960`) | 미국 (`US`, 예: `AAPL`) | API 키 | 비고 및 주의사항 |
| :--- | :--- | :--- | :--- | :--- |
| **일별 분할보정 종가 (`PriceSeries`)** | `yfinance` (`069960.KS`) + 폴백 `FinanceDataReader` | `yfinance` (`AAPL`) | 불필요 | **필수 규칙**: `yfinance` 호출 시 반드시 `auto_adjust=False`의 **`Close`** 사용 (`Adj Close`는 배당 차감 종가이므로 사용 금지) |
| **개별 배당 이력 (`DividendEvent`)** | **1차**: Open DART 배당 API (`alotMatter.json`) + **보조**: `yfinance` 배당락일 매칭 | `yfinance` `dividends` | DART (KR) | DART는 배당기준일·주당배당금 정확도가 높고, `yfinance`는 미국 분할보정 배당락일·금액 제공 |
| **연간 재무 (`FinancialRecord`)** | **Open DART** `fnlttSinglAcntAll.json` (연결 `CFS` 우선, 미제공 시 별도 `OFS`) | **1차**: **SEC EDGAR** Company Facts API (`data.sec.gov/api/xbrl/companyfacts/`) + **보완**: `yfinance` | DART (KR) / SEC 키 불필요(`User-Agent`만 설정) | SEC EDGAR는 무료·무키로 미국 기업 10년+ 공식 재무 및 자사주 매입(`PaymentsForRepurchaseOfCommonStock`) 확보 가능 |
| **시중금리 3종 (`MacroSeries`)** | **한국은행 ECOS** (`StatisticSearch`): 국고채 3년물 · 국고채 10년물 · 한은 기준금리 | **FRED**: `DGS3`(국채 3년) · `DGS10`(국채 10년) · `DFF`(연준 실효기준금리) | ECOS, FRED | 결측일(휴장일/주말)은 직전 영업일 값으로 forward-fill 정렬 |
| **원/달러 환율 (`USD/KRW`)** | **한국은행 ECOS** 원/달러 매매기준율 + 폴백 `yfinance` (`KRW=X`) | 동일 | ECOS | |

### 필요한 무료 환경변수 (`.env`)
```env
DART_API_KEY=        # Open DART (https://opendart.fss.or.kr) — 무료 즉시 발급
ECOS_API_KEY=        # 한국은행 ECOS (https://ecos.bok.or.kr/api/) — 무료 즉시 발급
FRED_API_KEY=        # 미 연준 FRED (https://fred.stlouisfed.org/docs/api/api_key.html) — 무료 즉시 발급
SEC_USER_AGENT=my-stock-shelf/0.1 (contact@example.com)  # SEC EDGAR 필수 식별 헤더 (키 불필요)
```

### 항목별 필수/선택 및 결측 처리 규칙 (어댑터 계약)
- **자사주 매입액 (`buyback_amount`)**:
  - 미국(SEC EDGAR): 현금흐름표 `PaymentsForRepurchaseOfCommonStock`에서 추출, 없으면 `null`
  - 한국(Open DART): 현금흐름표 `자기주식의 취득` 항목이 명확히 식별될 때만 양수 금액으로 추출, 불명확하거나 미존재 시 **`0`으로 채우지 않고 `null` 반환** (`TC-D3` 준수)
- **연결/별도 우선순위**: DART 조회 시 `fs_div=CFS`(연결) 우선, 해당 연도 연결 미제공 시 `OFS`(별도) 사용.
- **부분 실패 내성**: 거시 지표 일부나 자사주 데이터가 실패/누락되어도 전체 API 응답을 실패시키지 않고, `warnings` 배열에 누락 사유를 기록한 채 확보된 데이터를 정상 반환한다.

---

## 3. 표준 API 계약 (Backend ↔ Frontend)

### 상태 표현 공통 타입 (`MetricValue`)
계산 불가·미제공·자본잠식을 숫자 `0`과 절대 혼동하지 않기 위해 파생 비율 지표는 아래 객체로 반환한다.

```json
{
  "value": 30.0,
  "status": "ok" // "ok" | "deficit" | "unavailable" | "capital_impairment"
}
```
- `status: "deficit"` → UI에서 **`적자 (계산 불가)`** 표시, 차트 시리즈에는 `null`
- `status: "unavailable"` → UI에서 **`미제공 (—)`** 표시, 차트 시리즈에는 `null`
- `status: "capital_impairment"` → UI에서 **`자본잠식`** 표시, 차트 시리즈에는 `null`

### Phase 1 엔드포인트

1. **`GET /api/stocks/{market}/{ticker}/analysis?period=5y`**
   - `market`: `KR` | `US`
   - `period`: `3y` | `5y` *(기본)* | `10y` | `max`
   - **응답 구조 (요약)**:
     - `stock`: `{ market, ticker, name, currency, fiscal_year_end_month, dividend_frequency, latest_price, latest_price_date, default_rate_type }`
     - `timeseries`: 날짜 배열에 맞춘 시계열 (`dates`, `price`, `ttm_dividend_yield`, `rates: { bond_3y, bond_10y, policy_rate }`, `usd_krw`)
       - *(프론트엔드에서 시중금리 3종 전환 시 재요청 없이 즉시 차트와 `금리 스프레드`를 갱신할 수 있도록 3종 금리를 한 번에 내려준다 — `TC-V2` 즉시 반응 보장)*
     - `annual_financials`: 회계연도(`FY`)별 배열
       - `fiscal_year`, `is_ttm`, `year_end_price`, `year_end_dividend_yield`
       - `revenue`, `net_income_controlling`, `eps`, `eps_yoy_dir` (`up` | `flat` | `down` | `null`), `dps`, `dps_yoy_dir`
       - `payout_ratio` (`MetricValue`), `total_payout_ratio` (`MetricValue`)
       - `total_liabilities`, `total_debt`, `total_equity`, `debt_ratio` (`MetricValue`)
     - `meta`: `{ cached_at, warnings: string[] }`
2. **`POST /api/stocks/{market}/{ticker}/refresh`**
   - 로컬 SQLite 캐시를 무시하고 외부 API에서 최신 원천 데이터를 재수집한다.

---

## 4. 시각화 설계 (Apache ECharts — `TC-V1 ~ V4` 해결)

### 4.1 오버레이 모드 (기본값)
- **단일 `grid`** 위에 3개 Y축 계층 배치:
  - `yAxis[0]` (좌측): **주가** (`KRW` / `USD`) — 실선
  - `yAxis[1]` (우측): **비율 (`%`)** — `연속 시가배당률`(실선) + `시중금리`(점선)
    - `연속 시가배당률 > 시중금리` 구간을 반투명 영역으로 은은하게 강조
  - `yAxis[2]` (숨김 보조축, 하단 35% 높이 영역에 스케일 매핑): **연간 재무 막대** (`EPS`, `DPS` 등 반투명 막대)
- `원/달러 환율`을 켤 경우 별도 숨김 보조 Y축으로 스케일 왜곡 없이 중첩 표시.

### 4.2 도킹 모드 (`오버레이` ↔ `도킹` 전환)
- **하나의 ECharts 인스턴스** 안에서 동적으로 `grid` 배열을 재구성한다:
  - **Grid 0 (상단 메인)**: `주가` + `연속 시가배당률` + `시중금리` (+ 선택 시 `원/달러 환율`)
  - **Grid 1+ (하단 도킹 패널 — 단위 성격별 자동 그룹 분리로 스케일 보호)**:
    - **그룹 A (규모 금액: 조/억, `$B/$M`)**: `매출액`, `부채총계`
    - **그룹 B (주당 금액: 원/`$`)**: `EPS`, `DPS`
    - **그룹 C (비율: `%`)**: `배당성향`, `총주주환원율`, `부채비율`
    - 켜져 있는 지표가 속한 그룹만 패널로 생성되므로, `매출액`과 `EPS`/`DPS`를 함께 켜도 각자 전용 패널(별도 Y축)에 그려져 절대 납작해지지 않는다 (`TC-V3`).
- **크로스헤어 동기화**:
  - 모든 `grid`의 X축이 동일한 날짜 범위를 공유하고, `axisPointer: { link: [{ xAxisIndex: 'all' }] }`를 적용해 상단·하단 세로선이 동일 날짜에 완벽히 동기화된다.
  - 상단 고정 수치 바(또는 통합 툴팁)에 해당 날짜 기준 켜져 있는 모든 지표 값과 `금리 스프레드(%p)`를 표시한다.

### 4.3 하단 연도별 상세 숫자표 (`TC-V4`)
- 초기 상태: **펼침** (`tableOpen = true`), 버튼 클릭 시 접기/펼치기 전환.
- 숫자 포맷터:
  - `KRW`: `1조 2,345억` / `4,210억` / `50,000원`
  - `USD`: `$391.0B` / `$93.7B` / `$225.40`
- `EPS`, `DPS` 셀에 전년 대비 `↑` / `→` / `↓` 배지 표시.

---

## 5. 로컬 캐시 스키마 (SQLite)

- **Phase 1 테이블**:
  - `stocks` (`market`, `ticker` PK, `name`, `currency`, `fiscal_year_end_month`, `dividend_frequency`, `dart_corp_code`, `sec_cik`, `updated_at`)
  - `price_series` (`market`, `ticker`, `date` PK, `split_adjusted_close`)
  - `dividend_events` (`market`, `ticker`, `ex_date` PK, `pay_date`, `amount`, `fiscal_year`)
  - `macro_series` (`series_key`, `date` PK, `value`) — 예: `KR_BOND_3Y`, `KR_BOND_10Y`, `KR_POLICY_RATE`, `US_BOND_3Y`, `US_BOND_10Y`, `US_POLICY_RATE`, `USD_KRW`
  - `financial_records` (`market`, `ticker`, `period_type`, `fiscal_year` PK, `revenue`, `net_income_controlling`, `eps`, `dps`, `total_cash_dividend`, `buyback_amount`, `total_liabilities`, `total_debt`, `total_equity`, `source`, `updated_at`)
- **향후 확장 슬롯 (Phase 2+ 예정, Phase 1 미생성)**: `shelf_items`, `annotations`, `stock_notes`, `custom_metrics`

---

## 6. 프로젝트 디렉터리 구조

```text
my-stock-shelf/
├── docs/
│   ├── brainstorming/
│   └── specs/
│       ├── domain.md
│       ├── spec.md
│       └── plan.md
├── backend/
│   ├── pyproject.toml
│   ├── .env.example
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── domain/
│   │   │   ├── models.py        # 표준 도메인 모델 & MetricValue
│   │   │   └── calculator.py    # 순수 계산 엔진 (TTM, 연말배당률, 예외 규칙)
│   │   ├── providers/
│   │   │   ├── yahoo.py         # 시세(auto_adjust=False) & US 배당
│   │   │   ├── dart.py          # KR 재무 & 배당
│   │   │   ├── sec_edgar.py     # US 10년+ 재무 & 자사주
│   │   │   ├── ecos.py          # KR 금리 3종 & 환율
│   │   │   └── fred.py          # US 금리 3종
│   │   ├── storage/
│   │   │   └── sqlite_repo.py
│   │   ├── services/
│   │   │   └── analysis_service.py
│   │   ├── api/
│   │   │   └── stocks.py
│   │   └── static/                  # Phase 1 정적 웹 앱 (FastAPI 직접 서빙)
│   │       ├── index.html
│   │       ├── styles.css
│   │       ├── format.js
│   │       ├── chart.js             # ECharts 오버레이/도킹 통합 차트
│   │       ├── app.js               # 컨트롤·수치 바·연도별 표
│   │       └── vendor/echarts.min.js
│   └── tests/
│       ├── unit/
│       │   ├── test_calculator.py   # TC-D2, TC-D3 오프라인 검증
│       │   └── test_sqlite_repo.py
│       └── integration/
│           └── test_live_fetch.py   # TC-D1 실제 API 수집 검증 (069960, AAPL)
```

> **구현 현황 (Phase 1 완료)**: Step 1~3 모두 완료되었으며, 다음 마일스톤(Phase 2: 책장 홈 · 검색 · `★` 저장)은 [README.md](../../README.md)의 `다음 단계` 섹션을 따라 이어서 진행합니다.

---

## 7. Phase 1 구현 및 검증 순서

1. **Step 1 · 도메인 계산 엔진 & 오프라인 테스트 (`TC-D2`, `TC-D3`)**
   - `backend/` 초기화 + `domain/models.py`, `domain/calculator.py` 작성
   - `pytest tests/unit/test_calculator.py`로 골든 수치·예외 규칙 100% 통과 확인
2. **Step 2 · 외부 무료 API 어댑터 & 실데이터 검증 (`TC-D1`)**
   - `.env`에 무료 API 키(`DART`, `ECOS`, `FRED`) 설정
   - `providers/*` + `sqlite_repo.py` + FastAPI 엔드포인트 구현
   - `KR:069960`(현대백화점), `US:AAPL` 실제 데이터 수집 실행 및 네이버금융/사업보고서와 숫자 교차 검증
3. **Step 3 · 시각화 프론트엔드 (`TC-V1 ~ V4`)**
   - `frontend/` 초기화 + ECharts 오버레이/도킹/동기화 크로스헤어 + 하단 연도별 표 구현
   - 실제 `069960`·`AAPL` 화면에서 `TC-V1 ~ V4` 전 항목 검증
