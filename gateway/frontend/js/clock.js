// Đồng hồ giả lập trên thanh trên cùng. Hỏi server 2 giây một lần, ở giữa tự đếm tiếp.
import { api } from './api.js';

let state = null; // { sim_time, speed, auto, at }
const listeners = [];
const box = document.getElementById('clock');
const text = document.getElementById('clock-text');
const format = new Intl.DateTimeFormat('vi-VN', {
  hour: '2-digit', minute: '2-digit', second: '2-digit', day: '2-digit', month: '2-digit',
  timeZone: 'Asia/Ho_Chi_Minh',
});

function paint() {
  if (!state) return;
  const now = new Date(state.sim_time).getTime() + (performance.now() - state.at) * state.speed;
  text.textContent = `${format.format(now)} · ${state.speed ? `x${state.speed}` : 'tạm dừng'}`;
}

export function applyClock(clock) {
  state = { ...clock, at: performance.now() };
  box.hidden = false;
  paint();
  listeners.forEach((listener) => listener(clock));
}

export function onClock(listener) {
  listeners.push(listener);
  if (state) listener(state);
}

const refresh = () => api('/api/tracking/clock').then(applyClock).catch(() => {});
setInterval(() => { if (!document.hidden) refresh(); }, 2000);
setInterval(paint, 250);
refresh();
