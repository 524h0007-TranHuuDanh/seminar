// Bản đồ nền MapLibre, ghim các điểm và đường đi. Được import sau khi đăng nhập.
import { api } from './api.js';
import { icon } from './icons.js';

const HCMC_CENTER = [106.7009, 10.7769];
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

export const map = new maplibregl.Map({
  container: 'map',
  // Nền tạm trong lúc chờ lấy style thật từ server
  style: {
    version: 8,
    name: 'placeholder',
    sources: {},
    layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#e4e8ec' } }],
  },
  center: HCMC_CENTER,
  zoom: 12,
  attributionControl: false,
  // Goong dựng tile chậm: tile nào đã tải thì giữ lại càng lâu càng tốt
  maxTileCacheZoomLevels: 12,
  refreshExpiredTiles: false,
  fadeDuration: 0,
});
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');

// Tile về chậm thì báo bản đồ đang tải. Chờ 250 ms mới hiện để khỏi nhấp nháy.
const mapLoading = document.getElementById('map-loading');
let mapLoadingTimer = null;
map.on('dataloading', () => {
  if (mapLoadingTimer || !mapLoading.hidden) return;
  mapLoadingTimer = setTimeout(() => {
    mapLoadingTimer = null;
    if (!map.areTilesLoaded()) mapLoading.hidden = false;
  }, 250);
});
map.on('idle', () => {
  clearTimeout(mapLoadingTimer);
  mapLoadingTimer = null;
  mapLoading.hidden = true;
});

// Đoán trước thao tác kế tiếp: bản đồ đứng yên thì tải sẵn vào cache trình duyệt (Goong cho
// giữ 5 phút) những tile mà lần zoom vào / zoom ra sẽ cần. Tới lúc zoom, MapLibre lấy tile
// từ cache thay vì chờ Goong dựng (~0,7 s/tile, không qua CDN cache).
// Đổi giá: thêm ~30 lượt tải tile mỗi lần bản đồ dừng ở chỗ mới. Đặt false để tắt.
const PREFETCH = true;
// Đo thật trên Chrome: 24 tile song song vẫn về trong ~0,5 s, Goong không chậm đi khi hỏi dồn
const PREFETCH_PARALLEL = 6;
const PREFETCH_TTL_MS = 270_000; // ngắn hơn max-age=300 của Goong, tile hết hạn thì tải lại
const prefetchedAt = new Map(); // url -> lúc tải xong
let basemapSources = []; // id các nguồn vector của style Goong, có sau khi style nạp xong
let prefetchAbort = null;

