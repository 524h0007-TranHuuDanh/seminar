// Màn hình tài xế: gom nhiều đơn cùng loại xe vào một tuyến, đi từng điểm, từ chối, xem thu nhập.
import { api, el, formatDuration, formatKm, formatVnd, toast } from './api.js';
import { askReason } from './dialog.js';
import { fit, map, moveVehicles, setPins, setRoute, showTrip } from './map.js';
import { button, orderCard, poll, stars } from './order-card.js';
import { placeField } from './place-field.js';

const $ = (id) => document.getElementById(id);

const REJECT_REASONS = ['Quá xa vị trí của tôi', 'Cước chưa phù hợp', 'Hàng cồng kềnh, không chở được', 'Đang bận việc khác'];
const RELEASE_REASONS = ['Xe gặp sự cố', 'Không liên lạc được người gửi', 'Hàng không đúng mô tả', 'Việc đột xuất'];
const FAIL_REASONS = ['Người nhận từ chối nhận', 'Không liên lạc được người nhận', 'Sai địa chỉ', 'Hàng bị hư hỏng'];

let mode = 'distance';
let data = null; // bảng đơn mới nhất từ server
let plan = null; // tuyến chung của các đơn đang nhận
let planKey = ''; // trạng thái các đơn mà `plan` được tính cho
let previewId = null; // đơn đang xem thử trên bản đồ, null = đang hiện chuyến của mình
let planTicket = 0;
let mapTicket = 0;
let live = null; // vị trí xe giả lập của chính mình
let ahead = null; // đường đi qua các việc còn lại: nhạt khi đã chạy, cả chuyến khi đang xem trước
let nearby = { key: '', byOrder: new Map(), note: '' }; // khoảng cách tới điểm lấy của đơn đang chờ
let deadlines = new Map(); // đơn đang nổ -> lúc hết hạn bấm

const keyOf = (board) => JSON.stringify([
  mode, board.started, !board.started && board.location,
  ...board.active.map((o) => [o.id, o.status, o.done, o.failed.length]),
]);
const contact = (stop) => [stop.contact_name, stop.phone, stop.note].filter(Boolean).join(' · ');
const stepName = (step) => `${step.stop === 0 ? 'Lấy hàng' : 'Giao hàng'} · đơn #${step.order_id}`;

/* ---------------- Bản đồ ---------------- */

async function preview(order) {
  const mine = ++mapTicket;
  previewId = order.id;
  try {
    await showTrip(order, () => mine === mapTicket);
  } catch (error) {
    toast(`Không vẽ được đường đi: ${error.message}`, 'error');
  }
}

// Ghim đánh số theo thứ tự đi của cả chuyến; xanh là điểm lấy, cam là điểm giao
async function drawPlan() {
  const mine = ++mapTicket;
  previewId = null;
  ahead = null;
  setRoute(null);
  if (!plan?.steps.length) {
    setPins([]);
    return;
  }
  setPins(plan.steps.map((step, i) => ({
    lat: step.lat,
    lng: step.lng,
    label: String(i + 1),
    kind: step.stop === 0 ? 'pickup' : 'drop',
    title: `${stepName(step)}: ${step.address}`,
  })));
  fit();
  // Chỉ nối các việc với nhau (lấy -> giao); đoạn từ xe tới việc đầu tiên do xe giả lập cung cấp
  const points = plan.steps.map(({ lat, lng }) => ({ lat, lng }));
  if (points.length < 2) {
    drawTrip();
    return;
  }
  try {
    const { path } = await api('/api/route', { body: { stops: points, vehicle: data.active[0].vehicle } });
    if (mine !== mapTicket) return;
    ahead = path;
    drawTrip();
    fit();
  } catch (error) {
    toast(`Không vẽ được đường đi: ${error.message}`, 'error');
  }
}

// Đang tới đúng việc đầu tiên của tuyến thì mới vẽ chặng đậm
const heading = () => live && plan?.steps[0]
  && live.order_id === plan.steps[0].order_id && live.stop === plan.steps[0].stop;

