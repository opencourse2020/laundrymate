document.addEventListener("DOMContentLoaded", () => {
  const autoModal = document.querySelector("[data-auto-open-modal]");
  if (autoModal && window.bootstrap) {
    const modalEl = document.getElementById(autoModal.dataset.autoOpenModal);
    if (modalEl) {
      bootstrap.Modal.getOrCreateInstance(modalEl).show();
    }
  }

  const clock = document.querySelector("[data-live-clock]");
  if (clock) {
    const serverNow = new Date(clock.dataset.serverNow || Date.now());
    const loadedAt = Date.now();
    const timeZone = clock.dataset.timeZone || undefined;
    const updateClock = () => {
      const current = new Date(serverNow.getTime() + (Date.now() - loadedAt));
      clock.textContent = new Intl.DateTimeFormat("fr-FR", {
        hour: "2-digit",
        minute: "2-digit",
        timeZone,
      }).format(current);
    };
    updateClock();
    window.setInterval(updateClock, 30000);
  }

  window.setTimeout(() => {
    document.querySelectorAll(".toast-stack .alert").forEach((element) => {
      element.classList.add("fade");
      element.remove();
    });
  }, 6000);

  syncAllColorForms();
  collapseClientForDesktopCart();
  initEditModals();
});

function initEditModals() {
  document.body.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-edit-modal]");
    if (!trigger) return;
    const modal = document.querySelector(trigger.dataset.bsTarget || "");
    if (!modal) return;
    modal.querySelectorAll("[data-edit-field]").forEach((field) => {
      const value = trigger.dataset[field.dataset.editField] ?? "";
      if (field.type === "checkbox") {
        field.checked = value === "1";
      } else {
        field.value = value;
      }
    });
    modal.querySelectorAll('input[type="file"]').forEach((input) => {
      input.value = "";
    });
    const form = modal.querySelector("form");
    if (form && trigger.dataset.editUrl) {
      form.action = trigger.dataset.editUrl;
    }
    const image = modal.querySelector("[data-edit-image]");
    if (image) {
      const source = trigger.dataset.editImage || "";
      if (source) {
        image.src = source;
      } else {
        image.removeAttribute("src");
      }
      const imageWrap = modal.querySelector("[data-edit-image-wrap]");
      if (imageWrap) imageWrap.classList.toggle("d-none", !source);
      const removeWrap = modal.querySelector("[data-edit-remove-wrap]");
      if (removeWrap) removeWrap.classList.toggle("d-none", !source);
    }
  });
}

function collapseClientForDesktopCart() {
  if (!window.matchMedia("(min-width: 1032px)").matches || !window.bootstrap) return;
  const body = document.getElementById("client-panel-body");
  const clientCard = document.querySelector("#client-panel .client-card");
  const cartLine = document.querySelector("#cart-panel .cart-line");
  if (body && clientCard && cartLine) {
    bootstrap.Collapse.getOrCreateInstance(body, { toggle: false }).hide();
  }
}

function syncColorForm(form) {
  if (!form || !form.classList.contains("color-form")) return;
  const max = Number.parseInt(form.dataset.max || "1", 10);
  const inputs = Array.from(form.querySelectorAll(".swatch-input"));
  const checked = inputs.filter((input) => input.checked);
  inputs.forEach((input) => {
    input.disabled = !input.checked && checked.length >= max;
  });
  const counter = form.querySelector(".color-counter");
  if (counter) {
    const names = checked.map((input) => input.value);
    counter.textContent = names.length
      ? `${names.length}/${max} couleur${names.length > 1 ? "s" : ""} : ${names.join(", ")}`
      : `Jusqu'à ${max} couleur${max > 1 ? "s" : ""}`;
  }
}

function syncAllColorForms() {
  document.querySelectorAll(".color-form").forEach(syncColorForm);
}

