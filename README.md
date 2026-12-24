# naver_estate

네이버 부동산 상가(`SG`) 매물 수집 검증(PoC) 및 표준 10컬럼 엑셀 추출 프로젝트입니다.

## 설치 (Windows 11 CMD / uv)

```cmd
cd /d C:\coding\naver_estate
uv sync
```

## 실행

1단계 연결 검증 (오정구 오정동 상가 1페이지):

```cmd
uv run python fetch_naver_sangga.py
```

전체 페이지 수집 예시:

```cmd
uv run python fetch_naver_sangga.py --region "오정구 오정동" --max-pages 0
```

옵션:
- `--region`: 검색 지역명 (기본: `오정구 오정동`)
- `--rlet`: 매물 유형 코드 (기본: `SG` = 상가)
- `--trad`: 거래 유형 코드 (기본: `A1:B2` = 매매:월세)
- `--max-pages`: 수집 최대 페이지 수 (기본: `1`, `0` 입력 시 전체)

## 출력 파일

`output_naver_{동}_{유형}_{YYMMDD}.xlsx`
- `표준_10컬럼` 시트: `동 / 층 / 전용면적(㎡) / 보증금(만 원) / 월세(만 원) / 매매호가(만 원) / 주소(또는 단지명) / 준공연도 / 권리금 / 비고` (+ 보조 매물번호·거래유형·확인일자·원본금액)
- `raw_data` 시트: 네이버 API 원본 JSON 필드 전체
