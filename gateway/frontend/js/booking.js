// Màn hình đặt giao hàng và danh sách đơn.
import { api, el, formatDuration, formatKm, formatVnd, toast } from './api.js';
import { fit, map, moveVehicles, setPins, setRoute, showTrip } from './map.js';
import { placeField } from './place-field.js';
import { icon } from './icons.js';
import { initOrders } from './orders.js';

const MAX_DROPS = 8;
const VEHICLE_ICONS = { bike: 'scooter', car: 'car', truck: 'truck' };

const stopList = document.getElementById('stops');
const addButton = document.getElementById('add-drop');
const optimizeBox = document.getElementById('optimize');
const vehicleBox = document.getElementById('vehicles');
const summary = document.getElementById('summary');
const submitButton = document.getElementById('submit-order');
const mapHint = document.getElementById('map-hint');

let stops = []; // stops[0] là điểm lấy hàng
let vehicle = 'bike';
let quote = null; // { ...phản hồi /api/quote, drops: các stop đã gửi }
let quoteTicket = 0;
let routeTicket = 0;
let quoteTimer;
let lastFocused = null;
let armed = null; // ô đang chờ người dùng bấm lên bản đồ
let tab = 'book';

const nameOf = (stop) => (stop === stops[0] ? 'điểm lấy hàng' : `điểm giao ${stops.indexOf(stop)}`);

/* ---------------- Các ô địa chỉ ---------------- */

function createStop(initial = {}) {
  const stop = { place: null };
  const input = el('input', {
    type: 'text', className: 'address', autocomplete: 'off', spellcheck: false, role: 'combobox',
  });
  const dropdown = el('ul', { className: 'dropdown', hidden: true, role: 'listbox' });
  stop.badge = el('span', { className: 'badge' });
  stop.input = input;
  stop.pickButton = el('button', {
    type: 'button', className: 'icon', title: 'Chọn trên bản đồ', ariaLabel: 'Chọn trên bản đồ',
    onclick: () => arm(armed === stop ? null : stop),
  });
  stop.pickButton.append(icon('pin'));
  stop.removeButton = el('button', {
    type: 'button', className: 'icon', title: 'Bỏ điểm giao này', ariaLabel: 'Bỏ điểm giao này',
    onclick: () => removeStop(stop),
  });
  stop.removeButton.append(icon('close'));

  const field = (name, placeholder, maxLength, type = 'text') => {
    stop[name] = el('input', { type, placeholder, maxLength, value: initial[name] || '' });
    return stop[name];
  };
  stop.element = el('li', { className: 'stop' },
    stop.badge,
    el('div', { className: 'stop-body' },
      el('div', { className: 'stop-row' },
        el('div', { className: 'combo' }, input, dropdown),
        stop.pickButton, stop.removeButton),
      el('details', {},
        el('summary', { textContent: 'Người liên hệ, ghi chú' }),
        el('div', { className: 'contact' },
          field('contact_name', 'Tên', 64),
          field('phone', 'Số điện thoại', 20, 'tel'),
          field('note', 'Ghi chú cho tài xế', 200)))));

  stop.field = placeField(input, dropdown, {
    getCenter: () => map.getCenter(),
    onClear: () => setPlace(stop, null),
    onPick: (place) => { setPlace(stop, place); fit(); },
    onError: (message) => toast(message, 'error'),
  });
  input.addEventListener('focus', () => { lastFocused = stop; updateHint(); });

  if (initial.lat !== undefined) {
    stop.place = { lat: initial.lat, lng: initial.lng, address: initial.address };
    input.value = initial.address;
  }
  return stop;
}

function addStop(initial) {
  const stop = createStop(initial);
  stops.push(stop);
  stopList.append(stop.element);
  renumber();
  return stop;
}

function removeStop(stop) {
  stop.field.cancel();
  stops = stops.filter((other) => other !== stop);
  stop.element.remove();
  if (armed === stop) arm(null);
  if (lastFocused === stop) lastFocused = null;
  renumber();
  changed();
}

