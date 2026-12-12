import base64
from functools import partial
import hashlib
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from PIL import Image

from multiuser import ROOT, SiteHandler, Storage


class QuietHandler(SiteHandler):
    def log_message(self, *args):
        pass


class Client:
    def __init__(self, server):
        self.host, self.port = server.server_address
        self.origin = f'http://{self.host}:{self.port}'
        self.cookie = ''

    def request(self, method, path, data=None, origin=True, raw=None, headers=None):
        request_headers = {'Cookie': self.cookie}
        if origin:
            request_headers['Origin'] = self.origin
        if data is not None:
            raw = json.dumps(data).encode()
            request_headers['Content-Type'] = 'application/json'
        request_headers.update(headers or {})
        connection = HTTPConnection(self.host, self.port, timeout=10)
        connection.request(method, path, body=raw, headers=request_headers)
        response = connection.getresponse()
        body = response.read()
        response_headers = dict(response.getheaders())
        if response.getheader('Set-Cookie'):
            cookie = SimpleCookie(response.getheader('Set-Cookie'))
            self.cookie = f'style_session={cookie["style_session"].value}'
        status = response.status
        connection.close()
        if response_headers.get('Content-Type', '').startswith('application/json'):
            body = json.loads(body)
        return status, body, response_headers


class MultiuserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=str(ROOT)))
        self.server.store = Storage(self.temp.name)
        self.server.secure_cookies = False
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = Client(self.server)
        stream = BytesIO()
        Image.new('RGB', (40, 24), 'purple').save(stream, 'PNG')
        self.png = stream.getvalue()
        self.image = base64.b64encode(self.png).decode()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def register(self, username='alice', client=None):
        client = client or self.client
        status, body, headers = client.request('POST', '/api/auth/register', {'username': username, 'password': 'correct horse battery', 'display_name': username.title()})
        self.assertEqual(status, 200, body)
        return body['user'], headers

    def post(self, path='/api/gallery', client=None, **extra):
        data = {'title': 'My painting', 'image': self.image, 'public_consent': True, 'role': 'style'}
        data.update(extra)
        return (client or self.client).request('POST', path, data)

    def test_register_login_logout_passwords_and_sessions(self):
        user, headers = self.register()
        self.assertNotIn('password_hash', user)
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Lax', headers['Set-Cookie'])
        token = SimpleCookie(self.client.cookie)['style_session'].value
        with self.server.store.connect() as db:
            stored = db.execute('SELECT password_hash FROM users').fetchone()[0]
            self.assertTrue(stored.startswith('scrypt$'))
            self.assertNotIn('correct horse battery', stored)
            self.assertEqual(db.execute('SELECT token_hash FROM sessions').fetchone()[0], hashlib.sha256(token.encode()).hexdigest())
        self.assertEqual(self.client.request('GET', '/api/config')[1]['user']['username'], 'alice')
        self.assertEqual(self.client.request('POST', '/api/auth/logout', {})[0], 200)
        self.assertIsNone(self.client.request('GET', '/api/config')[1]['user'])
        self.assertEqual(self.client.request('POST', '/api/auth/login', {'username': 'alice', 'password': 'wrong password'})[0], 401)
        self.assertEqual(self.client.request('POST', '/api/auth/login', {'username': 'ALICE', 'password': 'correct horse battery'})[0], 200)
        self.assertEqual(self.client.request('POST', '/api/auth/register', {'username': 'Alice', 'password': 'correct horse battery'})[0], 409)

    def test_app_code_does_not_reuse_stale_http_cache(self):
        status, body, headers = self.client.request('GET', '/image_pipeline.py', headers={
            'If-Modified-Since': 'Sat, 01 Jan 2100 00:00:00 GMT',
        })
        self.assertEqual(status, 200)
        self.assertIn(b'def prepare_image', body)
        self.assertEqual(headers['Cache-Control'], 'no-store')

    def test_opt_in_and_owner_controls_for_gallery(self):
        self.assertEqual(self.post()[0], 401)
        self.register()
        self.assertEqual(self.post(public_consent=False)[0], 400)
        self.assertEqual(self.client.request('GET', '/api/gallery')[1]['items'], [])
        status, body, _ = self.post(caption='A caption')
        self.assertEqual(status, 201, body)
        entry_id = body['id']
        public = Client(self.server)
        item = public.request('GET', '/api/gallery')[1]['items'][0]
        self.assertEqual(item['author']['username'], 'alice')
        self.assertEqual(item['caption'], 'A caption')
        status, image, headers = public.request('GET', item['image_url'])
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'image/png')
        self.assertEqual(Image.open(BytesIO(image)).size, (40, 24))
        bob = Client(self.server)
        self.register('bob', bob)
        self.assertEqual(bob.request('DELETE', f'/api/gallery/{entry_id}')[0], 403)
        self.assertEqual(self.client.request('DELETE', f'/api/gallery/{entry_id}')[0], 200)
        self.assertEqual(public.request('GET', item['image_url'])[0], 404)

    def test_donated_images_stored_in_separate_sqlite_database(self):
        self.register()
        self.assertEqual(self.post('/api/library', public_consent=False)[0], 400)
        for role in ('base', 'style'):
            status, body, _ = self.post('/api/library', role=role)
            self.assertEqual(status, 201, body)
        items = self.client.request('GET', '/api/library?role=style')[1]['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['role'], 'style')
        with self.server.store.connect(self.server.store.library) as db:
            row = db.execute('SELECT typeof(image),length(image) FROM donated_images LIMIT 1').fetchone()
            self.assertEqual(row[0], 'blob')
            self.assertGreater(row[1], 0)
        with self.server.store.connect() as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='donated_images'").fetchone())
        self.assertEqual(self.client.request('GET', items[0]['image_url'])[0], 200)
        other = Client(self.server)
        self.register('other', other)
        self.assertEqual(other.request('DELETE', f'/api/library/{items[0]["id"]}')[0], 403)
        self.assertEqual(self.client.request('DELETE', f'/api/library/{items[0]["id"]}')[0], 200)

    def test_followed_accounts_are_aggregated_into_personal_feed(self):
        alice, _ = self.register()
        self.post(title='Alice post')
        bob = Client(self.server)
        bob_user, _ = self.register('bob', bob)
        self.post(client=bob, title='Bob post')
        charlie = Client(self.server)
        self.register('charlie', charlie)
        self.post(client=charlie, title='Charlie post')
        self.assertEqual(len(self.client.request('GET', '/api/feed')[1]['items']), 1)
        self.assertEqual(self.client.request('POST', '/api/follows', {'username': 'bob'})[0], 200)
        feed = self.client.request('GET', '/api/feed')[1]['items']
        self.assertEqual([item['title'] for item in feed], ['Bob post', 'Alice post'])
        self.assertEqual(self.client.request('GET', '/api/users/bob')[1]['user']['followers'], 1)
        self.assertEqual(self.client.request('DELETE', f'/api/follows/{bob_user["id"]}')[0], 200)
        self.assertEqual(len(self.client.request('GET', '/api/feed')[1]['items']), 1)
        self.assertEqual(Client(self.server).request('GET', '/api/feed')[0], 401)

    def test_profile_editing_avatar_and_public_profile_posts(self):
        self.register()
        status, body, _ = self.client.request('PATCH', '/api/me', {'display_name': 'Alice Artist', 'bio': '<script>literal bio</script>', 'avatar': self.image})
        self.assertEqual(status, 200, body)
        avatar_url = body['user']['avatar_url']
        public = Client(self.server)
        profile = public.request('GET', '/api/users/alice')[1]['user']
        self.assertEqual(profile['display_name'], 'Alice Artist')
        self.assertEqual(profile['bio'], '<script>literal bio</script>')
        image = public.request('GET', avatar_url)[1]
        self.assertEqual(Image.open(BytesIO(image)).size, (256, 256))
        self.post(title='Profile painting')
        self.assertEqual(len(public.request('GET', '/api/gallery?user=alice')[1]['items']), 1)
        self.assertEqual(public.request('PATCH', '/api/me', {'display_name': 'Attack', 'bio': ''})[0], 401)
        self.assertEqual(self.client.request('PATCH', '/api/me', {'display_name': 'Alice', 'bio': '', 'avatar': None})[0], 200)
        self.assertEqual(public.request('GET', avatar_url)[0], 404)

    def test_origin_validation_and_private_files(self):
        payload = {'username': 'alice', 'password': 'correct horse battery'}
        self.assertEqual(self.client.request('POST', '/api/auth/register', payload, origin=False)[0], 403)
        self.assertEqual(self.client.request('POST', '/api/auth/register', payload, headers={'Origin': 'https://evil.invalid'})[0], 403)
        for path in ('/.git/config', '/schema.sql', '/serve.py', '/data/community.sqlite3', '/data/image-library.sqlite3', '/README.md', '/%2e%2e/.ssh/id_ed25519', '/tests/test_multiuser.py'):
            self.assertEqual(self.client.request('GET', path)[0], 404, path)
        for path in ('/', '/app.js', '/community.js', '/image_pipeline.py'):
            self.assertEqual(self.client.request('GET', path)[0], 200, path)

    def test_bad_uploads_invalid_json_and_expired_sessions(self):
        self.register()
        self.assertEqual(self.post(image='not-base64!')[0], 400)
        self.assertEqual(self.post(image=base64.b64encode(b'<svg></svg>').decode())[0], 400)
        self.assertEqual(self.post('/api/library', role='unknown')[0], 400)
        self.assertEqual(self.client.request('POST', '/api/gallery', raw=b'{bad', headers={'Content-Type': 'application/json'})[0], 400)
        with self.server.store.connect() as db:
            db.execute('UPDATE sessions SET expires_at=?', (int(time.time()) - 1,))
        self.assertEqual(self.post()[0], 401)

    def test_pagination_has_no_duplicates_and_persistence(self):
        self.register()
        for index in range(26):
            self.assertEqual(self.post(title=f'Post {index}')[0], 201)
        page = self.client.request('GET', '/api/gallery')[1]
        self.assertEqual(len(page['items']), 24)
        second = self.client.request('GET', f'/api/gallery?before={page["next_before"]}')[1]
        self.assertEqual(len(second['items']), 2)
        self.assertFalse(set(item['id'] for item in page['items']) & set(item['id'] for item in second['items']))
        self.server.store = Storage(self.temp.name)
        self.assertEqual(len(self.client.request('GET', '/api/gallery')[1]['items']), 24)
        self.assertEqual(self.client.request('GET', '/api/config')[1]['user']['username'], 'alice')

    def test_single_user_mode_exposes_no_account_endpoints(self):
        self.server.store = None
        self.assertFalse(self.client.request('GET', '/api/config')[1]['multiuser'])
        self.assertEqual(self.client.request('POST', '/api/auth/register', {'username': 'alice', 'password': 'correct horse battery'})[0], 404)

    def test_model_shards_without_extensions_remain_public(self):
        public = Path(self.temp.name) / 'public'
        model = public / 'models' / 'saved_model_style_js'
        model.mkdir(parents=True)
        (model / 'group1-shard1of3').write_bytes(b'neural model weights')
        (model / 'private.sqlite3').write_bytes(b'private')
        self.server.RequestHandlerClass = partial(QuietHandler, directory=str(public))
        self.assertEqual(self.client.request('GET', '/models/saved_model_style_js/group1-shard1of3')[1], b'neural model weights')
        self.assertEqual(self.client.request('GET', '/models/saved_model_style_js/private.sqlite3')[0], 404)

    def test_secure_session_cookie_option(self):
        self.server.secure_cookies = True
        _, headers = self.register()
        self.assertIn('; Secure', headers['Set-Cookie'])


if __name__ == '__main__':
    unittest.main()
