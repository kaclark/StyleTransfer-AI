import { setSource } from './app.js';

const $ = id => document.getElementById(id);
let enabled = false;
let user = null;
let result = null;
let busy = false;
let routeVersion = 0;
let registering = false;
let donation = null;
const sources = {};

function element(tag, props = {}, ...children) {
  const item = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith('on')) item.addEventListener(key.slice(2), value);
    else if (key === 'className') item.className = value;
    else if (key in item) item[key] = value;
    else item.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child != null) item.append(child);
  return item;
}

function notice(message, error = false) {
  $('community-notice').textContent = message;
  $('community-notice').classList.toggle('error', error);
}

async function api(path, method = 'GET', data) {
  const options = { method, credentials: 'same-origin', cache: 'no-store' };
  if (data !== undefined) {
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) {
    if (response.status === 401 && user) { user = null; syncAccount(); }
    throw new Error(body.error || `Request failed (${response.status}).`);
  }
  return body;
}

function encodeBlob(blob) {
  if (blob.size > 20 * 1024 * 1024) throw new Error('Choose an image smaller than 20 MB.');
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error('Could not read this image.'));
    reader.readAsDataURL(blob);
  });
}

function syncAccount() {
  $('account-label').textContent = user ? `@${user.username}` : '';
  $('login-open').hidden = Boolean(user);
  $('logout').hidden = !user;
  $('my-profile-link').hidden = !user;
  if (user) $('my-profile-link').href = `#profile/${user.username}`;
  $('share-login').hidden = Boolean(user);
  $('share-fields').disabled = !user || !result;
}

function openAuth() {
  $('auth-error').textContent = '';
  if (!$('auth-dialog').open) {
    $('auth-dialog').showModal();
    $('auth-username').focus();
  }
}

function signInPrompt() {
  return element('div', { className: 'empty-community' }, element('p', {}, 'Log in or create an account to continue.'), element('button', { className: 'text-button', type: 'button', onclick: openAuth }, 'Log in / Sign up'));
}

function activateStudio() {
  if (!enabled) return;
  routeVersion++;
  $('community-screen').hidden = true;
  document.querySelector('.workspace').hidden = false;
  $('status-wrap').hidden = !$('status').textContent;
  if (location.hash && location.hash !== '#studio') history.replaceState(null, '', '#studio');
  markNavigation();
}