// Ô tile mức z phủ khung đang xem sau khi thu/phóng quanh tâm theo `scale`
// (0,5 = zoom vào một mức, 2 = zoom ra một mức), ô gần tâm đứng trước.
function tilesAround(z, scale) {
  const toX = (lng) => ((lng + 180) / 360) * 2 ** z;
  const toY = (lat) => ((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * 2 ** z;
  const bounds = map.getBounds();
  const center = map.getCenter();
  const cx = toX(center.lng);
  const cy = toY(center.lat);
  const halfW = ((toX(bounds.getEast()) - toX(bounds.getWest())) / 2) * scale;
  const halfH = ((toY(bounds.getSouth()) - toY(bounds.getNorth())) / 2) * scale;
  const last = 2 ** z - 1;
  const tiles = [];
  for (let x = Math.max(0, Math.floor(cx - halfW)); x <= Math.min(last, Math.floor(cx + halfW)); x++) {
    for (let y = Math.max(0, Math.floor(cy - halfH)); y <= Math.min(last, Math.floor(cy + halfH)); y++) {
      tiles.push({ z, x, y, d: Math.hypot(x + 0.5 - cx, y + 0.5 - cy) });
    }
  }
  return tiles.sort((a, b) => a.d - b.d);
}

function prefetchQueue() {
  const z = Math.floor(map.getZoom()); // tile vector 512px: mức tile = phần nguyên của zoom
  // Zoom vào giữa khung trước (nút +, nhấp đúp), rồi zoom ra, cuối cùng là phần mép của mức
  // kế tiếp — cuộn chuột thì zoom quanh con trỏ chứ không quanh tâm.
  const wanted = [...tilesAround(z + 1, 0.5), ...tilesAround(z - 1, 2), ...tilesAround(z + 1, 1)];
  const now = performance.now();
  for (const [url, at] of prefetchedAt) {
    if (now - at > PREFETCH_TTL_MS) prefetchedAt.delete(url);
  }
  const queue = new Set();
  for (const id of basemapSources) {
    const source = map.getSource(id);
    if (!source || !source.tiles) continue;
    for (const tile of wanted) {
      // Ngoài khoảng zoom của nguồn thì MapLibre phóng to tile sẵn có, không tải gì thêm
      if (tile.z < source.minzoom || tile.z > source.maxzoom) continue;
      const url = source.tiles[0].replace('{z}', tile.z).replace('{x}', tile.x).replace('{y}', tile.y);
      if (!prefetchedAt.has(url)) queue.add(url);
    }
  }
  return [...queue];
}

async function prefetch() {
  if (prefetchAbort) return; // khung này đang được tải trước rồi
  const queue = prefetchQueue();
  if (!queue.length) return; // vẽ tuyến cũng bắn 'idle': khung cũ thì không có gì để tải
  const controller = new AbortController();
  prefetchAbort = controller;
  const { signal } = controller;
  const worker = async () => {
    while (queue.length && !signal.aborted) {
      const url = queue.shift();
      try {
        const response = await fetch(url, { signal, priority: 'low' });
        await response.arrayBuffer(); // đọc hết body thì tile mới nằm trọn trong cache
        if (response.ok) prefetchedAt.set(url, performance.now());
      } catch {
        return; // bị huỷ vì người dùng kéo/zoom, hoặc lỗi mạng: bỏ qua, chỉ là tải trước
      }
    }
  };
  await Promise.all(Array.from({ length: PREFETCH_PARALLEL }, worker));
  if (prefetchAbort === controller) prefetchAbort = null;
}

map.on('idle', () => {
  if (PREFETCH && basemapSources.length) prefetch();
});
// Người dùng bắt đầu kéo/zoom: nhường đường truyền cho tile họ đang cần thật
map.on('movestart', () => {
  if (prefetchAbort) prefetchAbort.abort();
  prefetchAbort = null;
});

// Font của nhãn cũng làm chi tiết hiện chậm: MapLibre chỉ tải một dải ký tự khi nhãn đầu tiên
// cần nó, và cả tile phải chờ dải đó (~270 ms). Đo một phiên đi 12 khu vực × 4 mức zoom: ngoài
// các dải nạp lúc mở trang, nhãn còn cần thêm các dải dưới đây (Latin mở rộng, Cyrillic, Thái,
// ký hiệu, emoji, ký tự toàn độ rộng). Nạp sẵn một lần, giữ trong bộ nhớ suốt phiên.
const GLYPH_WARMUP = {
  'Roboto Regular': [0x0200, 0x0300, 0x0400, 0x0e00, 0x2100, 0x3000, 0xd800, 0xdc00, 0xdd00, 0xff00],
  'Roboto Medium': [0x0300],
};

function warmGlyphs(style) {
  const used = new Set(style.layers.map((layer) => layer.layout && layer.layout['text-font'])
    .filter((font) => Array.isArray(font) && font.every((name) => typeof name === 'string'))
    .map((font) => font.join(',')));
  const wanted = Object.fromEntries(Object.entries(GLYPH_WARMUP).filter(([stack]) => used.has(stack)));
  // glyphManager là phần nội bộ của MapLibre, có ở bản 4.7.1 chép trong vendor/. Đổi bản khác
  // mà không còn thì bỏ qua, chỉ mất phần nạp sẵn.
  const manager = map.style && map.style.glyphManager;
  if (manager && typeof manager.getGlyphs === 'function') {
    Promise.resolve(manager.getGlyphs(wanted)).catch(() => {});
  }
}

/* ---------------- Style nền ---------------- */

// 'route': chặng đang đi (xanh đậm). 'route-next': phần sẽ đi sau đó (xanh nhạt)
const ROUTE_SOURCE = 'route';
const NEXT_SOURCE = 'route-next';
let routeCoords = null;
let nextCoords = null;
let waitingForBasemap = true;
let basemapProvider = 'goong';

function showMapError(message) {
  const box = document.getElementById('map-error');
  box.textContent = message;
  box.hidden = false;
}

api('/api/map/config')
  .then((config) => {
    basemapProvider = config.provider || basemapProvider;
    map.addControl(new maplibregl.AttributionControl({ compact: false, customAttribution: config.attribution }));
    map.setStyle(config.style || config.style_url, { diff: false });
  })
  .catch((error) => showMapError(`Không tải được bản đồ nền: ${error.message}`));

map.on('error', (event) => {
  if (!waitingForBasemap) return; // lỗi lẻ của một tile sau khi bản đồ đã lên, bỏ qua
  const status = event.error && event.error.status;
  if (status === 401 || status === 403) {
    showMapError(`Máy chủ bản đồ từ chối key bản đồ nền (HTTP ${status}). Kiểm tra key trong .env và phần `
      + `khoá URL của nó có địa chỉ ${location.origin}/*.`);
  } else if (status) {
    showMapError(`Máy chủ bản đồ ${basemapProvider === 'google' ? 'Google' : 'Goong'} trả về HTTP ${status}.`);
  }
});

function lineData(coords) {
  if (!coords || coords.length < 2) return { type: 'FeatureCollection', features: [] };
  return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: coords } };
}

