import argparse
import random
import re
import time
from datetime import datetime
from urllib.parse import quote

import pandas as pd
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://m.land.naver.com/",
}


def sleep_polite(min_sec: float = 2.0, max_sec: float = 3.5) -> None:
    time.sleep(random.uniform(min_sec, max_sec))


def fetch_region_info(session: requests.Session, region: str) -> dict:
    """m.land.naver.com/search/result/{지역} 에서 좌표 및 법정동 코드 추출"""
    url = f"https://m.land.naver.com/search/result/{quote(region)}"
    res = session.get(url, timeout=15)
    print(f"[1/2] 지역 검색 응답: HTTP {res.status_code} | URL: {res.url}")
    res.raise_for_status()

    text = res.text

    def pick(patterns: list[str], name: str) -> str:
        for pattern in patterns:
            m = re.search(pattern, text)
            if m:
                return m.group(1)
        # 디버깅용 원본 HTML 저장
        with open("debug_search.html", "w", encoding="utf-8") as f:
            f.write(text)
        raise ValueError(
            f"응답 HTML에서 '{name}' 값을 찾지 못했습니다. "
            f"원본 HTML을 debug_search.html 에 저장했습니다. (길이: {len(text)}자, "
            f"'cortarNo' 포함 여부: {'cortarNo' in text}, 'filter' 포함 여부: {'filter' in text})"
        )

    info = {
        "lat": pick([r"lat:\s*['\"]([\d.]+)['\"]", r'"lat"\s*:\s*["\']?([\d.]+)["\']?', r"lat=([\d.]+)"], "lat"),
        "lon": pick([r"lon:\s*['\"]([\d.]+)['\"]", r'"lon"\s*:\s*["\']?([\d.]+)["\']?', r"lon=([\d.]+)"], "lon"),
        "z": pick([r"z:\s*['\"](\d+)['\"]", r'"z"\s*:\s*["\']?(\d+)["\']?', r"[?&]z=(\d+)"], "z"),
        "cortarNo": pick([r"cortarNo:\s*['\"](\d+)['\"]", r'"cortarNo"\s*:\s*["\']?(\d+)["\']?', r"cortarNo=(\d+)"], "cortarNo"),
        "cortarNm": pick([r"cortarNm:\s*['\"]([^'\"]+)['\"]", r'"cortarNm"\s*:\s*["\']([^"\']+)["\']'], "cortarNm"),
    }
    print(
        f"      추출 성공 -> 지역: {info['cortarNm']}, "
        f"cortarNo: {info['cortarNo']}, lat: {info['lat']}, lon: {info['lon']}, z: {info['z']}"
    )
    return info


def build_bbox(lat_str: str, lon_str: str, delta_lat: float = 0.015, delta_lon: float = 0.02) -> dict:
    """중심 좌표 기준 지도 뷰포트(btm/lft/top/rgt) 생성"""
    lat = float(lat_str)
    lon = float(lon_str)
    return {
        "btm": f"{lat - delta_lat:.7f}",
        "lft": f"{lon - delta_lon:.7f}",
        "top": f"{lat + delta_lat:.7f}",
        "rgt": f"{lon + delta_lon:.7f}",
    }


def probe_cluster_list(
    session: requests.Session,
    region_info: dict,
    bbox: dict,
    rlet_tp_cd: str = "SG",
    trad_tp_cd: str = "A1:B2",
) -> str:
    """cluster/clusterList 를 먼저 호출해 응답 여부와 첫 lgeo 값을 확인"""
    url = "https://m.land.naver.com/cluster/clusterList"
    params = {
        "view": "atcl",
        "cortarNo": region_info["cortarNo"],
        "rletTpCd": rlet_tp_cd,
        "tradTpCd": trad_tp_cd,
        "z": region_info["z"],
        "lat": region_info["lat"],
        "lon": region_info["lon"],
        **bbox,
        "totCnt": "",
    }
    res = session.get(url, params=params, timeout=15)
    print(f"[진단] clusterList 응답: HTTP {res.status_code} | Content-Type: {res.headers.get('Content-Type', '')}")
    print(f"       응답 일부: {res.text[:250]}")
    try:
        data = res.json()
        if isinstance(data, dict):
            articles = ((data.get("data") or {}).get("ARTICLE")) or []
            if articles:
                first = articles[0]
                print(f"       ARTICLE 클러스터 수: {len(articles)}개 (첫 클러스터 count={first.get('count')}, lgeo={first.get('lgeo')})")
                return str(first.get("lgeo", ""))
    except ValueError:
        pass
    return ""


