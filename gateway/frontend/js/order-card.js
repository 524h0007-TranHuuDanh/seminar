// Thẻ một đơn hàng, dùng chung cho khách, tài xế và admin.
import { el, formatDuration, formatKm, formatVnd } from './api.js';
import { icon } from './icons.js';

export function statusText(order) {
  const drops = order.stops.length - 1;
  return {
    pending: 'Chờ tài xế',
    accepted: 'Đã có tài xế, chờ lấy hàng',
    delivering: `Đang giao (${order.delivered}/${drops})`,
    completed: order.failed.length ? `Hoàn thành ${order.delivered}/${drops} điểm` : 'Hoàn thành',
    failed: 'Giao không thành công',
    cancelled: 'Đã huỷ',
  }[order.status];
}

export const button = (textContent, onclick, className = 'secondary') =>
  el('button', { type: 'button', className, textContent, onclick });

export const stars = (value) => '★'.repeat(Math.round(value)) + '☆'.repeat(5 - Math.round(value));

const time = (iso) => new Date(iso).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });
const openTimelines = new Set(); // giữ nguyên mở/đóng khi danh sách được vẽ lại

function stopRow(order, stop, i) {
  const failure = order.failed.find((f) => f.stop === i);
  const picked = i === 0 && ['delivering', 'completed', 'failed'].includes(order.status);
  const done = picked || order.done.includes(i);
  // Xong: tick xanh. Không giao được: dấu X đỏ kèm lý do. Chưa làm: chữ A hoặc số thứ tự.
  let badge;
  if (done) badge = el('span', { className: 'badge tick', title: i === 0 ? 'Đã lấy hàng' : 'Đã giao' }, icon('check'));
  else if (failure) badge = el('span', { className: 'badge cross', title: 'Không giao được' }, icon('close'));
  else badge = el('span', { className: `badge ${i === 0 ? 'pickup' : 'drop'}`, textContent: i === 0 ? 'A' : String(i) });
  return el('li', {},
    badge,
    el('div', {},
      el('div', { textContent: stop.address }),
      el('small', { className: 'muted', textContent: [stop.contact_name, stop.phone, stop.note].filter(Boolean).join(' · ') }),
      failure && el('small', { className: 'error block', textContent: `Không giao được: ${failure.reason}` })));
}

function timeline(order) {
  if (!order.events.length) return null;
  const last = order.events[order.events.length - 1];
  const box = el('details', { className: 'timeline', open: openTimelines.has(order.id) },
    el('summary', { textContent: `${time(last.at)} · ${last.message}` }),
    el('ol', {}, ...order.events.map((event) => el('li', {},
      el('small', { className: 'muted', textContent: time(event.at) }),
      el('span', { textContent: event.message })))));
  box.addEventListener('toggle', () => {
    if (box.open) openTimelines.add(order.id);
    else openTimelines.delete(order.id);
  });
  return box;
}

export function orderCard(order, ...actions) {
  const { driver } = order;
  const rating = driver?.rating_count ? ` · ★ ${driver.rating} (${driver.rating_count})` : '';
  return el('li', { className: 'order' },
    el('div', { className: 'order-head' },
      el('strong', { textContent: `Đơn #${order.id}` }),
      el('span', { className: `status ${order.status}`, textContent: statusText(order) })),
    el('p', { className: 'muted', textContent: `${new Date(order.created_at).toLocaleString('vi-VN')} · ${order.vehicle_name}` }),
    driver && el('p', { textContent: `Tài xế: ${driver.full_name} · ${driver.phone}${rating}` }),
    driver && (driver.plate || driver.vehicle_model) && el('p', {},
      driver.plate && el('span', { className: 'plate', textContent: driver.plate }),
      el('span', { className: 'muted', textContent: ` ${driver.vehicle_model}` })),
    el('ol', { className: 'order-stops' }, ...order.stops.map((stop, i) => stopRow(order, stop, i))),
    el('div', { className: 'order-foot' },
      el('strong', { textContent: formatVnd(order.fee_vnd - order.discount_vnd) }),
      el('span', { className: 'muted', textContent: `${formatKm(order.distance_km)} · ${formatDuration(order.duration_min)}` })),
    order.discount_vnd > 0 && el('p', {
      className: 'saved',
      textContent: `Voucher ${order.voucher_code}: giảm ${formatVnd(order.discount_vnd)} (cước ${formatVnd(order.fee_vnd)})`,
    }),
    order.rating && el('p', { className: 'rated' },
      el('span', { className: 'stars', textContent: stars(order.rating) }),
      order.rating_comment && el('span', { textContent: ` ${order.rating_comment}` })),
    timeline(order),
    el('div', { className: 'order-actions' }, ...actions));
}

// Hỏi server định kỳ khi tab trình duyệt đang mở; chỉ vẽ lại khi dữ liệu đổi
export function poll(load, render, onError, ms = 5000) {
  let last = '';
  let ticket = 0;
  async function refresh() {
    const mine = ++ticket;
    try {
      const data = await load();
      const json = JSON.stringify(data);
      if (mine !== ticket || json === last) return;
      last = json;
      render(data);
    } catch (error) {
      if (mine !== ticket) return;
      last = '';
      onError(error);
    }
  }
  let timer;
  return {
    refresh,
    reset() { last = ''; },
    start() {
      clearInterval(timer);
      timer = setInterval(() => { if (!document.hidden) refresh(); }, ms);
      return refresh();
    },
    stop() { clearInterval(timer); },
  };
}