// Chạy lại mỗi lần style nạp xong, vì đổi style là mất hết layer tự thêm
map.on('style.load', () => {
  const style = map.getStyle();
  if (style.name !== 'placeholder') {
    waitingForBasemap = false;
    basemapSources = Object.keys(style.sources).filter((id) => style.sources[id].type === 'vector');
    map.once('idle', () => warmGlyphs(style));
  }
  if (map.getSource(ROUTE_SOURCE)) return;
  const layout = { 'line-join': 'round', 'line-cap': 'round' };
  // Thêm đường nhạt trước để đường đậm nằm đè lên trên
  map.addSource(NEXT_SOURCE, { type: 'geojson', data: lineData(nextCoords) });
  map.addLayer({
    id: 'route-next-casing', type: 'line', source: NEXT_SOURCE, layout,
    paint: { 'line-color': '#ffffff', 'line-width': 9, 'line-opacity': 0.9 },
  });
  map.addLayer({
    id: 'route-next-line', type: 'line', source: NEXT_SOURCE, layout,
    paint: { 'line-color': '#93b4f8', 'line-width': 5 },
  });
  map.addSource(ROUTE_SOURCE, { type: 'geojson', data: lineData(routeCoords) });
  map.addLayer({
    id: 'route-casing', type: 'line', source: ROUTE_SOURCE, layout,
    paint: { 'line-color': '#ffffff', 'line-width': 10, 'line-opacity': 0.95 },
  });
  map.addLayer({
    id: 'route-line', type: 'line', source: ROUTE_SOURCE, layout,
    paint: { 'line-color': '#1542c0', 'line-width': 6 },
  });
});

/* ---------------- Ghim và đường đi ---------------- */

let markers = [];

// pins: [{lat, lng, label, kind: 'pickup' | 'drop', title, onMove?(lat, lng)}]
export function setPins(pins) {
  markers.forEach((marker) => marker.remove());
  markers = pins.map((pin) => {
    // MapLibre đặt vị trí bằng `transform` của phần tử ngoài, nên phần xoay nằm ở phần tử trong
    const element = document.createElement('div');
    element.className = 'pin-wrap';
    element.title = pin.title;
    const body = document.createElement('div');
    body.className = `pin pin-${pin.kind}`;
    const label = document.createElement('span');
    label.textContent = pin.label;
    body.append(label);
    element.append(body);
    // Bấm vào ghim không được tính là bấm lên bản đồ
    element.addEventListener('click', (event) => event.stopPropagation());
    const marker = new maplibregl.Marker({ element, anchor: 'bottom', draggable: Boolean(pin.onMove) })
      .setLngLat([pin.lng, pin.lat])
      .addTo(map);
    if (pin.onMove) {
      marker.on('dragend', () => {
        const { lat, lng } = marker.getLngLat();
        pin.onMove(lat, lng);
      });
    }
    return marker;
  });
}

