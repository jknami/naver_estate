import os
import random
from datetime import datetime

import pandas as pd
import requests
from playwright.sync_api import sync_playwright

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://m.land.naver.com/",
}


def pnu_to_jibun(pnu):
    """
    19자리 PNU(필지고유번호)에서 지번 문자열 추출
    예: '4119610400102330013' -> '233-13'
    예: '4119610400202330000' -> '산 233'
    """
    if not pnu or len(str(pnu)) != 19 or not str(pnu).isdigit():
        return ""
    s = str(pnu)
    san = "산 " if s[10] == "2" else ""
    bon = int(s[11:15])
    bu = int(s[15:19])
    if bon == 0:
        return ""
    return f"{san}{bon}-{bu}" if bu > 0 else f"{san}{bon}"


def normalize_floor_info(floor_info):
    """
    네이버 부동산 floorInfo 문자열(예: '1/5', 'B1/4', '지하1/4', '저/5')을
    (층_정규화, 총층) 튜플로 변환
    """
    if not floor_info:
        return "", ""
    s = str(floor_info).strip()
    if "/" in s:
        raw_floor, raw_total = s.split("/", 1)
        raw_floor = raw_floor.strip()
        total_floor = raw_total.strip()
    else:
        raw_floor, total_floor = s, ""

    upper = raw_floor.upper()
    if upper.startswith("B") and upper[1:].isdigit():
        floor_norm = f"지하{int(upper[1:])}층"
    elif raw_floor.startswith("지하"):
        floor_norm = raw_floor if raw_floor.endswith("층") else f"{raw_floor}층"
    elif raw_floor.lstrip("-").isdigit():
        num = int(raw_floor)
        floor_norm = f"지하{abs(num)}층" if num < 0 else f"{num}층"
    elif raw_floor in ("저", "중", "고"):
        floor_norm = f"{raw_floor}층"
    elif raw_floor:
        floor_norm = raw_floor if raw_floor.endswith("층") else f"{raw_floor}층"
    else:
        floor_norm = ""

    return floor_norm, total_floor


def get_gu_dong_info(gu_full_name):
    """
    m.land API로 시/도 -> 시/군/구 -> 동 코드 및 좌표 추출
    반환: (gu_code, dongs_list)
    """
    parts = gu_full_name.strip().split()
    if len(parts) == 2:
        sido_name, gu_name = parts
    elif len(parts) == 3:
        sido_name = parts[0]
        gu_name = f"{parts[1]} {parts[2]}"
    else:
        print("입력 형식 오류: '인천시 연수구' 또는 '경기도 부천시 오정구' 형식으로 입력하세요.")
        return "", []

    sido_data = requests.get(
        "https://m.land.naver.com/map/getRegionList?cortarNo=0000000000",
        headers=HEADERS,
        timeout=10,
    ).json()
    sido_code = next(
        (x["CortarNo"] for x in sido_data["result"]["list"] if sido_name in x["CortarNm"]),
        None,
    )
    if not sido_code:
        print(f"시/도 '{sido_name}'을 찾을 수 없습니다.")
        return "", []

    gu_data = requests.get(
        f"https://m.land.naver.com/map/getRegionList?cortarNo={sido_code}",
        headers=HEADERS,
        timeout=10,
    ).json()
    gu_list = gu_data["result"]["list"]

    gu_norm = gu_name.replace(" ", "")
    gu_code = next(
        (x["CortarNo"] for x in gu_list if gu_norm in x["CortarNm"].replace(" ", "")),
        None,
    )
    if not gu_code and len(parts) == 3:
        gu_code = next(
            (x["CortarNo"] for x in gu_list if parts[2] in x["CortarNm"]),
            None,
        )
    if not gu_code:
        print(f"구/시 '{gu_name}'을 찾을 수 없습니다.")
        return "", []

    dong_data = requests.get(
        f"https://m.land.naver.com/map/getRegionList?cortarNo={gu_code}",
        headers=HEADERS,
        timeout=10,
    ).json()

    dongs = [
        {
            "full_name": f"{gu_name} {x['CortarNm']}",
            "cortarNo": str(x["CortarNo"]),
            "lat": float(x.get("MapYCrdn", 0)),
            "lon": float(x.get("MapXCrdn", 0)),
        }
        for x in dong_data["result"]["list"]
    ]
    return str(gu_code), dongs