document.addEventListener("change", (event) => {
  const input = event.target.closest(".swatch-input");
  if (input) syncColorForm(input.closest(".color-form"));
});

document.addEventListener("input", (event) => {
  if (event.target.id === "article-search") {
    const query = event.target.value.trim().toLowerCase();
    document.querySelectorAll(".article-grid .article-tile").forEach((tile) => {
      const name = (tile.dataset.name || "").toLowerCase();
      tile.classList.toggle("d-none", query.length > 0 && !name.includes(query));
    });
  }

  if (event.target.id === "matrix-search") {
    const query = event.target.value.trim().toLowerCase();
    document.querySelectorAll(".matrix-table tbody tr").forEach((row) => {
      const name = (row.dataset.name || "").toLowerCase();
      row.classList.toggle("d-none", query.length > 0 && !name.includes(query));
    });
  }

  if (event.target.matches(".article-options-form input[name='quantite']")) {
    const form = event.target.closest(".article-options-form");
    const quantity = Math.max(1, Math.min(999, Number.parseInt(event.target.value, 10) || 1));
    form.dataset.max = String(quantity);
    const checked = Array.from(form.querySelectorAll(".swatch-input:checked"));
    checked.slice(quantity).forEach((input) => {
      input.checked = false;
    });
    syncColorForm(form);
  }
});

document.addEventListener("click", (event) => {
  const stepButton = event.target.closest("[data-quantity-step]");
  if (stepButton) {
    const wrapper = stepButton.closest(".quantity-stepper");
    const input = wrapper ? wrapper.querySelector("input[name='quantite']") : null;
    if (input) {
      const step = Number.parseInt(stepButton.dataset.quantityStep || "1", 10) || 1;
      const current = Number.parseInt(input.value, 10) || 1;
      const next = Math.max(1, Math.min(999, current + step));
      if (next !== current) {
        input.value = String(next);
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
  }

  const payButton = event.target.closest("[data-pay-amount]");
  if (payButton) {
    const amountInput = document.getElementById("pos-payment-amount");
    if (amountInput) {
      const modal = payButton.closest(".modal");
      const total = Number.parseFloat(
        (modal && modal.dataset.currentTotal) || "0"
      ) || 0;
      let amount;
      switch (payButton.dataset.payAmount) {
        case "total":
          amount = total;
          break;
        case "half":
          amount = Math.round(total * 50) / 100;
          break;
        default:
          amount = Number.parseFloat(payButton.dataset.payAmount || "0") || 0;
      }
      amountInput.value = amount.toFixed(2);
      amountInput.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }
});

document.addEventListener("keydown", (event) => {
  const checkoutField = event.target.closest(
    'input[form="pos-checkout-form"], select[form="pos-checkout-form"], textarea[form="pos-checkout-form"]'
  );
  if (
    event.key === "Enter" &&
    checkoutField &&
    !checkoutField.closest("#pos-checkout-form")
  ) {
    event.preventDefault();
    checkoutField.blur();
  }

  const input = event.target.closest(".price-cell-input");
  if (input && event.key === "Escape") {
    event.preventDefault();
    if (input.dataset.cancelUrl && window.htmx) {
      htmx.ajax("GET", input.dataset.cancelUrl, {
        target: input.closest("td"),
        swap: "innerHTML",
      });
    }
  }
});

// Re-apply colour limits after HTMX replaces the cart, matrix or modal content.
document.body.addEventListener("htmx:afterSwap", () => {
  syncAllColorForms();
  collapseClientForDesktopCart();
  if (window.bootstrap) {
    document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((element) => {
      bootstrap.Tooltip.getOrCreateInstance(element);
    });
  }
});

document.body.addEventListener("articleAdded", () => {
  const modalEl = document.getElementById("article-options-modal");
  if (modalEl && window.bootstrap) {
    bootstrap.Modal.getOrCreateInstance(modalEl).hide();
  }
  collapseClientForDesktopCart();
});