def fetch_article_page(
    session: requests.Session,
    region_info: dict,
    rlet_tp_cd: str = "SG",
    trad_tp_cd: str = "A1:B2",
    page: int = 1,
) -> tuple[list[dict], bool]:
    """cluster/ajax/articleList 에서 일반 매물(상가 등) 1페이지 조회"""
    bbox = build_bbox(region_info["lat"], region_info["lon"])
    lgeo = ""
    if page == 1:
        lgeo = probe_cluster_list(session, region_info, bbox, rlet_tp_cd, trad_tp_cd)

    url = "https://m.land.naver.com/cluster/ajax/articleList"
    params = {
        "itemId": "",
        "mapKey": "",
        "lgeo": lgeo,
        "showR0": "",
        "rletTpCd": rlet_tp_cd,
        "tradTpCd": trad_tp_cd,
        "z": region_info["z"],
        "lat": region_info["lat"],
        "lon": region_info["lon"],
        **bbox,
        "cortarNo": region_info["cortarNo"],
        "sort": "rank",
        "page": str(page),
    }

    res = session.get(url, params=params, timeout=15)
    content_type = res.headers.get("Content-Type", "")
    print(f"[2/2] 매물 목록 page={page} 응답: HTTP {res.status_code} | Content-Type: {content_type}")

    if res.status_code != 200:
        raise RuntimeError(
            f"HTTP {res.status_code} 차단/오류 응답 (앞부분: {res.text[:300]!r})"
        )

    try:
        data = res.json()
    except ValueError as exc:
        raise RuntimeError(
            f"JSON 파싱 실패 — 네이버가 HTML/차단 페이지를 반환했을 수 있습니다. "
            f"(앞부분: {res.text[:300]!r})"
        ) from exc

    if not isinstance(data, dict):
        raise RuntimeError(
            f"JSON 응답이 dict가 아니라 {type(data).__name__} 입니다. "
            f"(원본 응답: {res.text[:300]!r})"
        )

    body = data.get("body")
    if body is None:
        raise RuntimeError(
            f"응답 JSON에 'body' 키가 없습니다. (수신 키: {list(data.keys())}, 내용 일부: {str(data)[:300]})"
        )

    more = bool(data.get("more", False))
    return body, more


def parse_korean_money_to_manwon(raw: str | None) -> int | None:
    """'3억 5,000', '5,000', '1억' 같은 문자열을 만 원 단위 정수로 변환"""
    if not raw or not isinstance(raw, str):
        return None
    s = raw.replace(",", "").strip()
    if not s or s == "-":
        return None
    total = 0
    matched = False
    m_eok = re.search(r"(\d+)\s*억", s)
    if m_eok:
        total += int(m_eok.group(1)) * 10000
        matched = True
        s = s[m_eok.end():]
    m_num = re.search(r"(\d+)", s)
    if m_num:
        total += int(m_num.group(1))
        matched = True
    return total if matched else None


def map_to_standard_df(raw_items: list[dict], region_name: str) -> pd.DataFrame:
    """확정된 10개 컬럼 + 보조 정보로 정리"""
    dong = region_name.split()[-1]
    rows = []

    for item in raw_items:
        trad_tp = item.get("tradTpNm", "")
        han_prc = str(item.get("hanPrc", "") or "").strip()
        prc = item.get("prc")
        rent_prc = item.get("rentPrc")

        sale_manwon = None
        deposit_manwon = None
        monthly_manwon = None

        if trad_tp == "매매":
            sale_manwon = int(prc) if prc is not None else parse_korean_money_to_manwon(han_prc)
        elif trad_tp in ("월세", "단기임대"):
            deposit_manwon = int(prc) if prc is not None else parse_korean_money_to_manwon(han_prc)
            monthly_manwon = int(rent_prc) if rent_prc is not None else None
        elif trad_tp == "전세":
            deposit_manwon = int(prc) if prc is not None else parse_korean_money_to_manwon(han_prc)

        # 주소(또는 단지명)
        addr_or_name = item.get("atclNm") or item.get("bildNm") or ""
        desc = str(item.get("atclFetrDesc", "") or "")
        tag_list = item.get("tagList") or []
        note_parts = [p for p in [trad_tp, desc, ", ".join(tag_list) if isinstance(tag_list, list) else ""] if p]

        rows.append(
            {
                "동": dong,
                "층": item.get("flrInfo", ""),
                "전용면적(㎡)": item.get("spc2", ""),
                "보증금(만 원)": deposit_manwon,
                "월세(만 원)": monthly_manwon,
                "매매호가(만 원)": sale_manwon,
                "주소(또는 단지명)": addr_or_name,
                "준공연도": "",  # 목록 API에는 미제공되는 경우가 많아 상세조회/수동보완용
                "권리금": "",    # 목록 API 미제공 (상세 본문 확인 또는 수동입력)
                "비고": " | ".join(note_parts),
                "거래유형": trad_tp,
                "매물번호": item.get("atclNo", ""),
                "확인일자": item.get("cfmYmd", ""),
                "원본금액": han_prc,
            }
        )

    return pd.DataFrame(rows)