const toLngLat = (path) => (path ? path.map(([lat, lng]) => [lng, lat]) : null);

// path: đường đậm; next: đường nhạt. Bỏ trống là xoá đường đó.
export function setRoute(path, next = null) {
  routeCoords = toLngLat(path);
  nextCoords = toLngLat(next);
  map.getSource(ROUTE_SOURCE)?.setData(lineData(routeCoords));
  map.getSource(NEXT_SOURCE)?.setData(lineData(nextCoords));
}

/* ---------------- Xe đang chạy ---------------- */

const vehicles = new Map(); // id -> { marker, from, to, since }
const MOVE_MS = 1000; // bằng nhịp hỏi vị trí: xe trượt đều giữa hai lần hỏi
let animating = false;

function animate() {
  const now = performance.now();
  let moving = false;
  for (const car of vehicles.values()) {
    const t = reducedMotion ? 1 : Math.min(1, (now - car.since) / MOVE_MS);
    car.marker.setLngLat([car.from[0] + (car.to[0] - car.from[0]) * t, car.from[1] + (car.to[1] - car.from[1]) * t]);
    if (t < 1) moving = true;
  }
  animating = moving;
  if (moving) requestAnimationFrame(animate);
}

// list: [{id, lat, lng, title, kind?: 'idle' | 'off'}] — thay toàn bộ các xe đang hiện
export function moveVehicles(list) {
  const ids = new Set(list.map((item) => item.id));
  for (const [id, car] of vehicles) {
    if (!ids.has(id)) {
      car.marker.remove();
      vehicles.delete(id);
    }
  }
  for (const item of list) {
    const to = [item.lng, item.lat];
    let car = vehicles.get(item.id);
    if (!car) {
      const element = document.createElement('div');
      element.className = 'vehicle-marker';
      element.append(icon('scooter'));
      element.addEventListener('click', (event) => event.stopPropagation());
      car = { marker: new maplibregl.Marker({ element }).setLngLat(to).addTo(map), from: to, to, since: 0 };
      vehicles.set(item.id, car);
    }
    car.from = car.marker.getLngLat().toArray();
    car.to = to;
    car.since = performance.now();
    car.marker.getElement().title = item.title || '';
    car.marker.getElement().classList.toggle('idle', item.kind === 'idle');
    car.marker.getElement().classList.toggle('off', item.kind === 'off');
  }
  if (!animating && vehicles.size) {
    animating = true;
    requestAnimationFrame(animate);
  }
}

// Đưa camera về đúng những gì đang có
export function fit() {
  const lines = [...(routeCoords || []), ...(nextCoords || [])];
  const shown = lines.length ? lines : markers.map((m) => m.getLngLat().toArray());
  const coords = shown.length ? [...shown, ...[...vehicles.values()].map((car) => car.to)] : shown;
  if (!coords.length) return;
  const duration = reducedMotion ? 0 : 600;
  if (coords.length === 1) {
    map.easeTo({ center: coords[0], zoom: Math.max(map.getZoom(), 15), duration });
    return;
  }
  const bounds = coords.reduce((box, c) => box.extend(c), new maplibregl.LngLatBounds(coords[0], coords[0]));
  const { clientWidth: w, clientHeight: h } = map.getContainer();
  const side = Math.min(60, w / 8, h / 8);
  map.fitBounds(bounds, { padding: { top: side + 30, bottom: side, left: side, right: side }, maxZoom: 16, duration });
}

// Ghim và đường đi của một đơn đã đặt. `wanted()` trả false khi người dùng đã chuyển sang thứ khác.
export async function showTrip(order, wanted) {
  setPins(order.stops.map((stop, i) => ({
    lat: stop.lat,
    lng: stop.lng,
    title: stop.address,
    label: i === 0 ? 'A' : String(i),
    kind: i === 0 ? 'pickup' : 'drop',
  })));
  setRoute(null);
  fit();
  const points = order.stops.map(({ lat, lng }) => ({ lat, lng }));
  const { path } = await api('/api/route', { body: { stops: points, vehicle: order.vehicle } });
  if (!wanted()) return;
  setRoute(path);
  fit();
}