function markNavigation() {
  for (const link of $('community-nav').querySelectorAll('a')) {
    if (link.hash === location.hash || (link.hash === '#studio' && !location.hash)) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
}

function userLink(author) {
  return author ? element('a', { href: `#profile/${author.username}`, className: 'author-link' }, `@${author.username}`) : element('span', {}, 'Unknown author');
}

function imageCard(entry, library) {
  const image = element('img', { src: entry.image_url, alt: entry.title, loading: 'lazy', width: entry.width, height: entry.height });
  const info = element('div', { className: 'card-info' }, element('h3', {}, entry.title), userLink(entry.author));
  if (entry.caption) info.append(element('p', { className: 'post-caption' }, entry.caption));
  info.append(element('p', { className: 'image-meta' }, `${entry.width} × ${entry.height} · ${new Date(entry.created_at).toLocaleDateString()}`));
  const actions = element('div', { className: 'card-actions' });
  if (library) {
    for (const [role, label] of [['base', 'Use as base'], ['style', 'Use as style']]) {
      actions.append(element('button', { className: 'text-button', type: 'button', onclick: async event => {
        if (busy) return;
        event.currentTarget.disabled = true;
        try {
          const response = await fetch(entry.image_url);
          if (!response.ok) throw new Error('This image is no longer available.');
          const file = new File([await response.blob()], `${entry.title}.png`, { type: 'image/png' });
          await setSource(role, file);
          $('input-step').click();
        } catch (error) { notice(error.message, true); }
        finally { event.target.disabled = false; }
      } }, label));
    }
  } else {
    actions.append(element('a', { className: 'text-button', href: entry.image_url, download: `${entry.title}.png` }, 'Download'));
  }
  if (user && entry.author?.id === user.id) {
    actions.append(element('button', { className: 'text-button danger', type: 'button', onclick: async event => {
      if (!confirm(library ? 'Remove this donated image from the public library?' : 'Remove this post from the public gallery and your profile?')) return;
      event.currentTarget.disabled = true;
      try { await api(`/api/${library ? 'library' : 'gallery'}/${entry.id}`, 'DELETE'); await renderRoute(); }
      catch (error) { notice(error.message, true); event.target.disabled = false; }
    } }, 'Remove'));
  }
  info.append(actions);
  return element('article', { className: 'image-card' }, image, info);
}

async function appendGallery(container, path, version, library = false) {
  const grid = element('div', { className: 'community-grid' });
  const more = element('button', { type: 'button', className: 'load-more', hidden: true }, 'Load more');
  container.append(grid, more);
  async function load(before = null) {
    more.disabled = true;
    try {
      const page = await api(path + (before ? `${path.includes('?') ? '&' : '?'}before=${before}` : ''));
      if (version !== routeVersion) return;
      if (!before && !page.items.length) grid.append(element('p', { className: 'empty-community' }, library ? 'No donated images yet. Add an image in the studio and choose Donate image.' : 'No public posts yet. Share a result or follow artists from the public gallery.'));
      for (const entry of page.items) grid.append(imageCard(entry, library));
      more.hidden = !page.next_before;
      more.onclick = () => load(page.next_before);
    } catch (error) { if (version === routeVersion) notice(error.message, true); }
    finally { more.disabled = false; }
  }
  await load();
}

function profileEditor(profile) {
  const display = element('input', { value: profile.display_name, required: true, maxLength: 80, autocomplete: 'nickname' });
  const bio = element('textarea', { value: profile.bio, maxLength: 2000, rows: 4 });
  const avatar = element('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
  const removeAvatar = element('input', { type: 'checkbox' });
  const save = element('button', { className: 'primary', type: 'submit' }, 'Save profile');
  const message = element('p', { role: 'status' });
  const form = element('form', { className: 'account-form profile-editor' },
    element('h3', {}, 'Edit profile'), element('label', {}, 'Display name', display),
    element('label', {}, 'Bio', bio), element('label', {}, 'Profile picture', avatar),
    element('label', { className: 'consent' }, removeAvatar, 'Remove current profile picture'), save, message);
  form.addEventListener('submit', async event => {
    event.preventDefault(); save.disabled = true;
    try {
      const data = { display_name: display.value, bio: bio.value };
      if (removeAvatar.checked) data.avatar = null;
      else if (avatar.files[0]) data.avatar = await encodeBlob(avatar.files[0]);
      const response = await api('/api/me', 'PATCH', data);
      user = response.user;
      syncAccount();
      await renderRoute();
      notice('Profile saved.');
    } catch (error) { message.textContent = error.message; message.className = 'error'; }
    finally { save.disabled = false; }
  });
  return form;
}

async function renderProfile(username, container, version) {
  if (!username) {
    if (!user) { container.append(signInPrompt()); return; }
    username = user.username;
  }
  const { user: profile } = await api(`/api/users/${encodeURIComponent(username)}`);
  if (version !== routeVersion) return;
  const avatar = profile.avatar_url ? element('img', { className: 'profile-avatar', src: profile.avatar_url, alt: `${profile.display_name}'s profile picture` }) : element('div', { className: 'profile-avatar avatar-placeholder', 'aria-hidden': 'true' }, profile.display_name[0].toUpperCase());
  const header = element('div', { className: 'profile-header' }, avatar, element('div', {}, element('h3', {}, profile.display_name), element('p', {}, `@${profile.username}`), element('p', { className: 'profile-bio' }, profile.bio), element('p', { className: 'image-meta' }, `${profile.followers} followers · ${profile.following} following`)));
  if (user?.id !== profile.id) header.append(element('button', { className: 'follow-button', type: 'button', onclick: async event => {
    if (!user) { openAuth(); return; }
    event.currentTarget.disabled = true;
    try {
      if (profile.is_following) await api(`/api/follows/${profile.id}`, 'DELETE');
      else await api('/api/follows', 'POST', { username: profile.username });
      await renderRoute();
    } catch (error) { notice(error.message, true); event.target.disabled = false; }
  } }, profile.is_following ? 'Unfollow' : 'Follow'));
  container.append(header);
  if (user?.id === profile.id) container.append(profileEditor(profile));
  container.append(element('h3', {}, 'Public gallery posts'));
  await appendGallery(container, `/api/gallery?user=${encodeURIComponent(profile.username)}`, version);
}

async function renderRoute() {
  if (!enabled || busy) return;
  const [route, argument] = location.hash.slice(1).split('/');
  if (!['gallery', 'library', 'feed', 'profile'].includes(route)) {
    $('input-step').click();
    return;
  }
  const version = ++routeVersion;
  $('community-screen').hidden = false;
  document.querySelector('.workspace').hidden = true;
  $('status-wrap').hidden = true;
  $('input-step').removeAttribute('aria-current');
  $('result-step').removeAttribute('aria-current');
  markNavigation();
  notice('');
  $('community-heading').textContent = { gallery: 'Public gallery', library: 'Image library', feed: 'My feed', profile: 'Profile' }[route];
  $('community-heading').focus({ preventScroll: true });
  const container = $('community-content');
  container.replaceChildren();
  try {
    if (route === 'profile') await renderProfile(argument, container, version);
    else if (route === 'feed' && !user) container.append(signInPrompt());
    else {
      if (route === 'library') {
        const role = argument === 'base' ? 'base' : 'style';
        container.append(element('div', { className: 'library-tabs' }, element('a', { href: '#library/base', 'aria-current': role === 'base' ? 'page' : 'false' }, 'Base images'), element('a', { href: '#library/style', 'aria-current': role === 'style' ? 'page' : 'false' }, 'Style references')));
        await appendGallery(container, `/api/library?role=${role}`, version, true);
      } else await appendGallery(container, `/api/${route}`, version);
    }
  } catch (error) { if (version === routeVersion) notice(error.message, true); }
}

$('login-open').addEventListener('click', openAuth);
$('share-login').addEventListener('click', openAuth);
$('password-toggle').addEventListener('click', () => {
  const showing = $('auth-password').type === 'password';
  $('auth-password').type = showing ? 'text' : 'password';
  $('password-toggle').textContent = showing ? 'Hide' : 'Show';
  $('password-toggle').setAttribute('aria-pressed', String(showing));
  $('password-toggle').setAttribute('aria-label', showing ? 'Hide password' : 'Show password');
});
$('auth-dialog').addEventListener('close', () => {
  $('auth-password').value = '';
  $('auth-password').type = 'password';
  $('password-toggle').textContent = 'Show';
  $('password-toggle').setAttribute('aria-pressed', 'false');
  $('password-toggle').setAttribute('aria-label', 'Show password');
});
document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => $(button.dataset.close).close()));
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    const controls = [...dialog.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href]')]
      .filter(control => control.getClientRects().length > 0);
    const first = controls[0];
    const last = controls.at(-1);
    if (!first) return;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault(); last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault(); first.focus();
    }
  });
}
$('auth-switch').addEventListener('click', () => {
  registering = !registering;
  $('auth-heading').textContent = registering ? 'Create an account' : 'Log in';
  $('auth-submit').textContent = registering ? 'Sign up' : 'Log in';
  $('auth-switch').textContent = registering ? 'Already have an account? Log in' : 'Create an account';
  $('auth-display-label').hidden = !registering;
  $('auth-display').disabled = !registering;
  $('auth-password').autocomplete = registering ? 'new-password' : 'current-password';
  $('auth-error').textContent = '';
});
$('auth-form').addEventListener('submit', async event => {
  event.preventDefault(); $('auth-submit').disabled = true;
  $('auth-switch').disabled = true;
  $('auth-form').setAttribute('aria-busy', 'true');
  $('auth-submit').textContent = registering ? 'Creating account…' : 'Signing in…';
  try {
    const response = await api(`/api/auth/${registering ? 'register' : 'login'}`, 'POST', { username: $('auth-username').value, password: $('auth-password').value, display_name: $('auth-display').value });
    user = response.user;
    $('auth-password').value = '';
    $('auth-dialog').close(); syncAccount();
    if (!$('community-screen').hidden) await renderRoute();
  } catch (error) { $('auth-error').textContent = error.message; }
  finally {
    $('auth-submit').disabled = false;
    $('auth-switch').disabled = false;
    $('auth-form').setAttribute('aria-busy', 'false');
    $('auth-submit').textContent = registering ? 'Sign up' : 'Log in';
  }
});
$('logout').addEventListener('click', async () => {
  try {
    await api('/api/auth/logout', 'POST', {}); user = null; syncAccount();
    if (!$('community-screen').hidden) await renderRoute();
  } catch (error) { notice(error.message, true); }
});
$('share-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!result || !user) { openAuth(); return; }
  $('share-submit').disabled = true;
  try {
    await api('/api/gallery', 'POST', { title: $('share-title').value, caption: $('share-caption').value, public_consent: $('share-consent').checked, image: await encodeBlob(result.blob) });
    $('share-message').replaceChildren('Published. ', element('a', { href: '#gallery' }, 'View public gallery'));
  } catch (error) { $('share-message').textContent = error.message; $('share-submit').disabled = false; }
});

