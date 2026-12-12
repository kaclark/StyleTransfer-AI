"""Optional SQLite community API. Neural inference stays in each visitor's browser."""
import base64
from collections import defaultdict, deque
from contextlib import contextmanager
import hashlib
import hmac
from http.cookies import SimpleCookie, CookieError
from http.server import SimpleHTTPRequestHandler
from io import BytesIO
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parent
SESSION_SECONDS = 7 * 24 * 3600
MAX_BODY = 29 * 1024 * 1024
PUBLIC_FILES = {
    'index.html', 'styles.css', 'app.js', 'theme.js', 'community.js',
    'model-loader.js', 'tiled-render.js', 'python-worker.js', 'image_pipeline.py',
    'pwa.js', 'service-worker.js', 'manifest.webmanifest',
    'icons/icon.svg', 'icons/icon-192.png', 'icons/icon-512.png',
}
HASH_SLOTS = threading.BoundedSemaphore(2)


class APIError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def text(data, key, maximum, minimum=0, default=''):
    value = data.get(key, default)
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise APIError(400, f'{key.replace("_", " ").capitalize()} must be {minimum}–{maximum} characters.')
    return value.strip()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    with HASH_SLOTS:
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=3, dklen=32, maxmem=64 * 1024 * 1024)
    return f'scrypt$32768$8$3${salt}${digest.hex()}'


def password_matches(password, encoded):
    parts = encoded.split('$')
    if len(parts) == 3:
        with HASH_SLOTS:
            digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(parts[1]), n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(digest.hex(), parts[2])
    return hmac.compare_digest(password_hash(password, parts[4]), encoded)


def image_data(encoded, avatar=False):
    # Pillow is loaded only in multiuser mode, where uploads need server validation.
    from PIL import Image, ImageOps, UnidentifiedImageError
    if not isinstance(encoded, str) or len(encoded) > 28 * 1024 * 1024:
        raise APIError(413, 'Choose an image smaller than 20 MB.')
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > 20 * 1024 * 1024:
            raise APIError(413, 'Choose a nonempty image smaller than 20 MB.')
        with Image.open(BytesIO(raw)) as source:
            if source.format not in ('PNG', 'JPEG', 'WEBP') or source.width * source.height > 25_000_000:
                raise APIError(400, 'Use a JPG, PNG, or WebP image under 25 megapixels.')
            oriented = ImageOps.exif_transpose(source)
            image = oriented.convert('RGBA')
            if avatar:
                image = ImageOps.fit(image, (256, 256), method=Image.Resampling.LANCZOS)
            output = BytesIO()
            # Re-encoding removes metadata and excludes active content/polyglot uploads.
            image.save(output, 'PNG')
            return output.getvalue(), image.width, image.height
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise APIError(400, 'This image could not be decoded. Choose a JPG, PNG, or WebP.') from error


