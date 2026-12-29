// Küçük geliştirmeler. JavaScript kapalıyken formlar ve bağlantılar yine çalışır.
import { api } from "./util.js";

const root = document.documentElement;
root.classList.remove("no-js");
root.classList.add("js");

// Hata özetine odaklan.
// Adres çubuğunda #bağlantı varsa tarayıcı odağı oraya taşır, bu yüzden yükleme bitince yeniden odaklanılır.
const summary = document.querySelector("[data-error-summary]");
if (summary) {
  summary.focus();
  window.addEventListener("load", () => setTimeout(() => summary.focus(), 0));
}

// Çevrimdışı bandı. Çevrimdışıyken hiçbir form gönderilmiş gibi gösterilmez.
const offline = document.getElementById("offline");
function syncOnline() {
  if (offline) offline.hidden = navigator.onLine;
}
window.addEventListener("online", syncOnline);
window.addEventListener("offline", syncOnline);
syncOnline();

document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || event.defaultPrevented) return;
  if (!navigator.onLine && form.method.toLowerCase() === "post") {
    event.preventDefault();
    if (offline) {
      offline.hidden = false;
      offline.textContent = "Çevrimdışısın. Form gönderilmedi. Bağlantı gelince tekrar dene.";
    }
    return;
  }
  if (form.method.toLowerCase() === "post" && !form.hasAttribute("data-download")) {
    // Çift gönderimi önle. Geri dönüldüğünde düğme yeniden açılır.
    setTimeout(() => {
      form.querySelectorAll("button:not([type=button])").forEach((button) => {
        button.setAttribute("aria-busy", "true");
        button.disabled = true;
      });
    }, 0);
  }
});
window.addEventListener("pageshow", () => {
  document.querySelectorAll("button[aria-busy=true]").forEach((button) => {
    button.removeAttribute("aria-busy");
    button.disabled = false;
  });
});

// Sıralama seçilince formu gönder.
document.querySelectorAll("[data-autosubmit]").forEach((select) => {
  select.addEventListener("change", () => select.form.submit());
});

// Geri bağlantısı: aynı siteden gelindiyse tarayıcı geçmişini kullan, liste konumu korunur.
document.querySelectorAll("[data-back]").forEach((link) => {
  link.addEventListener("click", (event) => {
    if (document.referrer && new URL(document.referrer).origin === location.origin && history.length > 1) {
      event.preventDefault();
      history.back();
    }
  });
});

// Paylaş: önce sistem paylaşımı, yoksa bağlantıyı kopyala.
document.querySelectorAll("[data-share]").forEach((button) => {
  const status = document.querySelector("[data-share-status]");
  button.addEventListener("click", async () => {
    const url = button.dataset.share;
    try {
      if (navigator.share) {
        await navigator.share({ title: button.dataset.shareTitle, url });
        return;
      }
      await navigator.clipboard.writeText(url);
      if (status) status.textContent = "Bağlantı kopyalandı";
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (status) status.textContent = "Bağlantı kopyalanamadı. Adres: " + url;
    }
  });
});

// Favori: sayfayı yenilemeden aç kapa. Hata olursa normal form gönderimine düş.
document.querySelectorAll("form[data-fav]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    const input = form.querySelector("input[name=enabled]");
    const enable = input.value === "true";
    try {
      const result = await api(form.action, { method: "POST", body: { enabled: enable } });
      const on = result.data.enabled;
      input.value = on ? "false" : "true";
      button.setAttribute("aria-pressed", String(on));
      const label = button.getAttribute("aria-label") || "";
      button.setAttribute("aria-label", label.replace(/^[^:]+/, on ? "Favorilerden çıkar" : "Favorilere ekle"));
      button.querySelector("span").textContent = on ? "♥" : "♡";
    } catch (error) {
      form.removeAttribute("data-fav");
      HTMLFormElement.prototype.submit.call(form);
    }
  });
});