function renumber() {
  stops.forEach((stop, index) => {
    stop.input.placeholder = index === 0 ? 'Địa chỉ lấy hàng' : `Địa chỉ giao hàng ${index}`;
    stop.input.setAttribute('aria-label', stop.input.placeholder);
    stop.badge.className = `badge ${index === 0 ? 'pickup' : 'drop'}`;
    stop.badge.textContent = index === 0 ? 'A' : String(index);
    stop.removeButton.hidden = index === 0 || stops.length <= 2;
  });
  addButton.disabled = stops.length > MAX_DROPS;
  updateHint();
}

function setPlace(stop, place) {
  if (!place && !stop.place) return;
  stop.place = place;
  stop.input.classList.toggle('picked', Boolean(place));
  changed();
}

/* ---------------- Chọn điểm trên bản đồ (reverse geocoding) ---------------- */

const mapTarget = () => armed
  || (lastFocused && !lastFocused.place ? lastFocused : null)
  || stops.find((stop) => !stop.place);

function arm(stop) {
  armed = stop;
  stops.forEach((other) => other.pickButton.classList.toggle('on', other === stop));
  map.getCanvas().style.cursor = stop ? 'crosshair' : '';
  updateHint();
}

function updateHint() {
  const target = tab === 'book' ? mapTarget() : null;
  mapHint.hidden = !target;
  if (target) mapHint.textContent = `Bấm lên bản đồ để chọn ${nameOf(target)}`;
}

async function placeFromMap(stop, lat, lng) {
  stop.field.cancel();
  const point = { lat, lng, address: `${lat.toFixed(6)}, ${lng.toFixed(6)}` };
  stop.input.value = 'Đang tìm địa chỉ…';
  setPlace(stop, point); // ghim hiện ngay, địa chỉ điền sau
  try {
    const found = await api(`/api/geocode?latlng=${lat},${lng}`);
    if (stop.place !== point) return;
    point.address = found.formatted_address;
  } catch (error) {
    if (stop.place !== point) return;
    if (error.status !== 404) toast(error.message, 'error');
  }
  stop.input.value = point.address;
  drawPins();
}

map.on('click', (event) => {
  if (tab !== 'book') return;
  const target = mapTarget();
  if (!target) {
    toast('Các điểm đã đủ. Kéo ghim để chỉnh, hoặc bấm nút ghim ở ô muốn chọn lại.');
    return;
  }
  arm(null);
  placeFromMap(target, event.lngLat.lat, event.lngLat.lng);
});

/* ---------------- Ghim, báo giá, đường đi ---------------- */

// Các điểm giao theo đúng thứ tự sẽ đi
function orderedDrops() {
  if (quote) return quote.order.map((i) => quote.drops[i]);
  return stops.slice(1).filter((stop) => stop.place);
}

function drawPins() {
  if (tab !== 'book') return;
  const pins = [];
  const add = (stop, label, kind) => pins.push({
    lat: stop.place.lat, lng: stop.place.lng, label, kind, title: stop.place.address,
    onMove: (lat, lng) => placeFromMap(stop, lat, lng),
  });
  if (stops[0].place) add(stops[0], 'A', 'pickup');
  orderedDrops().forEach((stop, i) => {
    // Số trên ghim = thứ tự giao; số trên ô nhập đổi theo cho khớp
    add(stop, String(i + 1), 'drop');
    stop.badge.textContent = String(i + 1);
  });
  setPins(pins);
}

/* ---------------- Voucher ---------------- */

const voucherInput = document.getElementById('voucher-code');
const voucherNote = document.getElementById('voucher-note');
const voucherList = document.getElementById('voucher-list');
let voucher = null; // { code, discount_vnd } đang áp dụng được cho giá hiện tại
let voucherTicket = 0;

const discount = () => voucher?.discount_vnd || 0;

