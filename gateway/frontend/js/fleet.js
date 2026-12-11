// Quản trị đội tài xế và việc nổ đơn: hồ sơ, vị trí, cách chọn tài xế, hàng đợi của từng đơn.
import { api, el, formatKm, toast } from './api.js';
import { open } from './dialog.js';
import { fit, map, moveVehicles, setPins, setRoute } from './map.js';
import { button, poll } from './order-card.js';
import { placeField } from './place-field.js';

const $ = (id) => document.getElementById(id);

const BEHAVIORS = {
  manual: 'Người thật tự bấm',
  accept: 'Giả lập: tự nhận và chạy',
  reject: 'Giả lập: tự từ chối',
  ignore: 'Giả lập: bỏ lơ',
};
const VEHICLES = { bike: 'Xe máy', car: 'Ô tô', truck: 'Xe tải' };
const ENTRY = { waiting: 'chờ lượt', offered: 'đang nổ', accepted: 'đã nhận', rejected: 'từ chối', expired: 'hết giờ', skipped: 'bỏ lượt', cancelled: 'đơn huỷ' };
const QUEUE = { searching: ['pending', 'Đang tìm'], nobody: ['failed', 'Chưa có ai phù hợp'], accepted: ['completed', 'Đã có người nhận'], closed: ['cancelled', 'Đã đóng'] };

const percent = (value) => (value === null ? '—' : `${Math.round(value * 100)}%`);
const options = (map_, selected) => Object.entries(map_).map(([value, text]) => el('option', { value, textContent: text, selected: value === selected }));

let drivers = [];

/* ---------------- Xe trên bản đồ: đang chạy, đang rảnh, đang tắt ---------------- */

async function drawVehicles() {
  if (document.hidden) return;
  try {
    const moving = new Map((await api('/api/tracking/drivers')).map((d) => [d.driver_id, d]));
    const byId = new Map(drivers.map((d) => [d.id, d]));
    const list = [...moving.values()].map((d) => ({
      id: d.driver_id, lat: d.lat, lng: d.lng,
      title: `${byId.get(d.driver_id)?.full_name || 'Tài xế'} · đang đi đơn #${d.order_id}`,
    }));
    for (const driver of drivers) {
      if (moving.has(driver.id) || !driver.location) continue;
      list.push({
        id: driver.id, lat: driver.location.lat, lng: driver.location.lng,
        kind: driver.online ? 'idle' : 'off',
        title: `${driver.full_name} · ${driver.online ? 'đang rảnh' : 'đang tắt'}`,
      });
    }
    moveVehicles(list);
  } catch {
    // nhịp sau hỏi lại
  }
}

/* ---------------- Hồ sơ tài xế ---------------- */

