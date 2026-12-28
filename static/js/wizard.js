// İlan sihirbazı: tür ve ırk bağı, anlık fiyat önizlemesi, dosya yükleme.
import { api, csrf, formatKurus, parseTl } from "./util.js";

// 1. adım: tür seçilince ırk listesi ve türe özel alanlar.
const animal = document.querySelector("[data-animal-form]");
if (animal) {
  const species = animal.querySelector("[data-species]");
  const breed = animal.querySelector("[data-breed]");
  const sex = animal.elements.sex;
  const unitLabel = animal.querySelector("[data-unit-label]");
  const all = [...breed.options].filter((option) => option.dataset.species);
  all.forEach((option) => {
    option.dataset.label = option.textContent.split(" · ").pop();
  });
  const sync = (keep) => {
    const chosen = species.selectedOptions[0];
    const slug = species.value;
    const current = keep ? breed.value : "";
    all.forEach((option) => option.remove());
    all.filter((option) => option.dataset.species === slug).forEach((option) => {
      option.textContent = option.dataset.label;
      breed.add(option);
    });
    breed.value = [...breed.options].some((option) => option.value === current) ? current : "";
    const group = chosen ? chosen.dataset.group : "";
    if (unitLabel) unitLabel.textContent = chosen && chosen.dataset.unit ? chosen.dataset.unit : "baş ya da adet";
    animal.querySelectorAll("[data-show-group]").forEach((box) => {
      const okGroup = box.dataset.showGroup === group;
      const okSex = !box.dataset.showSex || (sex && sex.value === box.dataset.showSex);
      box.hidden = !(okGroup && okSex);
      if (box.hidden) box.querySelectorAll("input, select").forEach((input) => (input.value = ""));
    });
  };
  species.addEventListener("change", () => sync(false));
  if (sex) sex.addEventListener("change", () => sync(true));
  sync(true);
}

// 2. adım: "288.000 TL toplam · 24.000 TL/baş" anında güncellenir.
const price = document.querySelector("[data-price-form]");
if (price) {
  const qty = Number(price.dataset.qty);
  const unit = price.dataset.unit;
  const preview = price.querySelector("[data-price-preview]");
  const amount = price.elements.amount;
  const render = () => {
    const kurus = parseTl(amount.value);
    if (kurus === null) {
      preview.textContent = amount.value.trim() ? "Tutar anlaşılamadı. 288.000 ya da 288000,50 biçiminde yaz." : "";
      return;
    }
    if (price.dataset.kind === "want") {
      preview.textContent = `En çok ${formatKurus(kurus)}/${unit}`;
      return;
    }
    const modeInput = price.querySelector("input[name=price_mode]:checked");
    const mode = qty === 1 ? "unit" : modeInput ? modeInput.value : "";
    if (!mode) {
      preview.textContent = "";
      return;
    }
    if (qty === 1) {
      preview.textContent = `${formatKurus(kurus)}/${unit}`;
    } else if (mode === "unit") {
      preview.textContent = `${formatKurus(kurus * qty)} toplam · ${formatKurus(kurus)}/${unit}`;
    } else {
      const whole = Math.floor(kurus / qty);
      const rest = kurus % qty;
      const rounded = rest * 2 >= qty ? whole + 1 : whole;
      preview.textContent = `${formatKurus(kurus)} toplam · ${rest ? "≈" : ""}${formatKurus(rounded)}/${unit}`;
    }
  };
  price.addEventListener("input", render);
  price.addEventListener("change", render);
  // Tek tek satışta adet fiyatı zorunlu.
  price.querySelectorAll("input[name=sale_mode]").forEach((radio) => {
    radio.addEventListener("change", () => {
      const total = price.querySelector("input[name=price_mode][value=total]");
      const unitRadio = price.querySelector("input[name=price_mode][value=unit]");
      if (!total) return;
      total.disabled = radio.value === "single" && radio.checked;
      if (total.disabled) unitRadio.checked = true;
      render();
    });
  });
  const single = price.querySelector("input[name=sale_mode][value=single]");
  if (single && single.checked) {
    const total = price.querySelector("input[name=price_mode][value=total]");
    if (total) total.disabled = true;
  }
  render();

  // İl değişince ilçe temizlenir ve yalnız o ilin ilçeleri kalır.
  const province = price.querySelector("[data-province]");
  const district = price.querySelector("[data-district]");
  const options = [...district.options].filter((option) => option.dataset.province);
  options.forEach((option) => {
    option.dataset.label = option.textContent.split(" · ").pop();
  });
  const syncDistricts = (keep) => {
    const current = keep ? district.value : "";
    options.forEach((option) => option.remove());
    options.filter((option) => option.dataset.province === province.value).forEach((option) => {
      option.textContent = option.dataset.label;
      district.add(option);
    });
    district.value = [...district.options].some((option) => option.value === current) ? current : "";
  };
  province.addEventListener("change", () => syncDistricts(false));
  syncDistricts(true);
}