def build_dong_grid_bboxes(lat, lon, delta=0.015, grid=2):
    """각 동의 중심 좌표 기준으로 영역을 grid x grid 격자로 분할"""
    left_all = lon - delta
    right_all = lon + delta
    bottom_all = lat - delta
    top_all = lat + delta

    step_x = (right_all - left_all) / grid
    step_y = (top_all - bottom_all) / grid

    bboxes = []
    for i in range(grid):
        for j in range(grid):
            bboxes.append(
                {
                    "left": left_all + i * step_x,
                    "right": left_all + (i + 1) * step_x,
                    "bottom": bottom_all + j * step_y,
                    "top": bottom_all + (j + 1) * step_y,
                }
            )
    return bboxes


def fetch_api_in_browser(
    page, endpoint_url, dong_info, bbox, real_estate_types, trade_types, precision=15.0
):
    """브라우저 컨텍스트 내에서 단지 클러스터 POST API 호출"""
    payload = {
        "filter": {
            "tradeTypes": trade_types,
            "realEstateTypes": real_estate_types,
            "roomCount": [],
            "bathRoomCount": [],
            "optionTypes": [],
            "oneRoomShapeTypes": [],
            "moveInTypes": [],
            "filtersExclusiveSpace": False,
            "floorTypes": [],
            "directionTypes": [],
            "hasArticlePhoto": False,
            "isAuthorizedByOwner": False,
            "parkingTypes": [],
            "entranceTypes": [],
            "hasArticle": False,
            "legalDivisionNumbers": [dong_info["cortarNo"]],
            "legalDivisionType": "EUP",
        },
        "boundingBox": bbox,
        "precision": precision,
        "userChannelType": "PC",
    }

    js_code = """
    async ({url, payload}) => {
        const res = await fetch(url, {
            method: 'POST',
            headers: {
                'content-type': 'application/json',
                'accept': 'application/json, text/plain, */*',
            },
            body: JSON.stringify(payload),
        });
        if (!res.ok) return { isSuccess: false, status: res.status };
        return await res.json();
    }
    """
    return page.evaluate(js_code, {"url": endpoint_url, "payload": payload})


def fetch_bounded_articles_in_browser(
    page, dong_info, bbox, real_estate_types, trade_types, size=30
):
    """상가(D02) 등 비단지형 매물의 개별 매물 리스트를 페이지 끝까지 조회"""
    js_code = """
    async ({bbox, realEstateTypes, tradeTypes, size}) => {
        let allItems = [];
        let lastInfo = [];
        let pageCount = 0;

        while (pageCount < 20) {
            pageCount += 1;
            const payload = {
                filter: {
                    tradeTypes: tradeTypes,
                    realEstateTypes: realEstateTypes,
                    roomCount: [],
                    bathRoomCount: [],
                    optionTypes: [],
                    oneRoomShapeTypes: [],
                    moveInTypes: [],
                    filtersExclusiveSpace: false,
                    floorTypes: [],
                    directionTypes: [],
                    hasArticlePhoto: false,
                    isAuthorizedByOwner: false,
                    parkingTypes: [],
                    entranceTypes: [],
                    hasArticle: false,
                },
                boundingBox: bbox,
                precision: 14,
                userChannelType: "PC",
                articlePagingRequest: {
                    size: size,
                    articleSortType: "RANKING_DESC",
                    lastInfo: lastInfo,
                },
            };

            const res = await fetch('https://fin.land.naver.com/front-api/v1/article/boundedArticles', {
                method: 'POST',
                headers: {
                    'content-type': 'application/json',
                    'accept': 'application/json, text/plain, */*',
                },
                body: JSON.stringify(payload),
            });

            if (!res.ok) {
                return { isSuccess: false, status: res.status, list: allItems };
            }

            const data = await res.json();
            const result = data && data.result ? data.result : {};
            const items = result.list || result.articles || [];
            if (!items || items.length === 0) break;

            allItems = allItems.concat(items);

            if (!result.hasNextPage) break;
            if (result.lastInfo) {
                lastInfo = result.lastInfo;
            } else {
                break;
            }
        }
        return { isSuccess: true, list: allItems };
    }
    """
    try:
        return page.evaluate(
            js_code,
            {
                "bbox": bbox,
                "realEstateTypes": real_estate_types,
                "tradeTypes": trade_types,
                "size": size,
            },
        )
    except Exception as e:
        return {"isSuccess": False, "error": str(e), "list": []}


