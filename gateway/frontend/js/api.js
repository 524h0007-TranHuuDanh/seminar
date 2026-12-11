export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function api(url, { body, ...options } = {}) {
  if (body !== undefined) {
    options.method = options.method || 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('Không kết nối được máy chủ.', 0);
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    // Phiên hết hạn giữa chừng: quay về màn hình đăng nhập
    if (response.status === 401 && !url.startsWith('/api/auth/')) location.reload();
    throw new ApiError(problemMessage(data, response.status), response.status);
  }
  return data;
}

// Lỗi của app theo RFC 9457; riêng 422 là của FastAPI với detail dạng mảng
function problemMessage(data, status) {
  if (!data) return `Lỗi HTTP ${status}`;
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail)) {
    const fields = data.detail.map((item) => item.loc[item.loc.length - 1]);
    return `Thông tin chưa hợp lệ: ${[...new Set(fields)].join(', ')}.`;
  }
  return data.title || `Lỗi HTTP ${status}`;
}

// Tạo phần tử DOM; chữ luôn đi qua textContent nên địa chỉ/ghi chú không chèn được HTML
export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export const formatVnd = (amount) => `${new Intl.NumberFormat('vi-VN').format(amount)}đ`;
export const formatKm = (km) => `${new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 1 }).format(km)} km`;

export function formatDuration(minutes) {
  if (minutes < 60) return `${minutes} phút`;
  const rest = minutes % 60;
  return `${Math.floor(minutes / 60)} giờ${rest ? ` ${rest} phút` : ''}`;
}

let toastTimer;
export function toast(message, kind = 'info') {
  const box = document.getElementById('toast');
  box.textContent = message;
  box.className = `toast ${kind}`;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, 4000);
}
