# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.55.0", "pytest>=8,<10", "Pillow>=11,<13"]
# ///
"""Python Playwright UI checks. Run: uv run tests/ui.py --install-browser --neural"""
import argparse
import base64
from functools import partial
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from uuid import uuid4

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from model_assets import prepare_models
from multiuser import SiteHandler, Storage

expect.set_options(timeout=10000)


class QuietHandler(SiteHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope='session')
def live_server(tmp_path_factory):
    if os.environ.get('UI_NEURAL'):
        prepare_models(ROOT / 'models')
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=str(ROOT)))
    server.store = Storage(tmp_path_factory.mktemp('community'))
    server.secure_cookies = False
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture(scope='session')
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not bool(os.environ.get('UI_HEADED')))
        yield browser
        browser.close()


@pytest.fixture
def page(browser, live_server):
    context = browser.new_context(viewport={'width': 1440, 'height': 1080}, color_scheme='light')
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(live_server)
    expect(page.locator('#community-nav')).to_be_visible()
    yield page
    context.close()
    assert not errors, f'Browser JavaScript errors: {errors}'


@pytest.fixture
def picture():
    image = Image.new('RGB', (320, 240))
    image.putdata([(x * 255 // 320, y * 255 // 240, 140) for y in range(240) for x in range(320)])
    stream = BytesIO()
    image.save(stream, 'PNG')
    return stream.getvalue()


def screenshot(page, name):
    output = Path(os.environ.get('UI_ARTIFACTS', str(ROOT / 'test-results' / 'ui')))
    output.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(output / f'{name}.png'), full_page=not bool(page.locator('dialog[open]').count()), animations='disabled')


def assert_no_overflow(page):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Page overflows horizontally'
    for dialog in page.locator('dialog[open]').all():
        assert dialog.evaluate('(el) => el.scrollWidth <= el.clientWidth'), 'Dialog overflows horizontally'


def assert_centered(page, selector):
    measurements = page.locator(selector).evaluate('''el => {
        const box=el.getBoundingClientRect();
        const range=document.createRange(); range.selectNodeContents(el);
        const text=range.getBoundingClientRect();
        return {delta: Math.abs((text.left+text.right)/2-(box.left+box.right)/2), style:getComputedStyle(el).textAlign};
    }''')
    assert measurements['delta'] < 2, f'{selector} text is not centered: {measurements}'


def sign_up(page, username=None):
    username = username or f'ui_{uuid4().hex[:12]}'
    page.locator('#login-open').click()
    page.locator('#auth-switch').click()
    page.locator('#auth-username').fill(username)
    page.locator('#auth-display').fill('Glass Artist')
    page.locator('#auth-password').fill('a good test password')
    page.locator('#auth-submit').click()
    expect(page.locator('#auth-dialog')).not_to_be_visible()
    expect(page.locator('#account-label')).to_have_text('@' + username)
    return username


def upload(page, picture, role='base'):
    page.locator(f'#{role}-file').set_input_files({'name': f'{role}.png', 'mimeType': 'image/png', 'buffer': picture})
    expect(page.locator(f'#{role}-preview')).to_be_visible()


def inject_result(page, picture):
    # Isolates publishing UI from neural downloads; a separate test runs actual inference.
    page.evaluate('''async data => {
        const blob=await (await fetch('data:image/png;base64,'+data)).blob();
        document.dispatchEvent(new CustomEvent('studio:result',{detail:{blob,width:320,height:240}}));
        document.getElementById('input-screen').hidden=true;
        document.getElementById('result-screen').hidden=false;
    }''', base64.b64encode(picture).decode())


def publish(page, picture, title):
    inject_result(page, picture)
    page.locator('#share-title').fill(title)
    page.locator('#share-consent').check()
    page.locator('#share-submit').click()
    expect(page.locator('#share-message a')).to_be_visible()
    page.locator('#share-message a').click()
    expect(page.get_by_role('heading', name=title, exact=True)).to_be_visible()


@pytest.mark.parametrize('width,theme', [(1440, 'light'), (1440, 'dark'), (768, 'dark'), (390, 'light'), (390, 'dark'), (320, 'dark')])
def test_themes_responsive_layout_and_auth_alignment(page, width, theme):
    page.set_viewport_size({'width': width, 'height': 1000 if width > 600 else 844})
    page.emulate_media(color_scheme=theme)
    expect(page.locator('html')).to_have_attribute('data-theme', theme)
    assert_no_overflow(page)
    assert_centered(page, '#login-open')
    screenshot(page, f'studio-{width}-{theme}')
    page.locator('#login-open').click()
    expect(page.locator('#auth-username')).to_be_focused()
    assert_centered(page, '#auth-submit')
    assert_centered(page, '#auth-switch')
    fields = page.locator('#auth-username').bounding_box()
    action = page.locator('#auth-submit').bounding_box()
    assert abs(fields['x'] - action['x']) < 1
    assert abs(fields['width'] - action['width']) < 1
    assert_no_overflow(page)
    screenshot(page, f'login-{width}-{theme}')
    page.locator('#auth-switch').click()
    assert_centered(page, '#auth-submit')
    assert_centered(page, '#auth-switch')
    expect(page.locator('#auth-display')).to_be_visible()
    assert_no_overflow(page)
    screenshot(page, f'signup-{width}-{theme}')


def test_dialog_keyboard_and_password_visibility(page):
    page.locator('#login-open').click()
    page.locator('#auth-password').fill('test password')
    page.locator('#password-toggle').click()
    expect(page.locator('#auth-password')).to_have_attribute('type', 'text')
    expect(page.locator('#password-toggle')).to_have_attribute('aria-pressed', 'true')
    page.locator('#password-toggle').click()
    expect(page.locator('#auth-password')).to_have_attribute('type', 'password')
    page.keyboard.press('Escape')
    expect(page.locator('#auth-dialog')).not_to_be_visible()
    expect(page.locator('#login-open')).to_be_focused()
    page.locator('#login-open').press('Enter')
    expect(page.locator('#auth-password')).to_have_value('')
    page.locator('[data-close="auth-dialog"]').click()


def test_auth_validation_failure_loading_and_recovery(page):
    requests = []
    page.on('request', lambda request: requests.append(request.url) if '/api/auth/' in request.url else None)
    page.locator('#login-open').click()
    page.locator('#auth-submit').click()
    assert not requests
    page.locator('#auth-username').fill('missing_user')
    page.locator('#auth-password').fill('incorrect password')
    page.route('**/api/auth/login', lambda route: route.fulfill(status=401, content_type='application/json', body=json.dumps({'error': 'Incorrect username or password.'})))
    page.locator('#auth-submit').click()
    expect(page.locator('#auth-error')).to_have_text('Incorrect username or password.')
    expect(page.locator('#auth-submit')).to_be_enabled()
    expect(page.locator('#auth-switch')).to_be_enabled()
    expect(page.locator('#auth-form')).to_have_attribute('aria-busy', 'false')
    page.unroute('**/api/auth/login')
    page.locator('[data-close="auth-dialog"]').click()
    sign_up(page)


@pytest.mark.parametrize('width', [1440, 390])
def test_signup_logout_login_and_session_persistence(page, width):
    page.set_viewport_size({'width': width, 'height': 900})
    username = sign_up(page)
    page.reload()
    expect(page.locator('#account-label')).to_have_text('@' + username)
    page.locator('#logout').click()
    expect(page.locator('#login-open')).to_be_visible()
    page.reload()
    page.locator('#login-open').click()
    page.locator('#auth-username').fill(username)
    page.locator('#auth-password').fill('a good test password')
    page.locator('#auth-submit').click()
    expect(page.locator('#auth-dialog')).not_to_be_visible()
    expect(page.locator('#account-label')).to_have_text('@' + username)


def test_theme_persistence_and_system_preference(page):
    page.locator('#theme-toggle').click()
    expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
    page.reload()
    expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
    page.emulate_media(color_scheme='light')
    expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
    page.locator('#theme-toggle').click()
    expect(page.locator('html')).to_have_attribute('data-theme', 'light')


def test_upload_file_validation_and_settings(page, picture):
    expect(page.locator('#generate')).to_be_disabled()
    page.locator('#base-file').set_input_files({'name': 'bad.txt', 'mimeType': 'text/plain', 'buffer': b'not an image'})
    expect(page.locator('#status')).to_have_text('Choose a JPG, PNG, or WebP image.')
    upload(page, picture)
    expect(page.locator('#generate')).to_be_disabled()
    upload(page, picture, 'style')
    expect(page.locator('#generate')).to_be_enabled()
    page.locator('#strength').fill('40')
    expect(page.locator('#strength-value')).to_have_text('40%')
    page.locator('#size').select_option('2048')
    expect(page.locator('#size')).to_have_value('2048')


def test_logged_out_feed_prompts_and_accessibility_names(page):
    page.get_by_role('link', name='My feed', exact=True).click()
    expect(page.get_by_role('heading', name='My feed', exact=True)).to_be_visible()
    page.locator('.empty-community button').click()
    expect(page.get_by_role('dialog', name='Log in', exact=True)).to_be_visible()
    expect(page.get_by_label('Password', exact=True)).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('.empty-community button')).to_be_focused()


@pytest.mark.parametrize('role', ['base', 'style'])
def test_donate_consent_library_reuse_and_delete(page, picture, role):
    if role == 'style':
        page.set_viewport_size({'width': 390, 'height': 844})
    sign_up(page)
    upload(page, picture, role)
    page.locator(f'#{role}-donate').click()
    title = f'Donated {role} {uuid4().hex[:8]}'
    page.locator('#donate-title').fill(title)
    page.locator('#donate-submit').click()
    expect(page.locator('#donate-dialog')).to_be_visible()
    assert not page.locator('#donate-consent').is_checked()
    page.locator('#donate-consent').check()
    page.locator('#donate-submit').click()
    expect(page.locator('#donate-dialog')).not_to_be_visible()
    card = page.locator('.image-card').filter(has=page.get_by_role('heading', name=title, exact=True))
    expect(card).to_be_visible()
    screenshot(page, f'library-{role}')
    target = 'style' if role == 'base' else 'base'
    card.get_by_role('button', name=f'Use as {target}', exact=True).click()
    expect(page.locator('#input-screen')).to_be_visible()
    expect(page.locator(f'#{target}-preview')).to_be_visible()
    page.get_by_role('link', name='Image library', exact=True).click()
    page.get_by_role('link', name='Base images' if role == 'base' else 'Style references', exact=True).click()
    page.once('dialog', lambda dialog: dialog.accept())
    card.get_by_role('button', name='Remove', exact=True).click()
    expect(page.get_by_role('heading', name=title, exact=True)).not_to_be_visible()


def test_profile_bio_avatar_removal_and_mobile_layout(page, picture):
    sign_up(page)
    page.locator('#my-profile-link').click()
    editor = page.locator('.profile-editor')
    editor.get_by_label('Display name', exact=True).fill('Violet Artist')
    editor.get_by_label('Bio', exact=True).fill('Color, light, and a little experimentation. <script>literal</script>')
    editor.get_by_label('Profile picture', exact=True).set_input_files({'name':'avatar.png','mimeType':'image/png','buffer':picture})
    editor.get_by_role('button', name='Save profile', exact=True).click()
    expect(page.get_by_role('heading', name='Violet Artist', exact=True)).to_be_visible()
    expect(page.locator('.profile-bio')).to_contain_text('<script>literal</script>')
    page.locator('img.profile-avatar').evaluate('(el) => el.decode()')
    assert page.locator('img.profile-avatar').evaluate('(el) => el.naturalWidth') == 256
    screenshot(page, 'profile-desktop')
    page.set_viewport_size({'width':390,'height':844})
    assert_no_overflow(page)
    screenshot(page, 'profile-mobile')
    editor.get_by_label('Remove current profile picture').check()
    editor.get_by_role('button', name='Save profile', exact=True).click()
    expect(page.locator('.avatar-placeholder')).to_be_visible()


@pytest.mark.parametrize('width', [1440, 390])
def test_publish_consent_gallery_feed_profile_and_remove(page, picture, width):
    page.set_viewport_size({'width': width, 'height': 900})
    sign_up(page)
    inject_result(page, picture)
    title = f'Glass study {uuid4().hex[:8]}'
    page.locator('#share-title').fill(title)
    page.locator('#share-submit').click()
    assert not page.locator('#share-consent').is_checked()
    expect(page.locator('#share-message')).to_be_empty()
    page.locator('#share-consent').check()
    page.locator('#share-submit').click()
    page.locator('#share-message a').click()
    expect(page.get_by_role('heading', name=title, exact=True)).to_be_visible()
    assert_no_overflow(page)
    screenshot(page, f'gallery-{width}')
    page.get_by_role('link', name='My feed', exact=True).click()
    expect(page.get_by_role('heading', name=title, exact=True)).to_be_visible()
    page.locator('#my-profile-link').click()
    expect(page.get_by_role('heading', name=title, exact=True)).to_be_visible()
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('.image-card').filter(has=page.get_by_role('heading', name=title, exact=True)).get_by_role('button',name='Remove',exact=True).click()
    expect(page.get_by_role('heading', name=title, exact=True)).not_to_be_visible()


def test_follow_unfollow_and_personal_feed(page, browser, live_server, picture):
    author = f'artist_{uuid4().hex[:10]}'
    other = browser.new_context()
    try:
        response = other.request.post(live_server+'/api/auth/register', headers={'Origin':live_server}, data={'username':author,'password':'a good test password'})
        assert response.ok
        title = f'Followed art {uuid4().hex[:8]}'
        response = other.request.post(live_server+'/api/gallery',headers={'Origin':live_server},data={'title':title,'image':base64.b64encode(picture).decode(),'public_consent':True})
        assert response.ok
        sign_up(page)
        page.goto(live_server+f'/#profile/{author}')
        page.get_by_role('button',name='Follow',exact=True).click()
        expect(page.get_by_role('button',name='Unfollow',exact=True)).to_be_visible()
        page.get_by_role('link',name='My feed',exact=True).click()
        expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible()
        page.goto(live_server+f'/#profile/{author}')
        page.get_by_role('button',name='Unfollow',exact=True).click()
        page.get_by_role('link',name='My feed',exact=True).click()
        expect(page.get_by_role('heading',name=title,exact=True)).not_to_be_visible()
    finally:
        other.close()


def test_gallery_error_recovery_and_unknown_profile(page):
    page.route('**/api/gallery', lambda route: route.fulfill(status=503,content_type='application/json',body='{"error":"Temporarily unavailable. Please retry."}'))
    page.get_by_role('link',name='Public gallery',exact=True).click()
    expect(page.locator('#community-notice')).to_have_text('Temporarily unavailable. Please retry.')
    page.unroute('**/api/gallery')
    page.get_by_role('link',name='Create',exact=True).click()
    page.get_by_role('link',name='Public gallery',exact=True).click()
    expect(page.locator('#community-notice')).to_be_empty()
    page.evaluate("location.hash='profile/missing_profile'")
    expect(page.locator('#community-notice')).to_have_text('User not found.')


def test_reduced_motion(page):
    page.emulate_media(reduced_motion='reduce')
    assert page.locator('#login-open').evaluate('(el)=>getComputedStyle(el).transitionDuration') == '0s'


def test_modal_keeps_keyboard_focus_inside(page):
    page.locator('#login-open').click()
    for _ in range(12):
        page.keyboard.press('Tab')
        assert page.evaluate('Boolean(document.activeElement.closest("#auth-dialog"))')
    page.keyboard.press('Escape')
    expect(page.locator('#login-open')).to_be_focused()


def test_profile_gallery_pagination(page, picture, live_server):
    username = sign_up(page)
    for index in range(26):
        response = page.request.post(live_server + '/api/gallery', headers={'Origin': live_server}, data={
            'title': f'Pagination study {index}', 'image': base64.b64encode(picture).decode(), 'public_consent': True,
        })
        assert response.ok
    page.locator('#my-profile-link').click()
    expect(page.locator('.image-card')).to_have_count(24)
    page.get_by_role('button', name='Load more', exact=True).click()
    expect(page.locator('.image-card')).to_have_count(26)
    expect(page.get_by_role('button', name='Load more', exact=True)).not_to_be_visible()
    titles = page.locator('.image-card h3').all_text_contents()
    assert len(set(titles)) == 26


def test_browser_only_mode_hides_community_features(page):
    page.route('**/api/config', lambda route: route.fulfill(content_type='application/json', body='{"multiuser":false,"user":null}'))
    page.reload()
    expect(page.locator('#community-nav')).to_be_visible()
    expect(page.locator('.community-links')).not_to_be_visible()
    expect(page.locator('.auth-controls')).not_to_be_visible()
    expect(page.locator('#theme-toggle')).to_be_visible()
    expect(page.locator('#base-library')).not_to_be_visible()
    expect(page.locator('#base-donate')).not_to_be_visible()
    expect(page.locator('#input-screen')).to_be_visible()
    page.locator('#theme-toggle').click()
    expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
    assert_no_overflow(page)


@pytest.mark.skipif(not os.environ.get('UI_NEURAL'), reason='Use --neural to test real model and Pyodide downloads.')
def test_real_neural_result_compare_download_and_share(page, picture):
    sign_up(page)
    page.locator('#examples').click()
    expect(page.locator('#generate')).to_be_enabled(timeout=60000)
    # Browsers can decode a file whose advertised MIME type differs from the
    # format reported by Pillow. The worker receives normalized PNG pixels.
    with Image.open(BytesIO(picture)) as source:
        mismatched = BytesIO()
        source.save(mismatched, 'BMP')
    page.locator('#style-file').set_input_files({'name': 'style.jpg', 'mimeType': 'image/jpeg', 'buffer': mismatched.getvalue()})
    expect(page.locator('#style-name')).to_have_text('style.jpg')
    # ImageBitmap can reject a file after the browser's image preview decoded it.
    page.evaluate("() => { window.createImageBitmap = () => Promise.reject(new DOMException('The source image could not be decoded.', 'InvalidStateError')); }")
    page.locator('#size').select_option('256')
    page.locator('#generate').click()
    page.wait_for_function("document.getElementById('status').classList.contains('error') || !document.getElementById('result-screen').hidden",timeout=180000)
    assert not page.locator('#status').evaluate('(el)=>el.classList.contains("error")'), page.locator('#status').inner_text()
    page.locator('#result').evaluate('(el)=>el.decode()')
    assert page.locator('#result').evaluate('(el)=>Math.max(el.naturalWidth,el.naturalHeight)') == 256
    stylized = page.locator('#result').get_attribute('src')
    page.locator('#compare').check()
    assert page.locator('#result').get_attribute('src') != stylized
    page.locator('#compare').uncheck()
    assert page.locator('#result').get_attribute('src') == stylized
    with page.expect_download() as download:
        page.locator('#download').click()
    assert download.value.suggested_filename.endswith('.png')
    screenshot(page,'neural-result')
    title=f'Neural study {uuid4().hex[:8]}'
    page.locator('#share-title').fill(title)
    page.locator('#share-consent').check()
    page.locator('#share-submit').click()
    page.locator('#share-message a').click()
    expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible()
    screenshot(page,'neural-gallery')
    page.locator('#input-step').click()
    expect(page.locator('#base-preview')).to_be_visible()
    expect(page.locator('#style-preview')).to_be_visible()
    page.locator('#result-step').click()
    expect(page.locator('#result-screen')).to_be_visible()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install-browser',action='store_true',help='Install the matching Chromium build before testing')
    parser.add_argument('--headed',action='store_true',help='Show the test browser')
    parser.add_argument('--neural',action='store_true',help='Also run actual neural generation and Pyodide export')
    parser.add_argument('--artifacts',default=str(ROOT/'test-results'/'ui'),help='Screenshot output directory')
    options,extra=parser.parse_known_args()
    os.environ['UI_ARTIFACTS']=options.artifacts
    if options.headed: os.environ['UI_HEADED']='1'
    if options.neural: os.environ['UI_NEURAL']='1'
    if options.install_browser:
        subprocess.run([sys.executable,'-m','playwright','install','chromium'],check=True)
    raise SystemExit(pytest.main([__file__,'-v','--tb=short',*extra]))