async function editDriver(driver) {
  const creating = !driver;
  const field = (name, label, value, props = {}) => el('label', {}, label,
    el('input', { name, value: value ?? '', ...props }));
  const select = (name, label, choices, value) => el('label', {}, label, el('select', { name }, ...options(choices, value)));

  const address = el('input', { className: 'address', autocomplete: 'off', value: driver?.location?.address || '', placeholder: 'Chọn một gợi ý' });
  const dropdown = el('ul', { className: 'dropdown', hidden: true, role: 'listbox' });
  let picked = null;
  let typed = false;
  const search = placeField(address, dropdown, {
    getCenter: () => map.getCenter(),
    onClear: () => { picked = null; typed = true; },
    onPick: (place) => { picked = place; },
    onError: (message) => toast(message, 'error'),
  });

  const form = el('div', { className: 'voucher-form' },
    creating && field('username', 'Tên đăng nhập', '', { maxLength: 32 }),
    creating && field('password', 'Mật khẩu (từ 6 ký tự)', '', { type: 'password', autocomplete: 'new-password' }),
    field('full_name', 'Họ tên', driver?.full_name, { maxLength: 64 }),
    field('phone', 'Số điện thoại', driver?.phone, { maxLength: 20 }),
    select('vehicle', 'Loại xe', VEHICLES, driver?.vehicle || 'bike'),
    field('plate', 'Biển số', driver?.plate, { maxLength: 20 }),
    field('vehicle_model', 'Dòng xe', driver?.vehicle_model, { maxLength: 64 }),
    field('vehicle_color', 'Màu xe', driver?.vehicle_color, { maxLength: 32 }),
    select('online', 'Nhận đơn', { true: 'Đang bật', false: 'Đang tắt' }, String(driver?.online ?? true)),
    select('behavior', 'Khi được mời', BEHAVIORS, driver?.behavior || 'manual'),
    el('label', { className: 'wide' }, 'Vị trí (địa chỉ)', el('span', { className: 'combo' }, address, dropdown)),
    el('p', { className: 'wide muted', textContent: 'Số liệu có sẵn từ trước, được cộng với đơn thật trong hệ thống:' }),
    field('base_completed', 'Đơn giao thành công', driver?.base_completed ?? 0, { type: 'number', min: 0 }),
    field('base_failed', 'Đơn giao hỏng', driver?.base_failed ?? 0, { type: 'number', min: 0 }),
    field('base_cancelled', 'Đơn đã huỷ nhận', driver?.base_cancelled ?? 0, { type: 'number', min: 0 }),
    field('base_rating', 'Điểm sao (1–5)', driver?.base_rating, { type: 'number', min: 1, max: 5, step: 0.1 }),
    field('base_rating_count', 'Số lượt đánh giá', driver?.base_rating_count ?? 0, { type: 'number', min: 0 }));
  const before = new Map([...form.querySelectorAll('[name]')].map((input) => [input.name, input.value]));

  const done = open(creating ? 'Thêm tài xế' : `Sửa hồ sơ ${driver.full_name}`, [form], 'Lưu', () => {
    if (typed && address.value.trim() && !picked) return { error: 'Hãy chọn một gợi ý địa chỉ.' };
    const body = {};
    for (const input of form.querySelectorAll('[name]')) {
      const value = input.value.trim();
      if (!creating && value === before.get(input.name)) continue;
      if (input.name === 'online') body.online = value === 'true';
      else if (input.name === 'base_rating') body.base_rating = value ? Number(value) : null;
      else if (input.type === 'number') body[input.name] = Number(value || 0);
      else body[input.name] = value;
    }
    if (picked) body.location = { ...picked, address: picked.address.slice(0, 300) };
    if (creating && !(body.username && body.password.length >= 6 && body.full_name)) {
      return { error: 'Cần tên đăng nhập, mật khẩu từ 6 ký tự và họ tên.' };
    }
    return { value: body };
  });
  document.querySelector('dialog[open]').classList.add('wide');
  const body = await done;
  search.cancel();
  if (!body) return;
  try {
    await api(creating ? '/api/admin/drivers' : `/api/admin/drivers/${driver.id}`,
      { method: creating ? 'POST' : 'PUT', body });
    toast('Đã lưu', 'ok');
  } catch (error) {
    toast(error.message, 'error');
  }
  list.reset();
  list.refresh();
}

function driverCard(driver) {
  const state = !driver.online ? ['cancelled', 'Đang tắt']
    : driver.active_orders ? ['delivering', `Đang giữ ${driver.active_orders} đơn`]
      : ['completed', 'Đang rảnh'];
  return el('li', { className: 'order' },
    el('div', { className: 'order-head' },
      el('strong', { textContent: driver.full_name }),
      el('span', { className: `status ${state[0]}`, textContent: state[1] })),
    el('p', {},
      driver.plate && el('span', { className: 'plate', textContent: driver.plate }),
      el('span', { className: 'muted', textContent: ` ${[VEHICLES[driver.vehicle], driver.vehicle_model, driver.vehicle_color].filter(Boolean).join(' · ')}` })),
    el('p', { className: 'muted', textContent: `${driver.username} · ${driver.phone || 'chưa có số'} · ${BEHAVIORS[driver.behavior]}` }),
    el('p', { textContent: `★ ${driver.rating ?? '—'} · giao thành công ${percent(driver.success_rate)} · huỷ ${percent(driver.cancel_rate)} · điểm hồ sơ ${driver.profile_score}` }),
    el('p', { className: 'muted', textContent: driver.location?.address || 'Chưa có vị trí, sẽ không được nổ đơn' }),
    el('div', { className: 'order-actions' },
      button('Sửa hồ sơ', () => editDriver(driver)),
      driver.location && button('Xem trên bản đồ', () => map.easeTo({ center: [driver.location.lng, driver.location.lat], zoom: 15 }))));
}