def fetch_article_pnu_in_browser(page, article_number):
    """
    상가 개별 매물번호로 PNU(필지고유번호 19자리) 조회
    (front-api/v1/article/key?articleNumber=...)
    """
    js_code = """
    async (articleNumber) => {
        try {
            const res = await fetch(`https://fin.land.naver.com/front-api/v1/article/key?articleNumber=${articleNumber}`, {
                method: 'GET',
                headers: { 'accept': 'application/json, text/plain, */*' }
            });
            if (!res.ok) return "";
            const data = await res.json();
            const r = data && data.result ? data.result : {};
            const k = r.key || {};
            return k.pnu || "";
        } catch (e) {
            return "";
        }
    }
    """
    try:
        return page.evaluate(js_code, str(article_number)) or ""
    except Exception:
        return ""


def fetch_complex_info_in_browser(page, complex_number):
    """단지번호로 단지명·상세주소(지번 포함)·좌표·단지스펙 조회"""
    js_code = """
    async (complexNumber) => {
        try {
            const res = await fetch(`https://fin.land.naver.com/front-api/v1/complex?complexNumber=${complexNumber}`, {
                method: 'GET',
                headers: { 'accept': 'application/json, text/plain, */*' }
            });
            if (!res.ok) return null;
            const data = await res.json();
            const r = data && data.result ? data.result : {};
            const addr = r.address || {};
            const coords = r.coordinates || {};
            const parking = r.parkingInfo || {};

            const fullAddr = [addr.city, addr.division, addr.sector, addr.jibun]
                .filter(Boolean)
                .join(' ')
                .trim();

            return {
                name: r.name || "",
                address: fullAddr,
                legalDivisionNumber: addr.legalDivisionNumber || "",
                lat: coords.yCoordinate || null,
                lon: coords.xCoordinate || null,
                totalHouseholdNumber: r.totalHouseholdNumber || "",
                useApprovalDate: r.useApprovalDate || "",
                totalParkingCount: parking.totalParkingCount || "",
                constructionCompany: r.constructionCompany || "",
            };
        } catch (e) {
            return null;
        }
    }
    """
    try:
        return page.evaluate(js_code, str(complex_number)) or {}
    except Exception:
        return {}


def fetch_complex_articles_in_browser(page, complex_number, trade_types, size=30):
    """특정 단지의 개별 매물 리스트를 페이지 끝까지 모두 조회"""
    js_code = """
    async ({complexNumber, tradeTypes, size}) => {
        let allItems = [];
        let lastInfo = [];
        let pageCount = 0;

        while (pageCount < 20) {
            pageCount += 1;
            const payload = {
                size: size,
                complexNumber: String(complexNumber),
                tradeTypes: tradeTypes,
                pyeongTypes: [],
                dongNumbers: [],
                userChannelType: "PC",
                articleSortType: "RANKING_DESC",
                seed: "",
                lastInfo: lastInfo
            };

            const res = await fetch('https://fin.land.naver.com/front-api/v1/complex/article/list', {
                method: 'POST',
                headers: {
                    'content-type': 'application/json',
                    'accept': 'application/json, text/plain, */*',
                },
                body: JSON.stringify(payload),
            });

            if (!res.ok) {
                return { isSuccess: false, status: res.status, list: allItems };
            }

            const data = await res.json();
            const result = data && data.result ? data.result : {};
            const items = result.list || result.articles || [];
            if (!items || items.length === 0) break;

            allItems = allItems.concat(items);

            if (!result.hasNextPage) break;
            if (result.lastInfo) {
                lastInfo = result.lastInfo;
            } else {
                break;
            }
        }
        return { isSuccess: true, list: allItems };
    }
    """
    try:
        return page.evaluate(
            js_code,
            {"complexNumber": str(complex_number), "tradeTypes": trade_types, "size": size},
        )
    except Exception as e:
        return {"isSuccess": False, "error": str(e), "list": []}