// Đậm: phần còn lại của chặng đang đi, ngắn dần theo xe. Nhạt: các chặng sau
function drawTrip() {
  if (previewId !== null || !plan?.steps.length) return;
  setRoute(data.started && heading() ? live.path : null, ahead);
}

function showVehicle() {
  const here = live || data?.location;
  moveVehicles(here ? [{ id: 'me', lat: here.lat, lng: here.lng, title: 'Vị trí của bạn' }] : []);
}

// Xe của mình theo đồng hồ giả lập
function showEta() {
  const slot = $('next-eta');
  if (!slot) return;
  const next = plan?.steps[0];
  if (!live || !next || live.order_id !== next.order_id || live.stop !== next.stop) slot.textContent = '';
  else if (live.arrived) slot.textContent = 'Bạn đã tới nơi';
  else slot.textContent = `Còn ${formatDuration(Math.max(1, Math.round(live.eta_seconds / 60)))} nữa tới nơi`;
}

let asking = false;
setInterval(async () => {
  if (asking || document.hidden) return;
  asking = true;
  try {
    live = (await api('/api/tracking/me')).driver;
    showVehicle();
    drawTrip();
    showEta();
  } catch {
    // mất một nhịp không sao, nhịp sau hỏi lại
  } finally {
    asking = false;
  }
}, 1000);

/* ---------------- Tuyến chung ---------------- */

async function loadPlan() {
  const mine = ++planTicket;
  plan = null;
  $('trip-plan').replaceChildren(el('p', { className: 'muted', textContent: 'Đang tính tuyến tốt nhất…' }));
  try {
    const result = await api(`/api/driver/trip?mode=${mode}`);
    if (mine !== planTicket) return; // đã đổi chế độ hoặc đơn: bỏ kết quả cũ
    plan = result;
    renderPlan();
    drawPlan();
  } catch (error) {
    if (mine !== planTicket) return;
    $('trip-plan').replaceChildren(
      el('p', { className: 'error', textContent: error.message }),
      button('Thử lại', loadPlan));
  }
}

async function failStop(next) {
  const reason = await askReason(`Không giao được đơn #${next.order_id}`, FAIL_REASONS);
  if (reason) act(`/api/driver/orders/${next.order_id}/fail`, { stop: next.stop, reason });
}

async function giveUp(url, title, presets) {
  const reason = await askReason(title, presets);
  if (reason) act(url, { reason });
}

const stepList = (steps, from) => el('ol', { className: 'order-stops' }, ...steps.map((step, i) => el('li', {},
  el('span', { className: `badge ${step.stop === 0 ? 'pickup' : 'drop'}`, textContent: String(from + i) }),
  el('div', {},
    el('small', { className: 'muted', textContent: stepName(step) }),
    el('div', { textContent: step.address })))));

async function beginTrip() {
  await act('/api/driver/trip/start');
}