function note(text, kind = 'muted') {
  voucherNote.textContent = text;
  voucherNote.className = kind;
  voucherNote.hidden = !text;
}

// Hỏi lại mỗi khi mã, giá hoặc loại xe đổi: server là nơi quyết định giảm bao nhiêu
async function applyVoucher() {
  const ticket = ++voucherTicket;
  const code = voucherInput.value.trim().toUpperCase();
  const choice = selected();
  voucher = null;
  if (!code || !choice) {
    note(code ? 'Mã sẽ được áp dụng khi có giá.' : '');
    renderPrice();
    return;
  }
  note('Đang kiểm tra mã…');
  renderPrice();
  try {
    const result = await api('/api/vouchers/preview', { body: { code, fee_vnd: choice.fee_vnd, vehicle } });
    if (ticket !== voucherTicket) return;
    voucher = result;
    note(`✓ Giảm ${formatVnd(result.discount_vnd)}`, 'saved');
  } catch (error) {
    if (ticket !== voucherTicket) return;
    note(error.message, 'error');
  }
  renderPrice();
}

function renderPrice() {
  renderVehicles();
  if (quote) renderSummary();
}

async function loadVouchers() {
  try {
    const list = await api('/api/vouchers');
    voucherList.replaceChildren(...list.map((item) => {
      const value = item.kind === 'percent'
        ? `-${item.value}%${item.max_discount_vnd ? ` tối đa ${formatVnd(item.max_discount_vnd)}` : ''}`
        : `-${formatVnd(item.value)}`;
      return el('button', {
        type: 'button', className: 'chip', title: item.description,
        textContent: `${item.code} · ${value}`,
        onclick: () => { voucherInput.value = item.code; applyVoucher(); },
      });
    }));
  } catch {
    voucherList.replaceChildren(); // không có danh sách thì vẫn gõ mã được
  }
}

document.getElementById('voucher-apply').addEventListener('click', applyVoucher);
voucherInput.addEventListener('keydown', (event) => { if (event.key === 'Enter') applyVoucher(); });
voucherInput.addEventListener('input', () => {
  voucherTicket++;
  voucher = null;
  note('');
  renderPrice();
});

/* ---------------- Tài xế quanh điểm lấy (distance matrix) ---------------- */

const nearbyNote = document.getElementById('nearby-note');
let nearbyTicket = 0;
let nearbyKey = '';

function clearNearby() {
  nearbyTicket++;
  nearbyKey = '';
  nearbyNote.hidden = true;
  if (tab === 'book') moveVehicles([]);
}

// Gọi khi đổi điểm lấy hoặc loại xe, và định kỳ để thấy tài xế mới rảnh
async function loadNearby() {
  const place = stops[0]?.place;
  if (tab !== 'book' || !place) {
    clearNearby();
    return;
  }
  const key = `${vehicle}:${place.lat},${place.lng}`;
  if (key !== nearbyKey) clearNearby();
  nearbyKey = key;
  const ticket = ++nearbyTicket;
  try {
    const { drivers, radius_km: radius } = await api(
      `/api/dispatch/nearby?lat=${place.lat}&lng=${place.lng}&vehicle=${vehicle}`);
    if (ticket !== nearbyTicket) return;
    nearbyNote.hidden = false;
    nearbyNote.textContent = drivers.length
      ? `${drivers.length} tài xế quanh điểm lấy · gần nhất ${formatKm(drivers[0].distance_km)}, khoảng ${formatDuration(drivers[0].minutes)}`
      : `Chưa có tài xế rảnh trong ${formatKm(radius)} quanh điểm lấy, bạn vẫn đặt được.`;
    moveVehicles(drivers.map((d, i) => ({
      id: `near-${i}`, lat: d.lat, lng: d.lng, kind: 'idle', title: `Cách điểm lấy ${formatKm(d.distance_km)}`,
    })));
  } catch {
    // thông tin phụ, không có cũng đặt được
  }
}