def parse_article_item(
    complex_no,
    complex_info,
    item,
    target_gu_prefix="",
    fallback_lat=None,
    fallback_lon=None,
    fallback_addr="",
):
    """개별 매물 1건(dict)을 엑셀 1행으로 변환"""
    rep = item.get("representativeArticleInfo") or item
    price_info = rep.get("priceInfo") or {}
    space_info = rep.get("spaceInfo") or {}
    detail = rep.get("articleDetail") or {}
    broker = rep.get("brokerInfo") or {}
    verify = rep.get("verificationInfo") or {}

    c_info = complex_info or {}
    complex_name = c_info.get("name") or ""
    complex_addr = c_info.get("address") or ""
    complex_legal_no = str(c_info.get("legalDivisionNumber") or "")

    raw_addr = rep.get("address") or detail.get("address") or {}
    addr_coords = {}
    item_legal_no = ""
    item_addr = ""
    if isinstance(raw_addr, dict):
        addr_coords = raw_addr.get("coordinates") or {}
        item_legal_no = str(raw_addr.get("legalDivisionNumber") or "")
        item_addr = " ".join(
            x
            for x in [raw_addr.get("city"), raw_addr.get("division"), raw_addr.get("sector"), raw_addr.get("jibun")]
            if x
        ).strip()
    else:
        item_addr = str(raw_addr or detail.get("exposureAddress") or "")

    legal_dong_no = complex_legal_no or item_legal_no
    address = complex_addr or item_addr or fallback_addr or ""

    # 타 지역 매물 원천 차단
    if target_gu_prefix and legal_dong_no and not legal_dong_no.startswith(target_gu_prefix):
        return None

    coords = rep.get("coordinates") or item.get("coordinates") or {}
    lat = (
        c_info.get("lat")
        or addr_coords.get("yCoordinate")
        or coords.get("yCoordinate")
        or rep.get("latitude")
        or item.get("latitude")
        or fallback_lat
    )
    lon = (
        c_info.get("lon")
        or addr_coords.get("xCoordinate")
        or coords.get("xCoordinate")
        or rep.get("longitude")
        or item.get("longitude")
        or fallback_lon
    )

    raw_floor_info = detail.get("floorInfo") or rep.get("floorInfo")
    floor_norm, total_floor = normalize_floor_info(raw_floor_info)

    return {
        "법정동코드": legal_dong_no,
        "PNU": "",
        "주소": address,
        "위도": lat,
        "경도": lon,
        "단지번호": complex_no,
        "단지명": complex_name or rep.get("articleName") or "",
        "매물번호": rep.get("articleNumber"),
        "매물명": rep.get("articleName") or complex_name or "",
        "거래유형": rep.get("tradeType"),
        "부동산유형": rep.get("realEstateType"),
        "매매가": price_info.get("dealPrice"),
        "보증금": price_info.get("warrantyPrice"),
        "월세": price_info.get("rentPrice"),
        "계약/공급면적": space_info.get("supplySpace"),
        "전용면적": space_info.get("exclusiveSpace"),
        "동정보": rep.get("dongName") or detail.get("dongName"),
        "층정보": raw_floor_info,
        "층_정규화": floor_norm,
        "총층": total_floor,
        "방향": detail.get("direction") or rep.get("direction"),
        "총세대수": c_info.get("totalHouseholdNumber", ""),
        "사용승인일": c_info.get("useApprovalDate", ""),
        "총주차대수": c_info.get("totalParkingCount", ""),
        "시공사": c_info.get("constructionCompany", ""),
        "특징설명": detail.get("articleFeatureDescription") or rep.get("articleFeatureDescription"),
        "확인매물일": verify.get("articleConfirmDate") if isinstance(verify, dict) else "",
        "중개사": broker.get("brokerageName") or "",
    }