for (const role of ['base', 'style']) {
  $(`${role}-library`).addEventListener('click', () => { location.hash = `library/${role}`; });
  $(`${role}-donate`).addEventListener('click', () => {
    if (!user) { openAuth(); return; }
    donation = sources[role];
    if (!donation) return;
    $('donate-form').reset();
    $('donate-preview').src = donation.url;
    $('donate-title').value = donation.file.name.replace(/\.[^.]+$/, '').slice(0, 100);
    $('donate-role').value = role;
    $('donate-error').textContent = '';
    $('donate-dialog').showModal();
  });
}
$('donate-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!donation) return;
  $('donate-submit').disabled = true;
  try {
    const role = $('donate-role').value;
    await api('/api/library', 'POST', { title: $('donate-title').value, role, public_consent: $('donate-consent').checked, image: await encodeBlob(donation.file) });
    $('donate-dialog').close(); location.hash = `library/${role}`;
  } catch (error) { $('donate-error').textContent = error.message; }
  finally { $('donate-submit').disabled = false; }
});

document.addEventListener('studio:show', activateStudio);
document.addEventListener('studio:busy', event => {
  busy = event.detail;
  $('community-nav').inert = busy;
  for (const role of ['base', 'style']) {
    $(`${role}-library`).disabled = busy;
    $(`${role}-donate`).disabled = busy || !sources[role];
  }
});
document.addEventListener('studio:source', event => {
  sources[event.detail.kind] = event.detail;
  $(`${event.detail.kind}-donate`).disabled = false;
});
document.addEventListener('studio:clear', () => {
  result = null; $('share-form').reset(); $('share-message').textContent = ''; $('share-submit').disabled = false; syncAccount();
});
document.addEventListener('studio:result', event => {
  result = event.detail;
  $('share-title').value = 'Untitled style transfer';
  syncAccount();
});
window.addEventListener('hashchange', renderRoute);

async function initialize() {
  try {
    const config = await api('/api/config');
    if (!config.multiuser) return;
    enabled = true; user = config.user;
    document.querySelectorAll('[data-multiuser]').forEach(item => { item.hidden = false; });
    syncAccount();
    await renderRoute();
  } catch (error) { console.error('Community mode could not initialize:', error); }
}
initialize();