class Storage:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.database = self.directory / 'community.sqlite3'
        self.library = self.directory / 'image-library.sqlite3'
        for path, schema in ((self.database, 'schema.sql'), (self.library, 'library-schema.sql')):
            with self.connect(path) as db:
                db.execute('PRAGMA journal_mode = WAL')
                db.executescript((ROOT / schema).read_text())
            path.chmod(0o600)
        self.attempts = defaultdict(deque)
        self.lock = threading.Lock()
        self.dummy_hash = password_hash(secrets.token_urlsafe(24))

    @contextmanager
    def connect(self, path=None):
        db = sqlite3.connect(path or self.database, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def rate_limit(self, address, username):
        now = time.monotonic()
        with self.lock:
            for key in list(self.attempts):
                queue = self.attempts[key]
                while queue and queue[0] < now - 600:
                    queue.popleft()
                if not queue:
                    del self.attempts[key]
            keys = [('ip', address), ('user', username)]
            if any(len(self.attempts[key]) >= 30 for key in keys):
                raise APIError(429, 'Too many account attempts. Please try again in ten minutes.')
            for key in keys:
                self.attempts[key].append(now)


def public_user(row):
    return {
        'id': row['id'], 'username': row['username'], 'display_name': row['display_name'],
        'bio': row['bio'], 'created_at': row['created_at'],
        'avatar_url': f'/api/users/{row["username"]}/avatar?v={row["avatar_version"]}' if row['avatar_version'] else None,
    }


class SiteHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        route = unquote(urlsplit(self.path).path).lstrip('/') or 'index.html'
        if route in PUBLIC_FILES:
            self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'DENY')
        super().end_headers()

    def send_head(self):
        route = unquote(urlsplit(self.path).path)
        relative = route.lstrip('/') or 'index.html'
        path = (Path(self.directory) / relative).resolve()
        root = Path(self.directory).resolve()
        model = path.is_relative_to(root / 'models') and (path.suffix in ('.json', '.bin') or re.fullmatch(r'group\d+-shard\d+of\d+', path.name))
        if (relative not in PUBLIC_FILES and not model) or not path.is_relative_to(root) or not path.is_file():
            self.send_error(404, 'Not found')
            return None
        if relative in PUBLIC_FILES and 'If-Modified-Since' in self.headers:
            del self.headers['If-Modified-Since']
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404, 'Not found')
        return None

    def do_GET(self):
        if urlsplit(self.path).path.startswith('/api/'):
            self.dispatch_api()
        else:
            super().do_GET()

    def do_POST(self):
        self.dispatch_api()

    def do_PATCH(self):
        self.dispatch_api()

    def do_DELETE(self):
        self.dispatch_api()

    def read_json(self):
        if self.headers.get_content_type() != 'application/json':
            raise APIError(415, 'Send JSON with Content-Type: application/json.')
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise APIError(400, 'Invalid request length.')
        if not 0 < size <= MAX_BODY:
            raise APIError(413, 'The request is too large or empty.')
        try:
            result = json.loads(self.rfile.read(size))
        except (ValueError, UnicodeDecodeError):
            raise APIError(400, 'Invalid JSON.')
        if not isinstance(result, dict):
            raise APIError(400, 'Expected a JSON object.')
        return result

    def session(self, db):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
        except CookieError:
            return None, None
        token = cookie.get('style_session')
        if not token:
            return None, None
        digest = hashlib.sha256(token.value.encode()).hexdigest()
        user = db.execute('SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>?', (digest, int(time.time()))).fetchone()
        return user, digest

    def session_cookie(self, token, clear=False):
        secure = '; Secure' if self.server.secure_cookies else ''
        return f'style_session={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={0 if clear else SESSION_SECONDS}{secure}'

    def dispatch_api(self):
        headers = {}
        try:
            route = urlsplit(self.path).path
            store = self.server.store
            if route == '/api/config' and self.command == 'GET':
                if store:
                    with store.connect() as db:
                        user, _ = self.session(db)
                        body = {'multiuser': True, 'user': public_user(user) if user else None}
                else:
                    body = {'multiuser': False, 'user': None}
                status = 200
            else:
                if not store:
                    raise APIError(404, 'Multiuser mode is disabled.')
                if self.command != 'GET':
                    origin = urlsplit(self.headers.get('Origin', ''))
                    if origin.scheme not in ('http', 'https') or origin.netloc != self.headers.get('Host'):
                        raise APIError(403, 'This action must come from this site.')
                data = self.read_json() if self.command in ('POST', 'PATCH') else {}
                with store.connect() as db:
                    status, body, headers = self.route_api(db, route, data)
            if isinstance(body, bytes):
                encoded = body
                content_type = 'image/png'
            else:
                encoded = json.dumps(body).encode()
                content_type = 'application/json; charset=utf-8'
        except APIError as error:
            status, encoded, content_type = error.status, json.dumps({'error': str(error)}).encode(), 'application/json; charset=utf-8'
        except sqlite3.Error:
            self.log_error('Database operation failed')
            status, encoded, content_type = 503, b'{"error":"Database unavailable. Please retry."}', 'application/json'
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(encoded)))
        self.send_header('Cache-Control', 'no-store')
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(encoded)

    def route_api(self, db, route, data):
        method = self.command
        user, session_hash = self.session(db)
        store = self.server.store
        if route in ('/api/auth/register', '/api/auth/login') and method == 'POST':
            username = text(data, 'username', 24, 3).lower()
            password = data.get('password')
            if not re.fullmatch(r'[a-z0-9_]{3,24}', username):
                raise APIError(400, 'Usernames use 3–24 letters, numbers, or underscores.')
            if not isinstance(password, str) or not 10 <= len(password) <= 128:
                raise APIError(400, 'Passwords must contain 10–128 characters.')
            store.rate_limit(self.client_address[0], username)
            if route.endswith('/register'):
                display = text(data, 'display_name', 80, default=username) or username
                try:
                    user_id = db.execute('INSERT INTO users(username,password_hash,display_name) VALUES(?,?,?)', (username, password_hash(password), display)).lastrowid
                except sqlite3.IntegrityError:
                    raise APIError(409, 'This username is already taken.')
                user = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
            else:
                user = db.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
                valid = password_matches(password, user['password_hash'] if user else store.dummy_hash)
                if not user or not valid:
                    raise APIError(401, 'Incorrect username or password.')
            if session_hash:
                db.execute('DELETE FROM sessions WHERE token_hash=?', (session_hash,))
            token = secrets.token_urlsafe(32)
            db.execute('DELETE FROM sessions WHERE expires_at<=?', (int(time.time()),))
            db.execute('INSERT INTO sessions VALUES(?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), user['id'], int(time.time()) + SESSION_SECONDS))
            return 200, {'user': public_user(user)}, {'Set-Cookie': self.session_cookie(token)}
        if route == '/api/auth/logout' and method == 'POST':
            db.execute('DELETE FROM sessions WHERE token_hash=?', (session_hash,))
            return 200, {'ok': True}, {'Set-Cookie': self.session_cookie('', clear=True)}
        if route == '/api/me' and method == 'PATCH':
            self.require_user(user)
            display = text(data, 'display_name', 80, 1)
            bio = text(data, 'bio', 2000)
            db.execute('UPDATE users SET display_name=?,bio=? WHERE id=?', (display, bio, user['id']))
            if 'avatar' in data:
                if data['avatar'] is None:
                    avatar, version = None, ''
                else:
                    avatar, _, _ = image_data(data['avatar'], avatar=True)
                    version = secrets.token_hex(8)
                db.execute('UPDATE users SET avatar=?,avatar_version=? WHERE id=?', (avatar, version, user['id']))
            row = db.execute('SELECT * FROM users WHERE id=?', (user['id'],)).fetchone()
            return 200, {'user': public_user(row)}, {}
        match = re.fullmatch(r'/api/users/([a-z0-9_]{3,24})(/avatar)?', route)
        if match and method == 'GET':
            profile = db.execute('SELECT * FROM users WHERE username=?', (match[1],)).fetchone()
            if not profile:
                raise APIError(404, 'User not found.')
            if match[2]:
                if not profile['avatar']:
                    raise APIError(404, 'Profile picture not set.')
                return 200, profile['avatar'], {}
            body = public_user(profile)
            body['followers'] = db.execute('SELECT count(*) FROM follows WHERE followed_id=?', (profile['id'],)).fetchone()[0]
            body['following'] = db.execute('SELECT count(*) FROM follows WHERE follower_id=?', (profile['id'],)).fetchone()[0]
            body['is_following'] = bool(user and db.execute('SELECT 1 FROM follows WHERE follower_id=? AND followed_id=?', (user['id'], profile['id'])).fetchone())
            return 200, {'user': body}, {}
        if route == '/api/follows' and method == 'POST':
            self.require_user(user)
            target = db.execute('SELECT id FROM users WHERE username=?', (text(data, 'username', 24, 3).lower(),)).fetchone()
            if not target:
                raise APIError(404, 'User not found.')
            if target['id'] == user['id']:
                raise APIError(400, 'You cannot follow yourself.')
            db.execute('INSERT OR IGNORE INTO follows VALUES(?,?)', (user['id'], target['id']))
            return 200, {'ok': True}, {}
        match = re.fullmatch(r'/api/follows/(\d+)', route)
        if match and method == 'DELETE':
            self.require_user(user)
            db.execute('DELETE FROM follows WHERE follower_id=? AND followed_id=?', (user['id'], int(match[1])))
            return 200, {'ok': True}, {}
        if route in ('/api/gallery', '/api/library') and method == 'POST':
            self.require_user(user)
            if data.get('public_consent') is not True:
                raise APIError(400, 'Confirm that you want to make this image public.')
            title = text(data, 'title', 100, 1)
            image, width, height = image_data(data.get('image'))
            if route == '/api/gallery':
                caption = text(data, 'caption', 1000)
                entry_id = db.execute('INSERT INTO gallery_entries(user_id,title,caption,image,width,height) VALUES(?,?,?,?,?,?)', (user['id'], title, caption, image, width, height)).lastrowid
            else:
                role = data.get('role')
                if role not in ('base', 'style'):
                    raise APIError(400, 'Choose base or style for the image library.')
                with store.connect(store.library) as library:
                    entry_id = library.execute('INSERT INTO donated_images(owner_id,role,title,image,width,height) VALUES(?,?,?,?,?,?)', (user['id'], role, title, image, width, height)).lastrowid
            return 201, {'id': entry_id}, {}
        match = re.fullmatch(r'/api/(gallery|library)/(\d+)(/image)?', route)
        if match and method in ('GET', 'DELETE'):
            library = match[1] == 'library'
            table = 'donated_images' if library else 'gallery_entries'
            owner = 'owner_id' if library else 'user_id'
            with store.connect(store.library if library else store.database) as images:
                row = images.execute(f'SELECT {owner},image FROM {table} WHERE id=?', (int(match[2]),)).fetchone()
                if not row:
                    raise APIError(404, 'Image not found.')
                if method == 'GET' and match[3]:
                    return 200, row['image'], {}
                if method == 'DELETE' and not match[3]:
                    self.require_user(user)
                    if row[owner] != user['id']:
                        raise APIError(403, 'Only the owner can remove this image.')
                    images.execute(f'DELETE FROM {table} WHERE id=?', (int(match[2]),))
                    return 200, {'ok': True}, {}
                raise APIError(404, 'API route not found.')
        if route in ('/api/gallery', '/api/feed', '/api/library') and method == 'GET':
            query = parse_qs(urlsplit(self.path).query)
            try:
                before = int(query.get('before', [str(2**63 - 1)])[0])
                if not 0 < before <= 2**63 - 1:
                    raise ValueError()
            except ValueError:
                raise APIError(400, 'Invalid page cursor.')
            if route == '/api/library':
                role = query.get('role', ['all'])[0]
                if role not in ('all', 'base', 'style'):
                    raise APIError(400, 'Unknown image library category.')
                with store.connect(store.library) as library:
                    rows = library.execute('SELECT id,owner_id,role,title,width,height,created_at FROM donated_images WHERE id<? AND (?="all" OR role=?) ORDER BY id DESC LIMIT 25', (before, role, role)).fetchall()
                items = []
                for row in rows:
                    item = dict(row)
                    author = db.execute('SELECT * FROM users WHERE id=?', (row['owner_id'],)).fetchone()
                    item['author'] = public_user(author) if author else None
                    item['image_url'] = f'/api/library/{row["id"]}/image'
                    items.append(item)
            else:
                condition, params = 'g.id<?', [before]
                if route == '/api/feed':
                    self.require_user(user)
                    condition += ' AND (g.user_id=? OR g.user_id IN (SELECT followed_id FROM follows WHERE follower_id=?))'
                    params += [user['id'], user['id']]
                if 'user' in query:
                    condition += ' AND u.username=?'
                    params.append(query['user'][0].lower())
                rows = db.execute(f'SELECT g.id,g.title,g.caption,g.width,g.height,g.created_at,u.id AS author_id FROM gallery_entries g JOIN users u ON u.id=g.user_id WHERE {condition} ORDER BY g.id DESC LIMIT 25', params).fetchall()
                items = []
                for row in rows:
                    item = dict(row)
                    item['author'] = public_user(db.execute('SELECT * FROM users WHERE id=?', (row['author_id'],)).fetchone())
                    item['image_url'] = f'/api/gallery/{row["id"]}/image'
                    items.append(item)
            return 200, {'items': items[:24], 'next_before': items[23]['id'] if len(items) > 24 else None}, {}
        raise APIError(404, 'API route not found.')

    @staticmethod
    def require_user(user):
        if not user:
            raise APIError(401, 'Log in to continue.')
