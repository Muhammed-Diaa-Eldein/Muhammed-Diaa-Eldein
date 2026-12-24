import { $, api } from './common.js';

// only ever go on to a page of this site
function next(role) {
  const wanted = new URLSearchParams(location.search).get('next') || '';
  if (wanted.startsWith('/') && !wanted.startsWith('//') && !wanted.startsWith('/\\')) return wanted;
  return role === 'staff' ? '/staff/' : '/my';
}

const already = await api('/api/me', { stay: true });
if (already.ok) location.replace(next(already.data.role));

$('form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const problem = $('problem');
  const email = $('email').value.trim();
  const password = $('password').value;
  if (!email || !password) {
    problem.textContent = 'Type your email and your password.';
    problem.hidden = false;
    return;
  }
  $('go').disabled = true;
  $('go').textContent = 'Signing in…';
  const { ok, data } = await api('/api/login', { method: 'POST', body: { email, password }, stay: true });
  if (ok) { location.replace(next(data.role)); return; }
  $('go').disabled = false;
  $('go').textContent = 'Sign in';
  problem.textContent = data.detail;
  problem.hidden = false;
  $('password').select();
});
$('email').focus();
