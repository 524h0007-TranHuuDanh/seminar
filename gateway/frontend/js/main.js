import { api, el } from './api.js';
import { icon } from './icons.js';

document.querySelectorAll('[data-icon]').forEach((slot) => slot.append(icon(slot.dataset.icon)));

const authView = document.getElementById('auth-view');
const appView = document.getElementById('app-view');
const form = document.getElementById('auth-form');
const errorBox = document.getElementById('auth-error');
let mode = 'login';

function setMode(next) {
  mode = next;
  const registering = mode === 'register';
  document.getElementById('full-name-row').hidden = !registering;
  form.full_name.required = registering;
  document.getElementById('role-row').hidden = !registering;
  updateDriverRows();
  form.password.autocomplete = registering ? 'new-password' : 'current-password';
  form.password.minLength = registering ? 6 : 1;
  form.querySelector('button[type="submit"]').textContent = registering ? 'Tạo tài khoản' : 'Đăng nhập';
  document.getElementById('auth-switch').replaceChildren(
    registering ? 'Đã có tài khoản? ' : 'Chưa có tài khoản? ',
    el('button', {
      type: 'button',
      className: 'link',
      textContent: registering ? 'Đăng nhập' : 'Đăng ký',
      onclick: () => setMode(registering ? 'login' : 'register'),
    }),
  );
  errorBox.hidden = true;
}

function updateDriverRows() {
  const driver = mode === 'register' && form.role.value === 'driver';
  document.getElementById('driver-rows').hidden = !driver;
  form.phone.required = driver;
}
form.role.addEventListener('change', updateDriverRows);

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  errorBox.hidden = true;
  const body = { username: form.username.value, password: form.password.value };
  if (mode === 'register') {
    Object.assign(body, { full_name: form.full_name.value, role: form.role.value });
    if (body.role === 'driver') Object.assign(body, { vehicle: form.vehicle.value, phone: form.phone.value });
  }
  try {
    const user = await api(`/api/auth/${mode}`, { body });
    form.reset();
    await openApp(user);
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  } finally {
    button.disabled = false;
  }
});

async function openApp(user) {
  authView.hidden = true;
  appView.hidden = false;
  document.getElementById('user-name').textContent = user.full_name;
  const [nav, panel, script] = {
    customer: ['customer-nav', 'book-panel', './booking.js'],
    driver: ['driver-nav', 'work-panel', './driver.js'],
    admin: ['admin-nav', 'monitor-panel', './admin.js'],
  }[user.role];
  document.getElementById(nav).hidden = false;
  document.getElementById(panel).hidden = false;
  document.getElementById('clock-panel').hidden = user.role !== 'admin';
  // Import sau khi đăng nhập: bản đồ cần khung đã hiện, và API bản đồ cần phiên
  await import('./clock.js');
  await import(script);
}

document.getElementById('logout').addEventListener('click', async () => {
  await api('/api/auth/logout', { method: 'POST' }).catch(() => {});
  location.reload();
});

setMode('login');
api('/api/auth/me')
  .then(openApp)
  .catch(() => { authView.hidden = false; });