setInterval(() => { if (!document.hidden && tab === 'book' && stops[0]?.place) loadNearby(); }, 10_000);

/* ---------------- Theo dõi tài xế ---------------- */

let trackTimer = null;
let trackTicket = 0;

function stopTracking() {
  trackTicket++;
  clearInterval(trackTimer);
  moveVehicles([]);
  if (tab === 'orders') mapHint.hidden = true;
}

function startTracking(order) {
  const ticket = ++trackTicket;
  let busy = false;
  let last = '';
  let target = null; // điểm tài xế đang tới
  let later = null; // đường đi tiếp sau điểm đó, vẽ nhạt
  let street = ''; // tài xế đang ở đâu (reverse geocoding)
  let streetAt = 0;
  const locate = async ({ lat, lng }) => {
    // 15 giây một lần: đủ để khách biết xe tới đâu mà không tốn lượt geocode
    if (Date.now() - streetAt < 15_000) return;
    streetAt = Date.now();
    const found = await api(`/api/geocode?latlng=${lat.toFixed(4)},${lng.toFixed(4)}`);
    street = ` · đang ở ${found.formatted_address}`;
  };
  const visited = new Set(order.done);
  const loadLater = async (stop) => {
    if (target !== null) visited.add(target);
    target = stop;
    later = null;
    const points = [order.stops[stop], ...order.stops.filter((_, i) => i > 0 && i !== stop && !visited.has(i))]
      .map(({ lat, lng }) => ({ lat, lng }));
    if (points.length < 2) return;
    const { path } = await api('/api/route', { body: { stops: points, vehicle: order.vehicle } });
    if (target === stop) later = path;
  };
  const tick = async () => {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const { status, driver } = await api(`/api/tracking/orders/${order.id}`);
      if (ticket !== trackTicket) return;
      if (status !== 'accepted' && status !== 'delivering') {
        stopTracking();
        return;
      }
      if (!driver) {
        mapHint.hidden = false;
        mapHint.textContent = `Đơn #${order.id}: tài xế đang xem lộ trình`;
        return;
      }
      moveVehicles([{ id: 'driver', lat: driver.lat, lng: driver.lng, title: 'Tài xế' }]);
      locate(driver).catch(() => {});
      mapHint.hidden = false;
      if (!driver.heading_here) {
        mapHint.textContent = `Đơn #${order.id}: tài xế đang ghé điểm của đơn khác trước`;
        if (last !== 'other') setRoute(null);
        last = 'other';
        return;
      }
      const where = driver.stop === 0 ? 'điểm lấy hàng' : `điểm giao ${driver.stop}`;
      mapHint.textContent = driver.arrived
        ? `Đơn #${order.id}: tài xế đã tới ${where}`
        : `Đơn #${order.id}: tài xế đang đến ${where}, còn ${formatDuration(Math.max(1, Math.round(driver.eta_seconds / 60)))}${street}`;
      if (driver.stop !== target) loadLater(driver.stop).catch(() => {});
      setRoute(driver.path, later); // đường đậm chỉ còn phần chưa đi
      last = 'here';
    } catch (error) {
      if (ticket === trackTicket) toast(error.message, 'error');
    } finally {
      busy = false;
    }
  };
  clearInterval(trackTimer);
  trackTimer = setInterval(tick, 1000);
  tick();
}

function changed() {
  voucherTicket++;
  voucher = null;
  quote = null;
  quoteTicket++;
  routeTicket++;
  clearTimeout(quoteTimer);
  setRoute(null);
  loadNearby();
  stops.slice(1).forEach((stop, i) => { stop.badge.textContent = String(i + 1); });
  drawPins();
  updateHint();
  renderVehicles();
  const ready = stops[0].place && stops.slice(1).some((stop) => stop.place);
  summary.replaceChildren(el('p', {
    className: 'muted',
    textContent: ready ? 'Đang tính giá…' : 'Chọn điểm lấy hàng và ít nhất một điểm giao để xem giá.',
  }));
  if (ready) quoteTimer = setTimeout(requestQuote, 400);
}