function renderPlan() {
  if (!plan.steps.length) return;
  const total = `${formatKm(plan.distance_km)} · ${formatDuration(plan.duration_min)}`;
  if (!data.started) {
    $('trip-plan').replaceChildren(
      el('div', { className: 'next-step' },
        el('small', { textContent: 'Xem lộ trình trước khi đi' }),
        el('strong', { textContent: total }),
        el('div', { className: 'muted', textContent: data.location
          ? 'Tính từ vị trí của bạn. Đường nhạt trên bản đồ là lộ trình lấy và giao.'
          : 'Chưa đặt vị trí của bạn, xe sẽ xuất phát gần điểm lấy hàng.' }),
        stepList(plan.steps, 1),
        button('Chấp nhận lộ trình, bắt đầu đi', beginTrip, 'primary')));
    return;
  }
  const [next, ...rest] = plan.steps;
  const saved = [
    plan.saved_km > 0 && formatKm(plan.saved_km),
    plan.saved_min > 0 && formatDuration(plan.saved_min),
  ].filter(Boolean).join(', ');
  $('trip-plan').replaceChildren(...[
    el('p', { className: 'muted', textContent: `Còn ${total}` }),
    el('p', { className: 'legend' }, el('span', { textContent: 'Chặng đang đi' }), el('span', { textContent: 'Đi tiếp sau đó' })),
    saved && el('p', { className: 'saved', textContent: `✓ Đỡ hơn chạy từng đơn: ${saved}` }),
    el('div', { className: 'next-step' },
      el('small', { textContent: 'Bước tiếp theo' }),
      el('strong', { textContent: stepName(next) }),
      el('div', { textContent: next.address }),
      el('div', { className: 'muted', textContent: contact(next) }),
      el('div', { id: 'next-eta', className: 'saved' }),
      button(next.stop === 0 ? 'Đã lấy hàng' : 'Đã giao',
        () => act(`/api/driver/orders/${next.order_id}/advance`, { stop: next.stop }), 'primary'),
      next.stop > 0 && button('Không giao được', () => failStop(next))),
    rest.length > 0 && stepList(rest, 2),
  ].filter(Boolean));
  showEta();
}

/* ---------------- Vị trí của tài xế (autocomplete, geocoding, distance matrix) ---------------- */

const locationInput = $('location-input');
let picking = false;

function arm(on) {
  picking = on;
  $('location-pick').classList.toggle('on', on);
  map.getCanvas().style.cursor = on ? 'crosshair' : '';
  updateLocation();
}

function updateLocation() {
  const locked = Boolean(data?.started);
  locationInput.disabled = locked;
  $('location-pick').disabled = locked;
  if (document.activeElement !== locationInput) {
    const place = data?.location;
    locationInput.value = place ? place.address || `${place.lat.toFixed(6)}, ${place.lng.toFixed(6)}` : '';
  }
  $('location-note').textContent = locked ? 'Đang chạy chuyến: vị trí đi theo xe.'
    : picking || !data?.location ? 'Gõ địa chỉ hoặc bấm lên bản đồ để đặt vị trí.' : '';
}

async function saveLocation({ lat, lng, address }) {
  try {
    await api('/api/driver/location', { body: { lat, lng, address: address.slice(0, 300) } });
  } catch (error) {
    toast(error.message, 'error');
  }
  arm(false);
  watcher.reset();
  await watcher.refresh();
}

const locationField = placeField(locationInput, $('location-dropdown'), {
  getCenter: () => map.getCenter(),
  onClear: () => {},
  onPick: (place) => { locationInput.blur(); saveLocation(place); map.easeTo({ center: [place.lng, place.lat], zoom: 14 }); },
  onError: (message) => toast(message, 'error'),
});

$('location-pick').addEventListener('click', () => arm(!picking));

map.on('click', async (event) => {
  if (!data || data.started || (!picking && data.location)) return;
  locationField.cancel();
  const { lat, lng } = event.lngLat;
  let address = `${lat.toFixed(6)}, ${lng.toFixed(6)}`;
  try {
    address = (await api(`/api/geocode?latlng=${lat},${lng}`)).formatted_address;
  } catch (error) {
    if (error.status !== 404) toast(error.message, 'error');
  }
  saveLocation({ lat, lng, address });
});

// Chỉ hỏi Distance Matrix khi vị trí hoặc danh sách đơn chờ thay đổi
async function loadNearby() {
  const key = JSON.stringify([data.location?.lat, data.location?.lng, data.available.map((o) => o.id)]);
  if (key === nearby.key) return;
  nearby = { key, byOrder: new Map(), note: '' };
  if (!data.location || !data.available.length) return;
  try {
    const { distances, matrix } = await api('/api/driver/distances');
    if (nearby.key !== key) return;
    nearby.byOrder = new Map(distances.map((d) => [d.order_id, d]));
    nearby.note = `Distance Matrix: ${matrix.requests} lượt gọi, ${matrix.elements} ô, ${matrix.cached} cặp từ cache`;
    renderAvailable();
  } catch (error) {
    if (nearby.key === key) nearby.key = ''; // lần sau hỏi lại
  }
}

