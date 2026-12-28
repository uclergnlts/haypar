// Sohbet: metin başarıdan önce silinmez, görünür sekmede 10 saniyede bir yeni mesaj alınır.
import { api } from "./util.js";

const list = document.querySelector("[data-chat]");
const form = document.querySelector("[data-chat-form]");
const url = list.dataset.url;
let timer = null;

const lastId = () => {
  const items = list.querySelectorAll("li[data-id]");
  return items.length ? items[items.length - 1].dataset.id : null;
};

const stamp = (iso) => new Date(iso).toLocaleString("tr-TR", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Istanbul" });

const build = (message) => {
  const item = document.createElement("li");
  item.className = "msg " + (message.mine ? "msg-mine" : "msg-theirs");
  item.dataset.id = message.id;
  const body = document.createElement("p");
  body.className = "msg-body";
  message.body.split("\n").forEach((line, index) => {
    if (index) body.append(document.createElement("br"));
    body.append(line);
  });
  const meta = document.createElement("p");
  meta.className = "msg-meta";
  const time = document.createElement("time");
  time.dateTime = message.created_at;
  time.textContent = stamp(message.created_at);
  meta.append(time);
  if (!message.mine) {
    const report = document.createElement("a");
    report.href = `/bildir/?message_id=${message.id}&next=${encodeURIComponent(url)}`;
    report.textContent = "Bildir";
    meta.append(" · ", report);
  }
  item.append(body, meta);
  return item;
};

const append = (messages) => {
  let added = false;
  messages.forEach((message) => {
    if (list.querySelector(`li[data-id="${message.id}"]`)) return;
    const empty = list.querySelector("li:not([data-id])");
    if (empty) empty.remove();
    list.append(build(message));
    added = true;
  });
  if (added) list.scrollTop = list.scrollHeight;
  return added;
};

const markRead = async () => {
  const id = lastId();
  if (!id) return;
  try {
    await api(list.dataset.readUrl, { method: "POST", body: { through_id: id } });
  } catch (error) {
    /* okundu bilgisi sonraki denemede gider */
  }
};

const poll = async () => {
  clearTimeout(timer);
  if (document.visibilityState !== "visible") return; // arka planda durdur
  try {
    const after = lastId();
    const result = await api(url + (after ? `?after_id=${after}` : ""));
    if (append(result.data) && result.data.some((message) => !message.mine)) markRead();
    if (result.meta.readonly && form) {
      form.hidden = true;
      const note = document.createElement("p");
      note.className = "notice";
      note.setAttribute("role", "status");
      note.textContent = result.meta.readonly_reason;
      form.before(note);
      return;
    }
  } catch (error) {
    /* ağ hatasında sonraki turda yeniden denenir */
  }
  timer = setTimeout(poll, 10000);
};

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") poll();
  else clearTimeout(timer);
});
list.scrollTop = list.scrollHeight;
timer = setTimeout(poll, 10000);

if (form) {
  const box = form.querySelector("textarea");
  const button = form.querySelector("button");
  const error = form.querySelector("[data-chat-error]");
  const uuidInput = form.elements.client_uuid;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    event.stopImmediatePropagation();
    const text = box.value.trim();
    if (!text) {
      error.hidden = false;
      error.textContent = "Mesaj yaz.";
      box.focus();
      return;
    }
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    error.hidden = true;
    try {
      // Aynı gönderim kimliği yeniden denemede tekrar kullanılır, mesaj çoğalmaz.
      const result = await api(url, { method: "POST", body: { body: text, client_uuid: uuidInput.value } });
      append([result.data]);
      box.value = ""; // yalnız başarıdan sonra temizle
      uuidInput.value = crypto.randomUUID();
    } catch (failure) {
      error.hidden = false;
      error.textContent = failure.message + " Mesajın kutuda duruyor.";
      if (failure.code === "client_uuid_reused") uuidInput.value = crypto.randomUUID();
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
      box.focus();
    }
  });
}

// Daha eski mesajlar.
const older = document.querySelector("[data-chat-older]");
if (older) {
  older.addEventListener("click", async () => {
    const first = list.querySelector("li[data-id]");
    if (!first) return;
    try {
      const result = await api(`${url}?before_id=${first.dataset.id}`);
      result.data.reverse().forEach((message) => list.prepend(build(message)));
      if (result.data.length < 50) older.hidden = true;
    } catch (error) {
      older.textContent = "Yüklenemedi. Tekrar dene";
    }
  });
}
