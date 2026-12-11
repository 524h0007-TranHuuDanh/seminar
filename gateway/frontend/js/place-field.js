// Ô nhập địa chỉ có Autocomplete. Chọn một gợi ý -> Place Detail; Enter khi không có gợi ý
// -> Geocoding đúng chữ đã gõ.
import { api, el } from './api.js';

const DEBOUNCE_MS = 300;

export function placeField(input, dropdown, { getCenter, onPick, onClear, onError }) {
  // Một session token cho cả phiên gõ, gửi lại ở Place Detail: nhà cung cấp tính tiền 1 lần
  let sessionToken = null;
  let latest = 0;
  let timer;
  let controller;
  let suggestions = [];
  let active = -1;

  function close() {
    clearTimeout(timer);
    controller?.abort();
    latest++;
    dropdown.hidden = true;
    dropdown.replaceChildren();
    suggestions = [];
    active = -1;
    input.setAttribute('aria-expanded', 'false');
  }

  function show(items) {
    dropdown.replaceChildren(...items);
    dropdown.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  const message = (text) => show([el('li', { className: 'empty', textContent: text })]);

  function highlight(index) {
    active = (index + suggestions.length) % suggestions.length;
    [...dropdown.children].forEach((item, i) => item.classList.toggle('active', i === active));
    dropdown.children[active].scrollIntoView({ block: 'nearest' });
  }

  async function resolve(request) {
    close();
    onClear();
    const ticket = latest;
    try {
      const place = await request;
      if (ticket !== latest) return; // người dùng đã gõ tiếp hoặc chọn trên bản đồ
      input.value = place.formatted_address;
      onPick({ lat: place.lat, lng: place.lng, address: place.formatted_address });
    } catch (error) {
      if (ticket === latest) onError(error.message);
    }
  }

  function choose(suggestion) {
    const params = new URLSearchParams({ place_id: suggestion.place_id, provider: suggestion.provider });
    if (sessionToken) params.set('session', sessionToken);
    sessionToken = null;
    input.value = suggestion.description;
    resolve(api(`/api/places/detail?${params}`));
  }

  async function search(query) {
    controller?.abort();
    controller = new AbortController();
    const ticket = ++latest;
    const center = getCenter();
    sessionToken ??= crypto.randomUUID();
    const params = new URLSearchParams({ q: query, session: sessionToken, lat: center.lat, lng: center.lng });
    try {
      const found = await api(`/api/places/autocomplete?${params}`, { signal: controller.signal });
      // Bỏ kết quả cũ (người dùng đã gõ tiếp), và không bật danh sách khi đã rời ô
      if (ticket !== latest || document.activeElement !== input) return;
      if (!found.length) {
        suggestions = [];
        message('Không có gợi ý. Nhấn Enter để tìm theo chữ đã gõ.');
        return;
      }
      suggestions = found;
      active = -1;
      show(found.map((item) => el('li', {
        textContent: item.description,
        role: 'option',
        // mousedown chạy trước blur của ô nhập
        onmousedown: (event) => { event.preventDefault(); choose(item); },
      })));
    } catch (error) {
      if (ticket !== latest || document.activeElement !== input || error.name === 'AbortError') return;
      suggestions = [];
      message(error.message);
    }
  }

  input.addEventListener('input', () => {
    onClear();
    const query = input.value.trim();
    close();
    if (query) timer = setTimeout(() => search(query), DEBOUNCE_MS);
  });

  input.addEventListener('keydown', (event) => {
    if (event.isComposing) return; // Enter của bộ gõ Telex là chốt chữ, không phải chọn
    if (event.key === 'Escape') {
      close();
    } else if (event.key === 'Enter') {
      event.preventDefault();
      const typed = input.value.trim();
      if (suggestions.length) choose(suggestions[Math.max(active, 0)]);
      else if (typed) {
        sessionToken = null;
        resolve(api(`/api/geocode?${new URLSearchParams({ address: typed })}`));
      }
    } else if (suggestions.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
      event.preventDefault();
      highlight(active + (event.key === 'ArrowDown' ? 1 : -1));
    }
  });

  input.addEventListener('blur', () => {
    // Chỉ đóng danh sách; lượt Place Detail đang chờ vẫn chạy tiếp
    if (!dropdown.hidden || suggestions.length) close();
    else clearTimeout(timer);
  });

  return { cancel: close };
}
