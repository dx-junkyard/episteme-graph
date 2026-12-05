"""カードを 1 枚ずつ撮る（描画用コンテナの中で動かす）。/work = 作業フォルダ、/fe = frontend/public。"""
import json, sys, asyncio
from playwright.async_api import async_playwright

async def main():
    data = json.load(open("/work/out/cards.json", encoding="utf-8"))
    only = set(sys.argv[1:])
    keys = [c["key"] for c in data["cards"] if not only or c["key"] in only]
    report = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--allow-file-access-from-files"])
        page = await browser.new_page(viewport={"width": 628, "height": 900}, device_scale_factor=1.5)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for key in keys:
            errors.clear()
            await page.goto("file:///work/out/gallery_container.html?card=" + key)
            await page.wait_for_selector("body[data-mc-ready='1']", timeout=15000)
            await page.wait_for_timeout(250)
            card = page.locator(".mc-card").first
            info = await page.evaluate("""() => { const c = document.querySelector('.mc-card'); if (!c) return null;
              const cd = window.MC_DATA.cards.find(x => x.key === c.dataset.card).card;
              return { pic: !!c.querySelector('.mc-pic svg, .mc-pic canvas, .mc-pic .pp-board *'), wantsPic: !!(cd.picture) && !(cd.sketch),
                       sketch: !!c.querySelector('.mc-sketch svg'), wantsSketch: !!(cd.sketch),
                       mathFailed: c.querySelectorAll('[data-eg-math-failed], .katex-error').length, mathDropped: c.querySelectorAll('[data-mc-math-dropped]').length, height: Math.round(c.getBoundingClientRect().height),
                       overflowX: Array.from(c.querySelectorAll('.mc-form, .mc-ex-eq, .mc-one, .mc-sib, .mc-box')).some(n => n.scrollWidth > n.clientWidth + 2) }; }""")
            name = key.replace(":", "__").replace(".", "_") + ".png"
            if info: await card.screenshot(path="/work/shots/" + name)
            report.append({"key": key, "file": name, "info": info, "errors": list(errors)})
        await browser.close()
    json.dump(report, open("/work/out/shoot_report.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    bad = [r for r in report if (not r["info"]) or r["errors"] or r["info"]["mathFailed"] or (r["info"]["wantsPic"] and not r["info"]["pic"]) or (r["info"]["wantsSketch"] and not r["info"]["sketch"])]
    print(f"shot={len(report)} with_problems={len(bad)}")
    for r in bad[:30]: print(" -", r["key"], r["info"], r["errors"][:1])

asyncio.run(main())