REGION_PRESETS = {
    "오정동": {
        "cortarNm": "오정동",
        "cortarNo": "4119610100",
        "lat": "37.5236082",
        "lon": "126.7961965",
        "z": "14",
    },
    "부천시 오정동": {
        "cortarNm": "오정동",
        "cortarNo": "4119610100",
        "lat": "37.5236082",
        "lon": "126.7961965",
        "z": "14",
    },
    "부천시 오정구 오정동": {
        "cortarNm": "오정동",
        "cortarNo": "4119610100",
        "lat": "37.5236082",
        "lon": "126.7961965",
        "z": "14",
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(description="네이버 부동산 상가(SG) 매물 수집기 (PoC)")
    parser.add_argument("--region", default="부천시 오정동", help="검색 지역명 (예: '부천시 오정동', '오정동')")
    parser.add_argument("--cortar", default="", help="법정동 코드 10자리 직접 지정 (예: 4119610100)")
    parser.add_argument("--lat", default="", help="위도 직접 지정 (예: 37.5236082)")
    parser.add_argument("--lon", default="", help="경도 직접 지정 (예: 126.7961965)")
    parser.add_argument("--z", default="14", help="지도 줌 레벨 (기본: 14)")
    parser.add_argument("--rlet", default="SG", help="매물 유형 코드 (기본: SG=상가)")
    parser.add_argument("--trad", default="A1:B2", help="거래 유형 코드 (A1=매매, B1=전세, B2=월세)")
    parser.add_argument("--max-pages", type=int, default=1, help="수집 최대 페이지 수 (PoC 기본: 1, 0=전체)")
    args = parser.parse_args()

    session = requests.Session()
    session.headers.update(HEADERS)

    if args.cortar and args.lat and args.lon:
        region_info = {
            "cortarNm": args.region.split()[-1],
            "cortarNo": args.cortar,
            "lat": args.lat,
            "lon": args.lon,
            "z": args.z,
        }
        print(f"[1/2] 직접 입력 좌표 사용 -> {region_info}")
    elif args.region in REGION_PRESETS:
        region_info = REGION_PRESETS[args.region]
        print(f"[1/2] 프리셋 좌표 사용 (search/result 생략) -> {region_info}")
    else:
        region_info = fetch_region_info(session, args.region)
        sleep_polite()

    session.headers["Referer"] = (
        f"https://m.land.naver.com/map/"
        f"{region_info['lat']}:{region_info['lon']}:{region_info['z']}:{region_info['cortarNo']}/"
        f"{args.rlet}/{args.trad}"
    )

    all_items: list[dict] = []
    page = 1
    while True:
        items, more = fetch_article_page(
            session=session,
            region_info=region_info,
            rlet_tp_cd=args.rlet,
            trad_tp_cd=args.trad,
            page=page,
        )
        print(f"      page={page} 수집 건수: {len(items)}건 (다음 페이지 존재: {more})")
        if not items:
            break

        all_items.extend(items)
        if args.max_pages > 0 and page >= args.max_pages:
            break
        if not more:
            break

        page += 1
        sleep_polite()

    if not all_items:
        print("수집된 매물이 없습니다.")
        return

    print("\n--- 원본 첫 1건 키 목록 ---")
    print(list(all_items[0].keys()))

    std_df = map_to_standard_df(all_items, args.region)
    raw_df = pd.DataFrame(all_items)

    dong = args.region.split()[-1]
    today = datetime.today().strftime("%y%m%d")
    out_file = f"output_naver_{dong}_{args.rlet}_{today}.xlsx"

    with pd.ExcelWriter(out_file, engine="openpyxl") as writer:
        std_df.to_excel(writer, sheet_name="표준_10컬럼", index=False)
        raw_df.to_excel(writer, sheet_name="raw_data", index=False)

    print(f"\n완료! 총 {len(std_df)}건 저장 -> {out_file}")
    print(std_df[["동", "거래유형", "층", "전용면적(㎡)", "보증금(만 원)", "월세(만 원)", "매매호가(만 원)", "주소(또는 단지명)"]].head(5).to_string(index=False))


if __name__ == "__main__":
    main()
