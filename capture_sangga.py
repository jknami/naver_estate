import json
from playwright.sync_api import sync_playwright

captured = []

with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=False,
        channel="chrome",
        args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
    )
    context = browser.new_context(viewport={"width": 1280, "height": 800}, locale="ko-KR")
    context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
    page = context.new_page()

    def on_request(req):
        if "front-api/v1/article" in req.url and req.method == "POST":
            print(f"\n[CAPTURED] {req.url}")
            captured.append({"url": req.url, "body": req.post_data})

    page.on("request", on_request)
    print("네이버페이 부동산 오정동 상가 지도 접속 중...")
    page.goto(
        "https://fin.land.naver.com/map?center=3z9hew-2AKDu6&zoom=14&tradeTypes=A1-B1&realEstateTypes=D02",
        wait_until="domcontentloaded",
    )
    print("크롬 창이 열리면 30초 안에 아래쪽 '매물' 버튼을 클릭하세요.")
    page.wait_for_timeout(30000)
    browser.close()

with open("sangga_req.json", "w", encoding="utf-8") as f:
    json.dump(captured, f, ensure_ascii=False, indent=2)

print(f"\n완료! 총 {len(captured)}건 저장됨 -> sangga_req.json")