const list = poll(
  async () => (await api('/api/admin/drivers')).map(({ idle_seconds, ...driver }) => driver),
  (result) => {
    drivers = result;
    $('drivers-title').textContent = `Đội tài xế (${result.length})`;
    $('driver-list').replaceChildren(...result.map(driverCard));
  },
  (error) => toast(error.message, 'error'),
  3000,
);

/* ---------------- Tạo tài xế mẫu ---------------- */

const seedForm = $('seed-form');
seedForm.elements.behavior.replaceChildren(...options(BEHAVIORS, 'accept'));
let seedPlace = null;
placeField(seedForm.elements.place, $('seed-dropdown'), {
  getCenter: () => map.getCenter(),
  onClear: () => { seedPlace = null; },
  onPick: (place) => { seedPlace = place; map.easeTo({ center: [place.lng, place.lat], zoom: 14 }); },
  onError: (message) => toast(message, 'error'),
});

async function seed(city) {
  const { elements } = seedForm;
  const center = seedPlace || map.getCenter();
  const buttons = [...seedForm.querySelectorAll('button')];
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const result = await api('/api/admin/drivers/seed', {
      body: {
        lat: center.lat,
        lng: center.lng,
        count: Number(elements.count.value),
        spread_km: Number(elements.spread_km.value),
        vehicle: elements.vehicle.value,
        behavior: elements.behavior.value,
        city,
      },
    });
    toast(`Tạo mới ${result.created}, dời ${result.moved}${result.busy ? `, ${result.busy} đang chạy nên giữ nguyên` : ''}`, 'ok');
    await list.refresh();
    if (city) map.easeTo({ center: [106.68, 10.78], zoom: 10 });
    else map.easeTo({ center: [center.lng, center.lat], zoom: 14 });
  } catch (error) {
    toast(error.message, 'error');
  }
  buttons.forEach((b) => { b.disabled = false; });
}

seedForm.addEventListener('submit', (event) => {
  event.preventDefault();
  seed(false);
});
$('seed-city').addEventListener('click', () => seed(true));

$('driver-add').addEventListener('click', () => editDriver(null));

/* ---------------- Cài đặt và hàng đợi nổ đơn ---------------- */

const dispatchForm = $('dispatch-form');
const WEIGHTS = ['distance', 'cancel', 'rating', 'success', 'fairness'];
const NUMBERS = ['radius_km', 'max_radius_km', 'queue_size', 'offer_seconds', 'max_active', 'fair_minutes', 'bot_seconds'];

async function loadSettings() {
  try {
    const settings = await api('/api/admin/dispatch/settings');
    dispatchForm.elements.enabled.checked = settings.enabled;
    for (const name of WEIGHTS) dispatchForm.elements[name].value = settings.weights[name];
    for (const name of NUMBERS) dispatchForm.elements[name].value = settings[name];
  } catch (error) {
    toast(error.message, 'error');
  }
}

dispatchForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const number = (name) => Number(dispatchForm.elements[name].value);
  try {
    await api('/api/admin/dispatch/settings', {
      method: 'PUT',
      body: {
        enabled: dispatchForm.elements.enabled.checked,
        weights: Object.fromEntries(WEIGHTS.map((name) => [name, number(name)])),
        ...Object.fromEntries(NUMBERS.map((name) => [name, number(name)])),
      },
    });
    toast('Đã lưu. Hàng đợi lập sau đó dùng cài đặt mới.', 'ok');
  } catch (error) {
    toast(error.message, 'error');
  }
});

