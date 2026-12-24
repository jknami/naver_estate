import json
from playwright.sync_api import sync_playwright

# 테스트할 상가 매물번호 (원종동 일반상가)
ARTICLE_NO = "2670131059"

with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=False,
        channel="chrome",
        args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
    )
    context = browser.new_context(viewport={"width": 1280, "height": 800}, locale="ko-KR")
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
    )
    page = context.new_page()
    page.goto("https://fin.land.naver.com/", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(3000)

    res = page.evaluate(
        """
        async (articleNo) => {
            const urls = [
                `https://fin.land.naver.com/front-api/v1/article/basicInfo?articleNumber=${articleNo}&realEstateType=D02&tradeType=A1`,
                `https://fin.land.naver.com/front-api/v1/article/key?articleNumber=${articleNo}`,
                `https://fin.land.naver.com/front-api/v1/article/basicInfo?articleNumber=${articleNo}`
            ];
            const out = {};
            for (const u of urls) {
                try {
                    const r = await fetch(u, { headers: { 'accept': 'application/json' } });
                    out[u] = r.ok ? await r.json() : { status: r.status };
                } catch (e) {
                    out[u] = { error: String(e) };
                }
            }
            return out;
        }
        """,
        ARTICLE_NO,
    )
    browser.close()

with open("sangga_detail_sample.json", "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=2)

print("완료! -> sangga_detail_sample.json 저장됨")