// Hộp thoại hỏi lý do và chấm sao. Trả về null nếu người dùng đóng lại.
import { el } from './api.js';

export function open(title, content, confirmText, read) {
  return new Promise((resolve) => {
    const error = el('p', { className: 'error', hidden: true });
    const cancel = el('button', { type: 'button', className: 'secondary', textContent: 'Đóng' });
    const form = el('form', {},
      el('h2', { textContent: title }),
      ...content,
      error,
      el('div', { className: 'dialog-actions' }, cancel,
        confirmText && el('button', { type: 'submit', className: 'accept', textContent: confirmText })));
    const dialog = el('dialog', {}, form);
    let result = null;
    cancel.onclick = () => dialog.close();
    form.onsubmit = (event) => {
      event.preventDefault();
      const value = read();
      if (value.error) {
        error.textContent = value.error;
        error.hidden = false;
        return;
      }
      result = value.value;
      dialog.close();
    };
    dialog.onclose = () => { dialog.remove(); resolve(result); };
    document.body.append(dialog);
    dialog.showModal();
  });
}

export function askReason(title, presets, { optional = false, confirmText = 'Xác nhận' } = {}) {
  const other = el('textarea', { rows: 2, maxLength: 200, placeholder: 'Lý do khác…' });
  const choices = presets.map((text) => el('label', { className: 'check' },
    el('input', { type: 'radio', name: 'reason', value: text }), text));
  other.oninput = () => choices.forEach((c) => { c.querySelector('input').checked = false; });
  return open(title, [...choices, other], confirmText, () => {
    const picked = choices.map((c) => c.querySelector('input')).find((input) => input.checked);
    const reason = other.value.trim() || picked?.value || '';
    return reason || optional ? { value: reason } : { error: 'Hãy chọn hoặc ghi lý do.' };
  });
}

export function askRating(driverName) {
  let value = 0;
  const comment = el('textarea', { rows: 3, maxLength: 300, placeholder: 'Nhận xét (không bắt buộc)' });
  const buttons = [1, 2, 3, 4, 5].map((n) => el('button', {
    type: 'button', textContent: '☆', ariaLabel: `${n} sao`,
    onclick: () => {
      value = n;
      buttons.forEach((b, i) => { b.textContent = i < n ? '★' : '☆'; });
    },
  }));
  return open(`Đánh giá tài xế ${driverName}`,
    [el('div', { className: 'star-input' }, ...buttons), comment],
    'Gửi đánh giá',
    () => (value ? { value: { stars: value, comment: comment.value } } : { error: 'Hãy chọn số sao.' }));
}