let shown = 0; // lần vẽ bản đồ mới nhất, để bỏ đường đi của lần bấm cũ

// Ghim điểm lấy (A) và từng người trong hàng đợi theo thứ tự lượt, kèm đường của người đang được mời
async function showQueue(queue) {
  const mine = ++shown;
  const place = queue.pickup;
  try {
    const byId = new Map(drivers.map((d) => [d.id, d]));
    const people = queue.entries.map((entry, i) => ({ entry, i, at: byId.get(entry.driver_id)?.location })).filter((p) => p.at);
    setPins([
      { lat: place.lat, lng: place.lng, label: 'A', kind: 'pickup', title: queue.address },
      ...people.map(({ entry, i, at }) => ({ lat: at.lat, lng: at.lng, label: String(i + 1), kind: 'drop', title: `${entry.name} · ${formatKm(entry.km)}` })),
    ]);
    setRoute(null);
    fit();
    const chosen = people.find((p) => ['offered', 'accepted'].includes(p.entry.status)) || people[0];
    if (!chosen) return;
    const { path } = await api('/api/route', { body: { stops: [{ lat: chosen.at.lat, lng: chosen.at.lng }, { lat: place.lat, lng: place.lng }], vehicle: queue.vehicle } });
    if (mine !== shown) return;
    setRoute(path);
    fit();
  } catch (error) {
    toast(error.message, 'error');
  }
}

function queueCard(queue) {
  const [style, text] = QUEUE[queue.status];
  const head = ['Tài xế', 'Cách', 'Gần', 'Huỷ', 'Sao', 'Giao', 'Chờ', 'Điểm'];
  const keys = ['distance', 'cancel', 'rating', 'success', 'fairness'];
  return el('li', { className: 'order' },
    el('div', { className: 'order-head' },
      el('strong', { textContent: `Đơn #${queue.order_id} · ${VEHICLES[queue.vehicle]}` }),
      el('span', { className: `status ${style}`, textContent: text })),
    el('p', { className: 'muted', textContent: queue.address }),
    queue.entries.length > 0 && el('table', { className: 'candidates' },
      el('tr', {}, ...head.map((name) => el('th', { textContent: name }))),
      ...queue.entries.map((entry, i) => el('tr', { className: entry.status, title: entry.address },
        el('td', {}, `${i + 1}. ${entry.name}`, el('div', { className: 'muted', textContent: ENTRY[entry.status] })),
        el('td', {}, formatKm(entry.km), el('div', { className: 'muted', textContent: `${entry.minutes}′` })),
        ...keys.map((key) => el('td', { textContent: Math.round(entry.parts[key] * 100) })),
        el('td', {}, el('strong', { textContent: entry.score }))))),
    queue.matrix.candidates && el('p', { className: 'matrix muted', textContent: `Distance Matrix: hỏi ${queue.matrix.candidates} người gần nhất, ${queue.matrix.requests} lượt gọi, ${queue.matrix.elements} ô, ${queue.matrix.cached} cặp từ cache` }),
    el('div', { className: 'order-actions' }, button('Xem trên bản đồ', () => showQueue(queue))));
}

const queues = poll(
  () => api('/api/admin/dispatch/queues'),
  (result) => $('queue-list').replaceChildren(...(result.length
    ? result.map(queueCard)
    : [el('li', { className: 'muted', textContent: 'Chưa có đơn nào được điều phối.' })])),
  (error) => toast(error.message, 'error'),
  1500,
);

export function initFleet() {
  list.start();
  setInterval(drawVehicles, 1000);
  return {
    show(tab) {
      shown++;
      if (tab === 'dispatch') {
        loadSettings();
        queues.reset();
        queues.start();
      } else {
        queues.stop();
      }
    },
  };
}