async function requestQuote() {
  const ticket = ++quoteTicket;
  const drops = stops.slice(1).filter((stop) => stop.place);
  const coords = ({ place }) => ({ lat: place.lat, lng: place.lng });
  try {
    const result = await api('/api/quote', {
      body: { pickup: coords(stops[0]), drops: drops.map(coords), optimize: optimizeBox.checked },
    });
    if (ticket !== quoteTicket) return;
    quote = { ...result, drops };
    if (!result.vehicles.find((v) => v.vehicle === vehicle)?.available) {
      vehicle = result.vehicles.find((v) => v.available)?.vehicle || vehicle;
    }
    drawPins();
    renderVehicles();
    renderSummary();
    fit();
    requestRoute();
    applyVoucher();
  } catch (error) {
    if (ticket !== quoteTicket) return;
    summary.replaceChildren(
      el('p', { className: 'error', textContent: error.message }),
      el('button', { type: 'button', className: 'secondary', textContent: 'Thử lại', onclick: changed }),
    );
  }
}

async function requestRoute() {
  const ticket = ++routeTicket;
  setRoute(null);
  const points = [stops[0], ...orderedDrops()].map(({ place }) => ({ lat: place.lat, lng: place.lng }));
  try {
    const { path } = await api('/api/route', { body: { stops: points, vehicle } });
    if (ticket !== routeTicket || tab !== 'book') return;
    setRoute(path);
    fit();
  } catch (error) {
    // Vẽ hỏng không làm mất giá
    if (ticket === routeTicket) toast(`Không vẽ được đường đi: ${error.message}`, 'error');
  }
}

const selected = () => quote?.vehicles.find((v) => v.vehicle === vehicle && v.available);

let tariffs = []; // tên và tải trọng từng xe, lấy từ server

function renderVehicles() {
  vehicleBox.replaceChildren(...(quote?.vehicles || tariffs).map((item) => {
    const unavailable = quote && !item.available;
    return el('button', {
      type: 'button',
      className: `vehicle${item.vehicle === vehicle ? ' on' : ''}`,
      disabled: Boolean(unavailable),
      title: item.reason || '',
      onclick: () => {
        if (vehicle === item.vehicle) return;
        vehicle = item.vehicle;
        renderVehicles();
        loadNearby();
        if (quote) { renderSummary(); requestRoute(); applyVoucher(); }
      },
    },
    el('span', { className: 'vehicle-icon' }, icon(VEHICLE_ICONS[item.vehicle])),
    el('span', { className: 'vehicle-info' },
      el('strong', { textContent: item.name }),
      el('small', { textContent: unavailable ? item.reason : item.capacity })),
    el('span', { className: 'vehicle-price', textContent: quote && item.available ? formatVnd(item.fee_vnd) : '—' }));
  }));
  submitButton.disabled = !selected();
  submitButton.textContent = selected() ? `Đặt giao · ${formatVnd(selected().fee_vnd - discount())}` : 'Đặt giao';
}

function renderSummary() {
  const choice = selected();
  if (!choice) {
    summary.replaceChildren(el('p', { className: 'error', textContent: 'Không loại xe nào đi được tuyến này.' }));
    return;
  }
  const row = (label, value) => el('div', { className: 'line' },
    el('span', { textContent: label }), el('span', { textContent: value }));
  const { requests, elements, cached } = quote.matrix;
  summary.replaceChildren(
    row('Quãng đường · thời gian', `${formatKm(choice.distance_km)} · ${formatDuration(choice.duration_min)}`),
    row('Chi phí phương tiện', formatVnd(choice.base_fee_vnd)),
    row('Phí quãng đường', formatVnd(choice.distance_fee_vnd)),
    choice.stop_fee_vnd ? row(`Thêm ${quote.drops.length - 1} điểm giao`, formatVnd(choice.stop_fee_vnd)) : '',
    discount() ? row(`Voucher ${voucher.code}`, `-${formatVnd(discount())}`) : '',
    quote.saved_km > 0
      ? el('p', { className: 'saved', textContent: `✓ Đã sắp lại thứ tự giao, ngắn hơn ${formatKm(quote.saved_km)}` })
      : '',
    el('p', {
      className: 'matrix muted',
      textContent: `Distance Matrix: ${requests} lượt gọi, ${elements} ô, ${cached} cặp từ cache`,
    }),
  );
}