// Galeri: küçük resme basınca ana fotoğrafı değiştir.
const main = document.querySelector("[data-gallery-main]");
if (main) {
  document.querySelectorAll("[data-gallery-thumb]").forEach((thumb) => {
    thumb.addEventListener("click", (event) => {
      event.preventDefault();
      main.href = thumb.href;
      const image = main.querySelector("img");
      image.src = thumb.href;
      image.alt = thumb.querySelector("img").alt;
      document.querySelectorAll("[data-gallery-thumb]").forEach((other) => other.removeAttribute("aria-current"));
      thumb.setAttribute("aria-current", "true");
    });
  });
}

// Filtre çekmecesi: odağı içinde tutar, Escape kapatır ve odağı geri verir.
const drawer = document.querySelector("[data-drawer]");
if (drawer) {
  let opener = null;
  const focusable = () => [...drawer.querySelectorAll("a[href], button, input:not([type=hidden]), select, textarea")].filter((el) => !el.disabled && el.offsetParent !== null);
  const close = () => {
    drawer.classList.remove("is-open");
    drawer.removeAttribute("role");
    drawer.removeAttribute("aria-modal");
    document.removeEventListener("keydown", onKey);
    if (opener) {
      opener.setAttribute("aria-expanded", "false");
      opener.focus();
    }
  };
  function onKey(event) {
    if (event.key === "Escape") {
      close();
      return;
    }
    if (event.key !== "Tab") return;
    const items = focusable();
    if (!items.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
  document.querySelectorAll("[data-drawer-open]").forEach((button) => {
    button.addEventListener("click", () => {
      opener = button;
      button.setAttribute("aria-expanded", "true");
      drawer.classList.add("is-open");
      drawer.setAttribute("role", "dialog");
      drawer.setAttribute("aria-modal", "true");
      document.addEventListener("keydown", onKey);
      const items = focusable();
      if (items.length) items[0].focus();
    });
  });
  drawer.querySelectorAll("[data-drawer-close]").forEach((button) => button.addEventListener("click", close));
}

// Filtre formu: il değişince ilçe ve mesafe, tür değişince ırk temizlenir. Düğmede sonuç sayısı gösterilir.
const filterForm = document.querySelector("[data-filter-form]");
if (filterForm) {
  const button = filterForm.querySelector("[data-count-button]");
  const noun = button.textContent.includes("Talep") ? "talebi" : "ilanı";
  let timer = null;
  const refreshCount = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const params = new URLSearchParams(new FormData(filterForm));
      try {
        const page = await fetch(filterForm.dataset.countUrl + "?" + params.toString() + "&say=1", { headers: { "X-Requested-With": "fetch" } });
        const html = await page.text();
        const match = html.match(/id="sonuc-baslik">\s*(\d+)/);
        if (match) button.textContent = `${match[1]} ${noun} göster`;
      } catch (error) {
        /* sayı alınamazsa düğme metni değişmez */
      }
    }, 400);
  };
  filterForm.querySelectorAll("[data-clears]").forEach((select) => {
    select.addEventListener("change", async () => {
      select.dataset.clears.split(" ").forEach((name) => {
        const target = filterForm.elements[name];
        if (!target) return;
        target.value = "";
        if (name === "breed" || name === "district") [...target.options].slice(1).forEach((option) => option.remove());
      });
      if (select.name === "province" && select.value) {
        try {
          const result = await api("/api/ilceler/?province=" + encodeURIComponent(select.value));
          const target = filterForm.elements.district;
          result.data.forEach((row) => target.add(new Option(row.name, row.id)));
        } catch (error) {
          /* ilçeler yüklenemezse form yine gönderilebilir */
        }
      }
      if (select.name === "species") {
        filterForm.requestSubmit ? filterForm.requestSubmit() : filterForm.submit();
        return;
      }
      refreshCount();
    });
  });
  filterForm.addEventListener("change", refreshCount);
}

// Sayfaya özel modüller.
if (document.querySelector("[data-animal-form], [data-price-form], [data-upload-form], [data-use-suggestion]")) import("./wizard.js");
if (document.querySelector("[data-chat]")) import("./chat.js");