/* ---------------- Danh sách đơn ---------------- */

async function act(url, body) {
  $('work-panel').querySelectorAll('button:not([data-mode])').forEach((b) => { b.disabled = true; });
  try {
    await api(url, { method: 'POST', body });
  } catch (error) {
    toast(error.message, 'error');
  }
  // Vẽ lại cả khi dữ liệu không đổi, để bật lại các nút vừa khoá sau một thao tác lỗi
  planKey = '';
  watcher.reset();
  await watcher.refresh();
}

const collect = (order) => el('p', {
  className: 'muted',
  textContent: `Thu của khách: ${formatVnd(order.fee_vnd - order.discount_vnd)} · Bạn được: ${formatVnd(order.fee_vnd)}`,
});

// Thẻ đơn có thêm dòng tiền: giá trên thẻ là giá khách trả, tài xế vẫn nhận đủ cước
function moneyCard(order, ...actions) {
  const card = orderCard(order, ...actions);
  card.lastChild.before(collect(order));
  return card;
}

const activeCard = (order) => moneyCard(order,
  button('Xem riêng đơn này', () => preview(order)),
  order.status === 'accepted' && button('Huỷ nhận đơn',
    () => giveUp(`/api/driver/orders/${order.id}/release`, `Huỷ nhận đơn #${order.id}`, RELEASE_REASONS)));

function renderTrip() {
  const { active, max_orders: maxOrders, max_drops: maxDrops } = data;
  $('trip').hidden = !active.length;
  if (!active.length) return;
  const drops = active.reduce((sum, o) => sum + o.stops.length - 1, 0);
  $('trip-title').textContent = `Chuyến của bạn: ${active.length}/${maxOrders} đơn, ${drops}/${maxDrops} điểm giao`;
  $('active-list').replaceChildren(...active.map(activeCard));
}

const secondsLeft = (id) => Math.max(0, Math.round(((deadlines.get(id) ?? 0) - Date.now()) / 1000));
setInterval(() => {
  document.querySelectorAll('[data-offer]').forEach((slot) => {
    slot.textContent = `Đơn nổ cho bạn · còn ${secondsLeft(Number(slot.dataset.offer))} giây để nhận`;
  });
}, 500);

function emptyText() {
  if (!data.online) return 'Bạn đang tắt nhận đơn.';
  if (!data.dispatch) return 'Chưa có đơn nào cho loại xe của bạn. Danh sách tự cập nhật.';
  if (!data.location) return 'Đặt vị trí của bạn để được nổ đơn.';
  return 'Đang chờ nổ đơn. Đơn gần bạn sẽ hiện ở đây.';
}

// Đơn gần mình nhất đứng đầu
function renderAvailable() {
  const { active, available, max_orders: maxOrders } = data;
  const full = active.length >= maxOrders;
  const km = (order) => nearby.byOrder.get(order.id)?.distance_km ?? Infinity;
  $('available-title').textContent = `${data.dispatch ? 'Đơn được mời' : 'Đơn đang chờ'} (${available.length})`;
  $('matrix-note').textContent = nearby.note;
  $('available-list').replaceChildren(...(available.length
    ? [...available].sort((a, b) => km(a) - km(b) || a.id - b.id).map((order) => {
      const card = moneyCard(order,
        button('Xem tuyến', () => preview(order)),
        !full && button(active.length ? 'Gom thêm đơn này' : 'Nhận đơn',
          () => act(`/api/driver/orders/${order.id}/accept`), 'accept'),
        button('Từ chối',
          () => giveUp(`/api/driver/orders/${order.id}/reject`, `Từ chối đơn #${order.id}`, REJECT_REASONS)));
      const near = nearby.byOrder.get(order.id);
      if (near) {
        card.firstChild.after(el('p', {
          className: 'distance',
          textContent: `Điểm lấy cách bạn ${formatKm(near.distance_km)} · ${formatDuration(near.duration_min)}`,
        }));
      }
      if (data.dispatch) {
        card.classList.add('offer');
        const slot = el('p', { className: 'countdown', textContent: `Đơn nổ cho bạn · còn ${secondsLeft(order.id)} giây để nhận` });
        slot.dataset.offer = order.id;
        card.prepend(slot);
      }
      return card;
    })
    : [el('li', { className: 'muted', textContent: emptyText() })]));
}

