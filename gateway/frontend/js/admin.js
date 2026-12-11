// Màn hình quản trị: tua đồng hồ giả lập, theo dõi đơn và xe, tạo voucher. Tài xế và nổ đơn ở fleet.js.
import { api, el, formatVnd, toast } from './api.js';
import { applyClock, onClock } from './clock.js';
import { setPins, setRoute, showTrip } from './map.js';
import { button, orderCard, poll } from './order-card.js';
import { initFleet } from './fleet.js';

const $ = (id) => document.getElementById(id);

/* ---------------- Đồng hồ ---------------- */

async function changeClock(change) {
  try {
    applyClock(await api('/api/tracking/clock', { body: change }));
  } catch (error) {
    toast(error.message, 'error');
  }
}

document.querySelectorAll('[data-speed]').forEach((b) => {
  b.addEventListener('click', () => changeClock({ speed: Number(b.dataset.speed) }));
});
document.querySelectorAll('[data-skip]').forEach((b) => {
  b.addEventListener('click', () => changeClock({ skip_minutes: Number(b.dataset.skip) }));
});
$('clock-auto').addEventListener('change', (event) => changeClock({ auto: event.target.checked }));
onClock(({ speed, auto }) => {
  document.querySelectorAll('[data-speed]').forEach((b) => b.classList.toggle('on', Number(b.dataset.speed) === speed));
  $('clock-auto').checked = auto;
});

/* ---------------- Xe đang chạy và đơn ---------------- */

let mapTicket = 0;

const fleet = initFleet();

async function show(order) {
  const mine = ++mapTicket;
  try {
    await showTrip(order, () => mine === mapTicket);
  } catch (error) {
    toast(`Không vẽ được đường đi: ${error.message}`, 'error');
  }
}

const stat = (label, value) => el('div', {}, el('small', { textContent: label }), el('strong', { textContent: value }));

const orders = poll(
  () => api('/api/admin/orders'),
  (summary) => {
    const count = (...statuses) => String(statuses.reduce((sum, s) => sum + (summary.by_status[s] || 0), 0));
    $('stats').replaceChildren(
      stat('Chờ tài xế', count('pending')),
      stat('Đang chạy', count('accepted', 'delivering')),
      stat('Hoàn thành', count('completed')),
      stat('Huỷ / hỏng', count('cancelled', 'failed')),
      stat('Doanh thu cước', formatVnd(summary.revenue_vnd)),
      stat('Đã giảm giá', formatVnd(summary.discount_vnd)));
    $('admin-order-list').replaceChildren(...summary.orders.map((order) => orderCard(order, button('Xem tuyến', () => show(order)))));
  },
  (error) => toast(error.message, 'error'),
  2000,
);

/* ---------------- Voucher ---------------- */

const form = $('voucher-form');

function describe(v) {
  return [
    v.kind === 'percent' ? `Giảm ${v.value}%` : `Giảm ${formatVnd(v.value)}`,
    v.kind === 'percent' && v.max_discount_vnd && `tối đa ${formatVnd(v.max_discount_vnd)}`,
    v.min_fee_vnd && `cước từ ${formatVnd(v.min_fee_vnd)}`,
    v.vehicle && { bike: 'chỉ xe máy', car: 'chỉ ô tô', truck: 'chỉ xe tải' }[v.vehicle],
    `mỗi khách ${v.per_user_limit} lượt`,
    v.expires_on && `hạn ${new Date(v.expires_on).toLocaleDateString('vi-VN')}`,
  ].filter(Boolean).join(' · ');
}

const vouchers = poll(
  () => api('/api/admin/vouchers'),
  (list) => $('admin-voucher-list').replaceChildren(...(list.length ? list.map((v) => el('li', { className: 'order' },
    el('div', { className: 'order-head' },
      el('strong', { textContent: v.code }),
      el('span', { className: `status ${v.active ? 'completed' : 'cancelled'}`, textContent: v.active ? 'Đang bật' : 'Đã tắt' })),
    v.description && el('p', { textContent: v.description }),
    el('p', { className: 'muted', textContent: describe(v) }),
    el('p', { textContent: `Đã dùng ${v.used}${v.usage_limit ? `/${v.usage_limit}` : ''} lượt` }),
    button(v.active ? 'Tắt' : 'Bật', async () => {
      try {
        await api(`/api/admin/vouchers/${v.id}`, { method: 'PATCH', body: { active: !v.active } });
      } catch (error) {
        toast(error.message, 'error');
      }
      vouchers.refresh();
    }))) : [el('li', { className: 'muted', textContent: 'Chưa có voucher nào.' })])),
  (error) => toast(error.message, 'error'),
);

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const value = (name) => form.elements[name].value.trim();
  const number = (name) => Number(value(name) || 0);
  try {
    await api('/api/admin/vouchers', {
      body: {
        code: value('code'),
        description: value('description'),
        kind: value('kind'),
        value: number('value'),
        max_discount_vnd: number('max_discount_vnd'),
        min_fee_vnd: number('min_fee_vnd'),
        usage_limit: number('usage_limit'),
        per_user_limit: number('per_user_limit') || 1,
        vehicle: value('vehicle') || null,
        expires_on: value('expires_on') || null,
      },
    });
    toast('Đã tạo voucher', 'ok');
    form.reset();
    vouchers.refresh();
  } catch (error) {
    toast(error.message, 'error');
  }
});

/* ---------------- Tab ---------------- */

document.querySelectorAll('[data-admin-tab]').forEach((tabButton) => {
  tabButton.addEventListener('click', () => {
    const tab = tabButton.dataset.adminTab;
    document.querySelectorAll('[data-admin-tab]').forEach((b) => b.classList.toggle('on', b === tabButton));
    for (const name of ['monitor', 'drivers', 'dispatch', 'voucher']) {
      $(`${name}-panel`).hidden = name !== tab && !(name === 'voucher' && tab === 'vouchers');
    }
    $('clock-panel').hidden = tab !== 'monitor';
    mapTicket++;
    setPins([]);
    setRoute(null);
    fleet.show(tab);
    if (tab === 'vouchers') {
      vouchers.reset();
      vouchers.start();
    } else {
      vouchers.stop();
    }
  });
});

orders.start();