/* ---------------- Đặt đơn ---------------- */

function reset(initialStops = [{}, {}]) {
  stops.forEach((stop) => stop.field.cancel());
  stops = [];
  stopList.replaceChildren();
  lastFocused = null;
  arm(null);
  initialStops.forEach(addStop);
  stops.forEach((stop) => stop.input.classList.toggle('picked', Boolean(stop.place)));
  changed();
}

submitButton.addEventListener('click', async () => {
  const choice = selected();
  if (!choice) return;
  const detail = (stop) => ({
    lat: stop.place.lat, lng: stop.place.lng, address: stop.place.address,
    contact_name: stop.contact_name.value.trim(), phone: stop.phone.value.trim(), note: stop.note.value.trim(),
  });
  submitButton.disabled = true;
  try {
    const order = await api('/api/orders', {
      body: {
        pickup: detail(stops[0]),
        drops: quote.drops.map(detail),
        optimize: optimizeBox.checked,
        vehicle,
        expected_fee_vnd: choice.fee_vnd,
        voucher_code: voucher?.code || '',
        expected_discount_vnd: discount(),
      },
    });
    toast(`Đã đặt đơn #${order.id}`, 'ok');
    voucherInput.value = '';
    note('');
    reset();
    loadVouchers();
    showTab('orders');
  } catch (error) {
    toast(error.message, 'error');
    if (error.status === 409) changed();
    else submitButton.disabled = false;
  }
});

addButton.addEventListener('click', () => {
  if (stops.length > MAX_DROPS) return;
  addStop().input.focus();
});
optimizeBox.addEventListener('change', changed);

/* ---------------- Tab ---------------- */

const orders = initOrders({
  onShow: async (order) => {
    stopTracking();
    const ticket = ++routeTicket;
    try {
      await showTrip(order, () => ticket === routeTicket && tab === 'orders');
      if (ticket !== routeTicket) return;
      if (order.status === 'accepted' || order.status === 'delivering') startTracking(order);
    } catch (error) {
      toast(`Không vẽ được đường đi: ${error.message}`, 'error');
    }
  },
  onNews: () => {
    if (tab !== 'orders') document.querySelector('[data-tab="orders"]').classList.add('news');
    loadVouchers();
  },
  onRebook: (order) => {
    showTab('book');
    vehicle = order.vehicle;
    reset(order.stops);
    fit();
  },
});

function showTab(next) {
  tab = next;
  routeTicket++;
  document.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  document.getElementById('book-panel').hidden = tab !== 'book';
  document.getElementById('orders-panel').hidden = tab !== 'orders';
  arm(null);
  setRoute(null);
  stopTracking();
  if (tab === 'orders') {
    document.querySelector('[data-tab="orders"]').classList.remove('news');
    mapHint.hidden = true;
    setPins([]);
  } else {
    drawPins();
    updateHint();
    loadNearby();
    if (quote) requestRoute();
  }
}

document.querySelectorAll('[data-tab]').forEach((button) => {
  button.addEventListener('click', () => showTab(button.dataset.tab));
});

api('/api/vehicles').then((list) => { tariffs = list; if (!quote) renderVehicles(); }).catch(() => {});
reset();
loadVouchers();
orders.start(); // chạy suốt để báo trạng thái đơn kể cả khi đang ở màn hình đặt hàng