def main():
    gu = input('지역을 입력하세요 (예: "인천시 연수구" 또는 "경기도 부천시 오정구"): ').strip()
    gu_code, dongs = get_gu_dong_info(gu)
    if not dongs:
        return

    gu_prefix = gu_code[:5]
    print(f"대상 구 코드: {gu_code} (필터링 기준: {gu_prefix})")
    print("추출된 동 리스트:", [d["full_name"] for d in dongs])

    print("\n수집할 유형을 선택하세요:")
    print("  1: 아파트 (A01)")
    print("  2: 오피스텔 (A04)")
    print("  3: 분양권-아파트 (B01)")
    print("  4: 분양권-오피스텔 (B02)")
    print("  5: 상가/점포 (D02)")
    choice = input("선택 (1~5, 기본 1): ").strip()

    type_config = {
        "1": {"label": "아파트", "codes": ["A01"], "is_sangga": False},
        "2": {"label": "오피스텔", "codes": ["A04"], "is_sangga": False},
        "3": {"label": "분양권_아파트", "codes": ["B01"], "is_sangga": False},
        "4": {"label": "분양권_오피스텔", "codes": ["B02"], "is_sangga": False},
        "5": {"label": "상가", "codes": ["D02"], "is_sangga": True},
    }
    selected = type_config.get(choice, type_config["1"])
    real_estate_types = selected["codes"]
    is_sangga = selected["is_sangga"]
    label = selected["label"]

    print("\n거래 유형을 선택하세요:")
    print("  1: 매매 (A1)")
    print("  2: 전세 (B1)")
    print("  3: 월세 (B2)")
    print("  4: 전체 (매매+전세+월세)")
    trade_choice = input("선택 (1~4, 기본 1): ").strip()

    trade_config = {
        "1": {"label": "매매", "codes": ["A1"]},
        "2": {"label": "전세", "codes": ["B1"]},
        "3": {"label": "월세", "codes": ["B2"]},
        "4": {"label": "전체", "codes": ["A1", "B1", "B2"]},
    }
    selected_trade = trade_config.get(trade_choice, trade_config["1"])
    trade_types = selected_trade["codes"]
    trade_label = selected_trade["label"]

    save_dir = "output_naver_estate"
    os.makedirs(save_dir, exist_ok=True)
    complex_meta = {}
    article_rows = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
                    headless=True,
                    channel="chrome",
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                    ],
                )
        context = browser.new_context(
                    viewport={"width": 1280, "height": 800},
                    locale="ko-KR",
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36"
                    ),
                )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )

        page = context.new_page()
        print(f"\n[{label} / {trade_label}] 네이버페이 부동산 메인 접속 중 (세션·쿠키 초기화)...")
        page.goto("https://fin.land.naver.com/", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(5000)

        for idx, dong in enumerate(dongs, start=1):
            print(f"\n[{idx}/{len(dongs)}] {dong['full_name']} (cortarNo={dong['cortarNo']}) 조회 중...")
            bboxes = build_dong_grid_bboxes(dong["lat"], dong["lon"], delta=0.015, grid=2)

            if is_sangga:
                dong_raw = 0
                dong_kept = 0
                for g_idx, bbox in enumerate(bboxes, start=1):
                    res_art = fetch_bounded_articles_in_browser(
                        page, dong, bbox, real_estate_types, trade_types, size=30
                    )
                    if res_art.get("isSuccess"):
                        items = res_art.get("list") or []
                        dong_raw += len(items)
                        kept_in_grid = 0
                        for item in items:
                            row = parse_article_item(
                                "",
                                {},
                                item,
                                target_gu_prefix=gu_prefix,
                                fallback_lat=dong["lat"],
                                fallback_lon=dong["lon"],
                                fallback_addr=dong["full_name"],
                            )
                            if row is not None:
                                article_rows.append(row)
                                kept_in_grid += 1
                        dong_kept += kept_in_grid
                        print(f"  - 구역 {g_idx}/4 [상가 개별매물]: 전체 {len(items)}건 중 대상지역 {kept_in_grid}건")
                    else:
                        print(f"  - 구역 {g_idx}/4 [상가 개별매물]: 실패 (status={res_art.get('status')})")
                    page.wait_for_timeout(int(random.uniform(900, 1400)))
                print(f"  => {dong['full_name']} 완료 (원본 {dong_raw}건 -> 대상지역 {dong_kept}건)")
            else:
                endpoint_url = "https://fin.land.naver.com/front-api/v1/complex/complexClusters"
                for g_idx, bbox in enumerate(bboxes, start=1):
                    try:
                        res = fetch_api_in_browser(
                            page, endpoint_url, dong, bbox, real_estate_types, trade_types, precision=15.0
                        )
                        if res.get("isSuccess"):
                            result = res.get("result") or {}
                            clusters = result.get("clusters") or []
                            total = result.get("totalCount", 0)
                            print(f"  - 구역 {g_idx}/4 [{label}/{trade_label}]: {len(clusters)}건 / totalCount {total}")
                            for c in clusters:
                                cno = str(c.get("complexNumber") or "")
                                if cno:
                                    coords = c.get("coordinates") or {}
                                    complex_meta[cno] = {
                                        "dong_name": dong["full_name"],
                                        "lat": coords.get("yCoordinate") or dong["lat"],
                                        "lon": coords.get("xCoordinate") or dong["lon"],
                                    }
                        else:
                            print(f"  - 구역 {g_idx}/4 [{label}/{trade_label}]: 실패 (status={res.get('status')})")
                    except Exception as e:
                        print(f"  - 구역 {g_idx}/4 [{label}/{trade_label}]: 예외 발생 ({e})")

                    page.wait_for_timeout(int(random.uniform(900, 1400)))

        # 상가 2단계: 중복 제거된 대상 지역 매물만 PNU 조회 -> 정확한 지번 주소 완성
        if is_sangga and article_rows:
            unique_map = {}
            for r in article_rows:
                ano = r.get("매물번호")
                if ano and ano not in unique_map:
                    unique_map[ano] = r

            total_s = len(unique_map)
            filtered_out = 0
            print(f"\n=== 상가 상세 지번(PNU) 조회 시작 (총 {total_s}건) ===")
            article_rows = []
            for i, (ano, row) in enumerate(unique_map.items(), start=1):
                pnu = fetch_article_pnu_in_browser(page, ano)
                # 2차 지역 필터링: PNU 앞 5자리로 타 지역 매물 최종 차단
                if pnu and gu_prefix and not str(pnu).startswith(gu_prefix):
                    filtered_out += 1
                    continue
                jibun = pnu_to_jibun(pnu)
                row["PNU"] = pnu
                if not row["법정동코드"] and len(str(pnu)) >= 10:
                    row["법정동코드"] = str(pnu)[:10]
                addr_tokens = row["주소"].split() if row["주소"] else []
                if jibun and row["주소"] and (not addr_tokens or addr_tokens[-1] != jibun):
                    row["주소"] = f"{row['주소']} {jibun}".strip()
                article_rows.append(row)
                if i % 10 == 0 or i == total_s:
                    print(f"  진행: {i}/{total_s} (최근: {row['주소']})")
                page.wait_for_timeout(int(random.uniform(120, 250)))
            if filtered_out:
                print(f"  [2차 필터] PNU 기준 타 지역 매물 {filtered_out}건 제외")

        # 단지형 2단계: 단지별 상세정보(지번 포함) + 개별 매물 전부 수집
        if not is_sangga and complex_meta:
            total_c = len(complex_meta)
            print(f"\n=== 개별 매물 수집 시작 (총 {total_c}개 단지) ===")
            for i, (cno, meta) in enumerate(sorted(complex_meta.items()), start=1):
                dong_name = meta["dong_name"]
                c_info = fetch_complex_info_in_browser(page, cno)
                cname = c_info.get("name") or cno
                c_addr = c_info.get("address") or dong_name
                c_lat = c_info.get("lat") or meta.get("lat")
                c_lon = c_info.get("lon") or meta.get("lon")

                res_art = fetch_complex_articles_in_browser(page, cno, trade_types, size=30)
                items = res_art.get("list") or []

                print(f"  [{i}/{total_c}] {cname} ({c_addr}) -> 개별 매물 {len(items)}건")
                for item in items:
                    row = parse_article_item(
                        cno,
                        c_info,
                        item,
                        target_gu_prefix=gu_prefix,
                        fallback_lat=c_lat,
                        fallback_lon=c_lon,
                        fallback_addr=c_addr,
                    )
                    if row is not None:
                        article_rows.append(row)

                page.wait_for_timeout(int(random.uniform(350, 700)))

        browser.close()

    if not article_rows:
        print(f"\n수집된 [{label}/{trade_label}] 대상 지역 매물이 없습니다.")
        return

    df = pd.DataFrame(article_rows).drop_duplicates(subset=["매물번호"])
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_xlsx = os.path.join(save_dir, f"{gu.replace(' ', '_')}_{label}_{trade_label}_정밀추출_{ts}.xlsx")
    df.to_excel(out_xlsx, index=False)

    print("\n=== 완료 ===")
    print(f"총 수집 건수(대상 지역, 중복 제거): {len(df)}건")
    print(f"엑셀 저장 위치: {out_xlsx}")
    print(df.head(10))


if __name__ == "__main__":
    main()