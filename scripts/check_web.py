import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parent.parent
BASE='http://127.0.0.1:8770'
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless=True)
    context=browser.new_context(viewport={'width':1280,'height':900},record_video_dir=str(ROOT/'artifacts/video'),record_video_size={'width':1280,'height':900},reduced_motion='reduce')
    page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
    page.goto(BASE,wait_until='networkidle')
    expect(page.locator('#landing')).to_be_visible();page.evaluate('document.fonts.ready')
    page.screenshot(path=str(ROOT/'artifacts/landing-final.png'))
    page.wait_for_timeout(2500)
    page.locator('#enter').click();expect(page.locator('#music')).to_have_text('Music on ♫')
    page.locator('#music').click();expect(page.locator('#music')).to_have_text('Music off')
    page.locator('#guide-demo').click()
    expect(page.locator('#story-dialog')).to_be_visible()
    expect(page.locator('#story-correction')).to_be_enabled(timeout=180000)
    expect(page.locator('#story-content')).to_contain_text('7 December') if '7 December' in page.locator('#story-content').inner_text() else expect(page.locator('#story-content')).to_contain_text('December 7')
    page.wait_for_timeout(2200)
    page.locator('#story-correction').click()
    expect(page.locator('#story-content .stale-banner')).to_be_visible(timeout=10000)
    page.wait_for_timeout(1800)
    page.locator('#story-update').click()
    expect(page.locator('#story-content .comparison')).to_be_visible(timeout=180000)
    expect(page.locator('#story-content .stale-banner')).to_have_count(0)
    expect(page.locator('#story-content')).to_contain_text('Ambulances',ignore_case=True)
    page.screenshot(path=str(ROOT/'artifacts/correction-final.png'),full_page=True)
    page.locator('#question').fill('Which vehicles are exempt in the revised notice?')
    page.locator('#ask-form button').click()
    expect(page.locator('.answer')).to_be_visible(timeout=180000)
    page.wait_for_timeout(2000)
    page.locator('[data-close=story-dialog]').click()
    expect(page.locator('#task-panel')).to_contain_text('completed',timeout=15000)
    page.locator('[data-nav=saved]').click()
    expect(page.locator('#feed-title')).to_contain_text('Worth returning')
    page.locator('[data-nav=feed]').click()
    for width in [390,768,1280]:
        page.set_viewport_size({'width':width,'height':844});page.wait_for_timeout(400)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
    page.set_viewport_size({'width':390,'height':844});page.goto(BASE,wait_until='networkidle');page.screenshot(path=str(ROOT/'artifacts/landing-phone-final.png'))
    page.locator('#landing-skip').click()
    page.locator('#settings').click();page.locator('#text-size').select_option('large');page.locator('#motion-off').check();page.locator('[data-close=settings-dialog]').click()
    expect(page.locator('body')).to_have_class('large-text no-motion')
    assert not errors,errors
    video=page.video
    context.close()
    video.save_as(str(ROOT/'artifacts/judge-demo.webm'))
    browser.close()
    (ROOT/'artifacts/web-verification.json').write_text(json.dumps({'passed':True,'widths':[390,768,1280],'javascript_errors':errors,'checks':['landing entry','gesture music','quiet entry','real-model replay','immediate stale edition','revised summary','cited followup','saved navigation','preferences','responsive overflow']},indent=2))
    print('Full web flow passed',flush=True)