function render(board) {
  const before = data?.active || [];
  const offered = new Set(data?.available.map((o) => o.id));
  data = board;
  $('online').checked = board.online;
  if (board.dispatch && board.available.some((o) => !offered.has(o.id))) toast('Có đơn mới nổ cho bạn!', 'ok');
  const { active, available, history, completed_count: count, earned_vnd: earned } = board;

  for (const order of before) {
    if (active.some((o) => o.id === order.id)) continue;
    const ended = history.find((o) => o.id === order.id);
    if (ended) toast(ended.status === 'completed' ? `Hoàn thành đơn #${order.id}` : `Đơn #${order.id} giao không thành công`, 'ok');
    else toast(`Đơn #${order.id} không còn là của bạn.`);
  }

  renderTrip();
  updateLocation();
  showVehicle();
  renderAvailable();
  loadNearby();

  // Chỉ tính lại tuyến khi các đơn đang nhận thay đổi, không phải mỗi lần hỏi server
  const key = keyOf(board);
  if (key !== planKey) {
    planKey = key;
    if (active.length) loadPlan();
    else {
      planTicket++;
      plan = null;
      drawPlan();
    }
  } else if (previewId !== null && ![...active, ...available].some((o) => o.id === previewId)) {
    drawPlan();
  }

  const { rating, rating_count: ratings, reviews } = board;
  $('earnings').replaceChildren(
    el('small', { textContent: `Tổng cước ${count} đơn đã hoàn thành` }),
    el('strong', { textContent: formatVnd(earned) }),
    el('div', { textContent: ratings ? `★ ${rating} / 5 từ ${ratings} đánh giá` : 'Chưa có đánh giá nào' }));
  $('review-list').replaceChildren(...reviews.map((review) => el('li', {},
    el('span', { className: 'stars', textContent: stars(review.stars) }),
    el('span', { className: 'muted', textContent: ` Đơn #${review.order_id}` }),
    review.comment && el('div', { textContent: review.comment }))));
  $('history-list').replaceChildren(...history.map((order) => orderCard(order, button('Xem tuyến', () => preview(order)))));
}

// Giây còn lại đổi liên tục: tách ra để màn hình chỉ vẽ lại khi dữ liệu thật sự đổi
async function loadBoard() {
  const board = await api('/api/driver/orders');
  deadlines = new Map(Object.entries(board.offers).map(([id, seconds]) => [Number(id), Date.now() + seconds * 1000]));
  board.offers = Object.keys(board.offers);
  return board;
}

$('online').addEventListener('change', (event) => act('/api/driver/online', { online: event.target.checked }));

const watcher = poll(
  loadBoard,
  render,
  (error) => toast(error.message, 'error'),
  2000,
);

document.querySelectorAll('[data-mode]').forEach((modeButton) => {
  modeButton.addEventListener('click', () => {
    mode = modeButton.dataset.mode;
    document.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('on', b === modeButton));
    planKey = keyOf(data);
    loadPlan();
  });
});

document.querySelectorAll('[data-driver-tab]').forEach((tabButton) => {
  tabButton.addEventListener('click', () => {
    const tab = tabButton.dataset.driverTab;
    document.querySelectorAll('[data-driver-tab]').forEach((b) => b.classList.toggle('on', b === tabButton));
    $('work-panel').hidden = tab !== 'work';
    $('history-panel').hidden = tab !== 'history';
  });
});

watcher.start();
