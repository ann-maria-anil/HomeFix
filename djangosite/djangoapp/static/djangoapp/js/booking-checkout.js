/* HOMEFIX V2 — Booking checkout presentation controller.
   Synchronises the live booking summary with the existing form values. It
   reads service metadata rendered from the existing form queryset and never
   calculates or submits a price of its own. */
document.addEventListener("DOMContentLoaded", function () {
  const form = document.getElementById("bookingForm");
  if (!form) return;

  const serviceSelect = form.querySelector('select[name="service"]');
  const dateInput = form.querySelector('input[name="booking_date"]');
  const timeInputs = Array.from(form.querySelectorAll('[name="booking_time"]'));
  function selectedTimeValue() {
    if (!timeInputs.length) return "";
    if (timeInputs[0].type === "radio") {
      const checked = timeInputs.find(function (input) { return input.checked; });
      return checked ? checked.value : "";
    }
    return timeInputs[0].value || "";
  }

  const summary = {
    image: document.getElementById("summaryServiceImage"),
    placeholder: document.getElementById("summaryImagePlaceholder"),
    name: document.getElementById("summaryServiceName"),
    category: document.getElementById("summaryServiceCategory"),
    duration: document.getElementById("summaryServiceDuration"),
    date: document.getElementById("summaryBookingDate"),
    time: document.getElementById("summaryBookingTime"),
    price: document.getElementById("summaryServicePrice")
  };

  if (!serviceSelect || !summary.name || !summary.price) return;

  const motionQuery = window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;

  function flashSummaryValue(node) {
    if (!node || !node.animate || (motionQuery && motionQuery.matches)) return;
    node.animate(
      [{ opacity: 0.78 }, { opacity: 1 }],
      { duration: 160, easing: "cubic-bezier(0.2, 0.65, 0.3, 1)" }
    );
  }

  function setSummaryText(node, value) {
    if (!node) return;
    const changed = node.textContent !== value;
    node.textContent = value;
    if (changed) {
      flashSummaryValue(node);
    }
  }

  const catalogTemplate = document.getElementById("booking-service-catalog");
  const catalog = catalogTemplate && catalogTemplate.content
    ? Array.from(catalogTemplate.content.querySelectorAll("[data-service-id]")).map(function (node) {
        return {
          id: node.dataset.serviceId || "",
          name: node.dataset.name || "",
          category: node.dataset.category || "",
          price: node.dataset.price || "",
          duration: node.dataset.duration || "",
          image: node.dataset.image || ""
        };
      })
    : [];

  function fallbackFromOption() {
    const option = serviceSelect.options[serviceSelect.selectedIndex];
    if (!option || !serviceSelect.value) return null;

    const label = option.textContent.trim();
    const priceMatch = label.match(/(?:₹|Rs\.?)\s*([\d,]+(?:\.\d+)?)/i);
    const name = label.split(/\s+-\s+/)[0].trim();

    return {
      id: serviceSelect.value,
      name: name,
      category: "",
      price: priceMatch ? priceMatch[1].replace(/,/g, "") : "",
      duration: "",
      image: ""
    };
  }

  function formatDate(value) {
    if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return value || "—";
    const date = new Date(value + "T00:00:00Z");
    if (Number.isNaN(date.getTime())) return value;

    return new Intl.DateTimeFormat("en-GB", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      timeZone: "UTC"
    }).format(date);
  }

  function formatTime(value) {
    if (!value) return "—";
    const match = value.match(/^(\d{1,2}):(\d{2})(?::\d{2})?$/);
    if (!match) return value;

    let hours = Number(match[1]);
    const minutes = match[2];
    const suffix = hours >= 12 ? "PM" : "AM";
    hours = hours % 12 || 12;

    return hours + ":" + minutes + " " + suffix;
  }

  function syncSlotState() {
    if (window.HomefixBookingSlots && typeof window.HomefixBookingSlots.sync === "function") {
      window.HomefixBookingSlots.sync(form);
    }
  }

  function updateSummary() {
    const service = catalog.find(function (item) {
      return item.id === serviceSelect.value;
    }) || fallbackFromOption();

    if (service) {
      setSummaryText(summary.name, service.name || "—");
      setSummaryText(summary.category, service.category || "—");
      setSummaryText(summary.duration, service.duration
        ? service.duration + " minutes"
        : "—");
      setSummaryText(summary.price, service.price
        ? "₹" + service.price
        : "Price unavailable.");

      if (service.image) {
        summary.image.src = service.image;
        summary.image.alt = service.name;
        summary.image.hidden = false;
        summary.placeholder.hidden = true;
      } else {
        summary.image.removeAttribute("src");
        summary.image.alt = "";
        summary.image.hidden = true;
        summary.placeholder.hidden = false;
      }
    } else {
      setSummaryText(summary.name, "Select a service");
      setSummaryText(summary.category, "—");
      setSummaryText(summary.duration, "—");
      setSummaryText(summary.price, "Select a service to view its price.");
      summary.image.removeAttribute("src");
      summary.image.alt = "";
      summary.image.hidden = true;
      summary.placeholder.hidden = false;
    }

    setSummaryText(summary.date, formatDate(dateInput ? dateInput.value : ""));
    setSummaryText(summary.time, formatTime(selectedTimeValue()));
  }

  serviceSelect.addEventListener("change", updateSummary);
  if (dateInput) {
    dateInput.addEventListener("change", function () { syncSlotState(); updateSummary(); });
    dateInput.addEventListener("input", function () { syncSlotState(); updateSummary(); });
  }
  timeInputs.forEach(function (input) {
    input.addEventListener("change", function () { syncSlotState(); updateSummary(); });
    input.addEventListener("input", updateSummary);
  });

  syncSlotState();
  updateSummary();
  window.addEventListener("load", function () { syncSlotState(); updateSummary(); }, { once: true });
});
