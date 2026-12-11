// Icon nét đen vẽ bằng SVG, thay cho emoji (emoji mỗi máy hiện một kiểu).
const ICONS = {
  scooter: '<rect x="2.5" y="5" width="6.5" height="5" rx="1"/>'
    + '<path d="M3 15.5c0-2.8 1.9-4.5 4.5-4.5H11l1.5 6h3.3c.2-3 1.8-4.9 4.2-5.4M13.8 5h2.7l2.3 9.5M8 17h4.5"/>'
    + '<circle cx="5.5" cy="17.5" r="2.5"/><circle cx="18.5" cy="17.5" r="2.5"/>',
  car: '<path d="M3 17v-4.5l2.3-5A2 2 0 0 1 7.1 6.3h9.8a2 2 0 0 1 1.8 1.2l2.3 5V17a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/>'
    + '<path d="M3 12.5h18M6 18v1.8M18 18v1.8M6.5 15.2h1.8M15.7 15.2h1.8"/>',
  truck: '<path d="M2 6.5A1 1 0 0 1 3 5.5h10a1 1 0 0 1 1 1V17H2zM14 9h4.2l3.8 4.2V17h-8"/>'
    + '<circle cx="6.2" cy="17.3" r="2.2" fill="#fff"/><circle cx="17.5" cy="17.3" r="2.2" fill="#fff"/>',
  pin: '<path d="M12 21.5s-6.8-5.9-6.8-11.4a6.8 6.8 0 0 1 13.6 0c0 5.5-6.8 11.4-6.8 11.4z"/>'
    + '<circle cx="12" cy="10" r="2.4"/>',
  close: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
};

// `name` luôn là hằng số trong code, không bao giờ là dữ liệu người dùng
export function icon(name) {
  const box = document.createElement('template');
  box.innerHTML = '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
    + `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;
  return box.content.firstChild;
}
