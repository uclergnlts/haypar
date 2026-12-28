// Ortak yardımcılar: CSRF, JSON isteği, para biçimi.
export function csrf() {
  const match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
  if (match) return decodeURIComponent(match[1]);
  const input = document.querySelector("input[name=csrfmiddlewaretoken]");
  return input ? input.value : "";
}

export async function api(url, { method = "GET", body = null, timeout = 15000 } = {}) {
  if (!navigator.onLine) throw new Error("Çevrimdışısın. Gönderilmedi.");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  const headers = { Accept: "application/json" };
  let payload = body;
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  if (method !== "GET") headers["X-CSRFToken"] = csrf();
  let response;
  try {
    response = await fetch(url, { method, headers, body: payload, signal: controller.signal, credentials: "same-origin" });
  } catch (error) {
    throw new Error(error.name === "AbortError" ? "Sunucu zamanında yanıt vermedi. Tekrar dene." : "Bağlantı kurulamadı. Gönderilmedi, tekrar dene.");
  } finally {
    clearTimeout(timer);
  }
  let data = null;
  try {
    data = await response.json();
  } catch (error) {
    data = null;
  }
  if (!response.ok) {
    const info = (data && data.error) || {};
    const fields = info.fields || {};
    const first = Object.values(fields)[0];
    const failure = new Error((first && first[0]) || info.message || "İşlem tamamlanamadı. Tekrar dene.");
    failure.status = response.status;
    failure.code = info.code;
    throw failure;
  }
  return data;
}

// "288.000,50" -> kuruş. Sunucudaki kuralla aynı, belirsiz girdide null döner.
export function parseTl(text) {
  const raw = String(text || "").trim().replace(/\s*(tl|₺)$/i, "");
  if (!/^[1-9]\d{0,2}(\.\d{3})+(,\d{1,2})?$/.test(raw) && !/^(0|[1-9]\d*)(,\d{1,2})?$/.test(raw)) return null;
  const [whole, frac = ""] = raw.split(",");
  const kurus = Number(whole.replace(/\./g, "")) * 100 + Number((frac + "00").slice(0, 2));
  return kurus > 0 && kurus <= 1e13 ? kurus : null;
}

export function formatKurus(kurus) {
  const lira = Math.floor(kurus / 100);
  const rest = kurus % 100;
  const grouped = String(lira).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return rest ? `${grouped},${String(rest).padStart(2, "0")} TL` : `${grouped} TL`;
}