// 3. adım: başlık önerisi.
document.querySelectorAll("[data-use-suggestion]").forEach((button) => {
  button.addEventListener("click", () => {
    const target = document.querySelector(button.dataset.useSuggestion);
    target.value = document.querySelector("[data-suggestion]").textContent.trim();
    target.focus();
  });
});

// 3. adım: dosyalar sırayla yüklenir. Her dosya için ilerleme, kaldır ve tekrar dene.
const uploadForm = document.querySelector("[data-upload-form]");
if (uploadForm) {
  const list = document.querySelector("[data-media-list]");
  const uploads = document.querySelector("[data-upload-list]");
  const input = uploadForm.querySelector("input[type=file]");
  const queue = [];
  let busy = false;
  let poll = null;
  input.multiple = true;
  input.required = false;
  uploadForm.querySelector("button").hidden = true;

  const setVersion = (version) => {
    document.querySelectorAll("input[name=version]").forEach((field) => (field.value = version));
  };
  const version = () => document.querySelector("input[name=version]").value;

  const el = (tag, attrs = {}, text = "") => {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
    if (text) node.textContent = text;
    return node;
  };

  const render = (rows) => {
    list.textContent = "";
    if (!rows.length) {
      list.append(el("li", { class: "muted" }, "Henüz dosya eklenmedi."));
      return;
    }
    rows.forEach((row, index) => {
      const item = el("li", { class: "media-item" });
      const thumb = el("div", { class: "media-thumb" });
      if (row.state === "ready") {
        thumb.append(el("img", { src: row.thumb_url, alt: `${index + 1}. dosya`, width: "120", height: "90" }));
      } else {
        thumb.append(el("span", { class: "card-noimg" }, row.kind === "video" ? "Video" : "Fotoğraf"));
      }
      const info = el("div", { class: "media-info" });
      const kind = row.kind === "video" ? "Video" : "Fotoğraf";
      const title = el("p");
      title.append(el("strong", {}, `${index === 0 && row.kind === "image" ? "Kapak · " : ""}${kind} ${index + 1}`));
      const state = el("p");
      if (row.state === "queued") state.textContent = "İşleniyor…";
      else if (row.state === "failed") state.append(el("span", { class: "field-error" }, `İşlenemedi: ${row.error || "Dosya kabul edilmedi."} Kaldırıp yeniden yükle.`));
      else state.textContent = "Hazır";
      const actions = el("div", { class: "media-actions" });
      const move = (label, aria, direction, disabled) => {
        const button = el("button", { type: "button", class: "btn btn-small", "aria-label": aria }, label);
        button.disabled = disabled;
        button.addEventListener("click", () => {
          const ids = rows.map((r) => r.id);
          const swap = direction === "up" ? index - 1 : index + 1;
          [ids[index], ids[swap]] = [ids[swap], ids[index]];
          edit({ media_ids: ids });
        });
        return button;
      };
      const remove = el("button", { type: "button", class: "btn btn-small btn-danger", "aria-label": `${index + 1}. dosyayı kaldır` }, "Kaldır");
      remove.addEventListener("click", () => edit({ remove_id: row.id }));
      actions.append(move("↑ Öne al", `${index + 1}. dosyayı öne al`, "up", index === 0), move("↓ Sona al", `${index + 1}. dosyayı sona al`, "down", index === rows.length - 1), remove);
      info.append(title, state, actions);
      item.append(thumb, info);
      list.append(item);
    });
  };

  const refresh = async () => {
    try {
      const result = await api(list.dataset.statusUrl);
      setVersion(result.meta.version);
      render(result.data);
      clearTimeout(poll);
      if (result.data.some((row) => row.state === "queued")) poll = setTimeout(refresh, 2000);
    } catch (error) {
      clearTimeout(poll);
      poll = setTimeout(refresh, 5000);
    }
  };

  const edit = async (body) => {
    try {
      const result = await api(list.dataset.editUrl, { method: "POST", body: { ...body, version: Number(version()) } });
      setVersion(result.meta.version);
      render(result.data);
    } catch (error) {
      window.alertMessage(error.message);
      refresh();
    }
  };

  window.alertMessage = (text) => {
    const note = el("li", { class: "upload-item" });
    note.append(el("p", { class: "field-error", role: "alert" }, text));
    uploads.append(note);
    setTimeout(() => note.remove(), 8000);
  };

  const send = (entry) =>
    new Promise((resolve) => {
      const data = new FormData();
      data.append("version", version());
      data.append("file", entry.file);
      const request = new XMLHttpRequest();
      request.open("POST", uploadForm.action);
      request.setRequestHeader("Accept", "application/json");
      request.setRequestHeader("X-CSRFToken", csrf());
      request.timeout = 120000;
      request.upload.addEventListener("progress", (event) => {
        if (event.lengthComputable) {
          entry.bar.value = Math.round((event.loaded / event.total) * 100);
          entry.status.textContent = `Yükleniyor: %${entry.bar.value}`;
        }
      });
      const fail = (text) => {
        entry.status.textContent = "";
        entry.status.append(el("span", { class: "field-error" }, text));
        entry.retry.hidden = false;
        resolve(false);
      };
      request.addEventListener("load", () => {
        let body = null;
        try {
          body = JSON.parse(request.responseText);
        } catch (error) {
          body = null;
        }
        if (request.status === 202 && body) {
          setVersion(body.data.version);
          entry.node.remove();
          resolve(true);
          return;
        }
        const fields = (body && body.error && body.error.fields) || {};
        const first = Object.values(fields)[0];
        fail((first && first[0]) || (body && body.error && body.error.message) || "Yüklenemedi. Tekrar dene.");
      });
      request.addEventListener("error", () => fail("Bağlantı kesildi. Dosya yüklenmedi."));
      request.addEventListener("timeout", () => fail("Yükleme zaman aşımına uğradı."));
      if (!navigator.onLine) {
        fail("Çevrimdışısın. Dosya yüklenmedi.");
        return;
      }
      request.send(data);
    });

  const pump = async () => {
    if (busy) return;
    busy = true;
    while (queue.length) {
      const entry = queue.shift();
      if (entry.cancelled) continue;
      const ok = await send(entry);
      if (ok) await refresh();
    }
    busy = false;
  };

  const add = (file) => {
    const node = el("li", { class: "upload-item" });
    const name = el("p");
    name.append(el("strong", {}, file.name));
    const bar = el("progress", { max: "100", value: "0", "aria-label": `${file.name} yükleme ilerlemesi` });
    const status = el("p", {}, "Sırada");
    const actions = el("div", { class: "media-actions" });
    const retry = el("button", { type: "button", class: "btn btn-small" }, "Tekrar dene");
    const cancel = el("button", { type: "button", class: "btn btn-small btn-danger" }, "Kaldır");
    retry.hidden = true;
    const entry = { file, node, bar, status, retry, cancelled: false };
    retry.addEventListener("click", () => {
      retry.hidden = true;
      bar.value = 0;
      status.textContent = "Sırada";
      queue.push(entry);
      pump();
    });
    cancel.addEventListener("click", () => {
      entry.cancelled = true;
      node.remove();
    });
    actions.append(retry, cancel);
    node.append(name, bar, status, actions);
    uploads.append(node);
    queue.push(entry);
  };

  input.addEventListener("change", () => {
    [...input.files].forEach(add);
    input.value = "";
    pump();
  });
  refresh();
}
