import json
from playwright.sync_api import sync_playwright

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

    res = page.evaluate("""
        async () => {
            const urls = [
                'https://fin.land.naver.com/front-api/v1/complex?complexNumber=209917',
                'https://fin.land.naver.com/front-api/v1/complex/info?complexNumber=209917'
            ];
            const out = {};
            for (const u of urls) {
                const r = await fetch(u, { headers: { 'accept': 'application/json' } });
                out[u] = r.ok ? await r.json() : { status: r.status };
            }
            return out;
        }
    """)
    browser.close()

with open("complex_sample.json", "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=2)

print("완료! -> complex_sample.json 저장됨")