# 섹터 확장 + 임베딩 유사도 기반 동종기업 선별 — 설계 문서

## 배경

기존 `screen_peers()`는 yfinance의 `industry`(예: "Consumer Electronics") 문자열 정확매칭으로 동종기업 후보를 스크리닝한다. 이 방식은 재현율(recall) 문제가 있다: 예를 들어 삼성전자(005930)는 Yahoo에서 `industry: "Consumer Electronics"`로 분류되지만, 실제 반도체 경쟁사인 TSM·Intel·SK하이닉스는 `industry: "Semiconductors"`로 분류되어 있어 정확매칭으로는 애초에 후보군에 들어오지 못한다.

이를 해결하기 위해 (1) `industry` 대신 더 넓은 `sector`(예: "Technology") 단위로 후보군을 확대하고, (2) 각 후보의 사업설명(business summary)을 로컬 임베딩 모델로 벡터화해 목표기업과의 의미적 유사도가 높은 순으로 재순위를 매겨 최종 N개를 선별한다.

## 범위

이번 스펙은 동종기업 "선별" 로직만 다룬다. 재무데이터 조회(DART/yfinance), EV/EBITDA 밸류에이션 계산, 엑셀 출력 로직은 변경하지 않는다.

## 아키텍처

```
main.py 흐름 변경:
1. get_sector_industry(target)       # 기존 그대로, 표시용 industry는 유지
2. get_business_summary(target)      # 신규 — 목표기업 사업설명 조회
3. screen_peers(sector, count=BROAD_POOL_SIZE, exclude_ticker=target)
                                      # industry→sector로 넓혀서 후보군 확대
                                      # (기존 국적/중복제거 로직 그대로 재사용)
4. 각 후보의 사업설명을 조회해 rank_by_similarity()로 목표기업과
   의미적으로 가장 가까운 상위 --peer-count개만 채택   # 신규
5. 이후는 기존과 동일 (build_peer_from_ticker → 밸류에이션 → 엑셀)
```

- `screen_peers`는 쿼리 필드를 `industry`(정확매칭) → `sector`(넓은 범위)로 변경해 재사용한다. 파라미터명도 `industry` → `sector`로 바꾼다. 기존 국적(`_country_from_market`)·중복제거(`_company_dedup_key`) 로직은 그대로 유지된다.
- 새 모듈 `peer_similarity.py`가 임베딩·유사도 계산을 전담한다. 다른 로직과 분리되어 독립적으로 테스트 가능하다.
- 임베딩 모델은 로컬 `sentence-transformers`의 `all-MiniLM-L6-v2`(경량, 384차원, 정규화된 임베딩)를 사용한다.

## 컴포넌트

**`yf_client.py`에 추가**
```python
def get_business_summary(ticker: str) -> str:
    """yfinance의 longBusinessSummary를 반환. 없으면 빈 문자열."""
```
`screen_peers`의 `EquityQuery` 필드를 `"industry"` → `"sector"`로 변경.

**신규 `peer_similarity.py`**
```python
def embed_texts(texts: list[str]) -> np.ndarray:
    """sentence-transformers로 텍스트를 임베딩 벡터 배열로 변환 (정규화됨)."""

def rank_by_similarity(target_summary: str, candidates: list[dict], count: int) -> list[dict]:
    """candidates(각각 "summary" 키 보유)를 target_summary와의 코사인 유사도
    내림차순으로 정렬해 상위 count개만 반환. summary가 비어있는 후보는 제외."""
```
`rank_by_similarity`는 내부에서 `embed_texts`를 호출하므로, 테스트에서는 `embed_texts`만 모킹하면 된다 (기존 코드베이스가 `yf.Ticker`를 모킹하는 것과 동일한 패턴). 정규화된 임베딩을 사용하므로 코사인 유사도는 내적(dot product)으로 계산한다.

사업설명 텍스트가 모델의 토큰 한도(약 256토큰)를 넘으면 `sentence-transformers`가 자동으로 잘라서 처리한다 — 애플리케이션 레벨에서 별도의 길이 제한/자르기 로직을 두지 않는다.

**`main.py` 변경**
- 상수 `BROAD_POOL_SIZE = 60` 추가 (후보군 크기 — yfinance 추가 호출 횟수를 제한)
- 목표기업 사업설명이 없으면 즉시 에러 처리 (기존 EBITDA 없음 에러와 같은 스타일)
- 후보 각각의 사업설명 조회가 실패/누락되면 건너뛰고 경고 출력 (기존 "동종기업 데이터 조회 실패" 경고와 동일한 패턴)

## 데이터 흐름

`sector` 확보 → 목표기업 사업설명 조회 → `screen_peers(sector, ...)`로 60개 넓은 후보군 확보(국적/중복 이미 정리됨) → 후보마다 사업설명 조회 → 임베딩 유사도로 상위 `--peer-count`개만 추림 → 이후 기존 파이프라인(DART 재무데이터 조회 → 밸류에이션 → 엑셀) 그대로 진행.

## 에러 처리

- 목표기업 사업설명이 없으면(`longBusinessSummary` 부재) 즉시 `ValueError`로 중단한다 — 유사도 비교 자체가 불가능하기 때문이다 (기존 "EBITDA 계산 불가" 에러와 동일한 성격).
- 개별 후보의 사업설명이 없으면 그 후보만 건너뛰고 경고를 출력하며, 전체 흐름은 계속 진행한다.
- 임베딩 모델 로드 실패(예: 최초 실행 시 인터넷 없어 다운로드 불가)는 명확한 예외를 그대로 전파한다 — 조용히 넘어가지 않는다.

## 성능/의존성 트레이드오프

- `sentence-transformers`는 `torch`를 함께 설치하며, CPU 버전이라도 수백MB 규모다. 최초 설치·모델 다운로드에 몇 분 걸릴 수 있다.
- 넓어진 후보군(60개) 각각에 대해 사업설명을 추가로 조회하므로, 기존보다 yfinance 호출이 약 60회 더 늘어나 전체 실행 시간이 늘어난다. `BROAD_POOL_SIZE` 상수로 이 비용을 조절할 수 있다.

## 테스트

- `get_business_summary`: 기존 `get_currency`와 같은 패턴으로 `yf.Ticker`를 모킹해 검증한다.
- `screen_peers`: 기존 테스트를 `sector` 필드 기준으로 수정한다 (국적/중복 제거 테스트는 그대로 유지).
- `rank_by_similarity`: `embed_texts`를 모킹해 정해진 벡터로 유사도 순서가 올바른지 검증한다 (실제 모델 다운로드 없이 빠르게 테스트).
