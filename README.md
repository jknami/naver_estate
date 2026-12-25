# naver_estate (네이버페이 부동산 정밀 수집기)

경기도 부천시 오정구(법정동코드 `41196`) 등 지정한 시/군/구의 **아파트, 오피스텔, 분양권, 상가** 매물을 네이버페이 부동산 API에서 정밀하게 수집해 엑셀(`.xlsx`)로 저장하는 파이썬 도구입니다.
수집된 파일은 `sangga-price-analyzer` 분석 파이프라인과 바로 연동할 수 있도록 **법정동코드, PNU, 정확한 지번 주소, 위도/경도 좌표**를 공통 컬럼으로 포함합니다.

## 1. 실행 환경

- **OS / 터미널:** Windows 11 CMD
- **Python 패키지 관리:** `uv` 전용
- **프로젝트 경로:** `C:\coding\naver_estate`
- **주요 기술:** Playwright (`chrome`, 백그라운드 `headless=True`), Pandas, Requests

## 2. 실행 방법

```cmd
cd C:\coding\naver_estate
uv run python main.py
