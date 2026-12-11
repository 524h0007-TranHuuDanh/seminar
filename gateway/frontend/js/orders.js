// Danh sách "Đơn của tôi" của khách: tự cập nhật trạng thái, báo khi có thay đổi, huỷ, đánh giá.
import { api, el, toast } from './api.js';
import { askRating, askReason, open } from './dialog.js';
import { button, orderCard, poll, stars } from './order-card.js';

const CANCEL_REASONS = ['Đặt nhầm địa chỉ', 'Chờ tài xế quá lâu', 'Không còn nhu cầu gửi'];

async function showDriver(order) {
  let card;
  try {
    card = await api(`/api/orders/${order.id}/driver`);
  } catch (error) {
    toast(error.message, 'error');
    return;
  }
  const row = (label, value) => el('div', { className: 'line' },
    el('span', { className: 'muted', textContent: label }), el('span', { textContent: value }));
  open(card.full_name, [
    el('p', { className: 'stars', textContent: card.rating ? `${stars(card.rating)} ${card.rating} (${card.rating_count})` : 'Chưa có đánh giá' }),
    row('Số điện thoại', card.phone),
    row('Biển số', card.plate || 'Chưa cập nhật'),
    row('Xe', [card.vehicle_name, card.vehicle_model, card.vehicle_color].filter(Boolean).join(' · ')),
    row('Đơn đã hoàn thành', String(card.completed)),
    row('Tỉ lệ giao thành công', card.success_rate === null ? 'Chưa có' : `${Math.round(card.success_rate * 100)}%`),
    row('Tham gia từ', new Date(card.joined).toLocaleDateString('vi-VN')),
    ...card.reviews.map((review) => el('p', { className: 'review' },
      el('span', { className: 'stars', textContent: stars(review.stars) }), ` ${review.comment}`)),
  ]);
}

export function initOrders({ onShow, onRebook, onNews }) {
  const list = document.getElementById('order-list');
  let lastEvent = null; // id sự kiện mới nhất đã thấy; null = chưa tải lần nào

  async function send(url, body) {
    try {
      await api(url, { method: 'POST', body });
    } catch (error) {
      toast(error.message, 'error');
    }
    watcher.reset();
    watcher.refresh();
  }

  function card(order) {
    const active = order.status === 'accepted' || order.status === 'delivering';
    return orderCard(order,
      button(active ? 'Theo dõi tài xế' : 'Xem tuyến', () => onShow(order), active ? 'accept' : 'secondary'),
      order.driver && button('Hồ sơ tài xế', () => showDriver(order)),
      button('Đặt lại', () => onRebook(order)),
      (order.status === 'pending' || order.status === 'accepted') && button('Huỷ đơn', async () => {
        const reason = await askReason(`Huỷ đơn #${order.id}?`, CANCEL_REASONS,
          { optional: true, confirmText: 'Huỷ đơn' });
        if (reason !== null) send(`/api/orders/${order.id}/cancel`, { reason });
      }),
      order.status === 'completed' && !order.rating && button('Đánh giá tài xế', async () => {
        const rating = await askRating(order.driver.full_name);
        if (rating) send(`/api/orders/${order.id}/rating`, rating);
      }, 'accept'));
  }

  // Thông báo những gì xảy ra từ lần hỏi trước
  function announce(orders) {
    const events = orders.flatMap((o) => o.events.map((e) => ({ ...e, order: o.id }))).sort((a, b) => a.id - b.id);
    const fresh = lastEvent === null ? [] : events.filter((e) => e.id > lastEvent);
    lastEvent = events.length ? events[events.length - 1].id : 0;
    // Việc khách vừa tự làm thì không cần báo lại
    const news = fresh.filter((e) => !e.message.startsWith('Bạn đã') && !e.message.startsWith('Đã đặt đơn'));
    if (!news.length) return;
    const latest = news[news.length - 1];
    toast(`Đơn #${latest.order}: ${latest.message}`, 'ok');
    onNews();
  }

  const watcher = poll(
    () => api('/api/orders'),
    (orders) => {
      announce(orders);
      list.replaceChildren(...(orders.length
        ? orders.map(card)
        : [el('li', { className: 'muted', textContent: 'Bạn chưa có đơn nào.' })]));
    },
    (error) => list.replaceChildren(el('li', { className: 'error', textContent: error.message })),
    2000,
  );

  return watcher;
}
