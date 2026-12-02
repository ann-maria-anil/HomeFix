/* HOMEFIX V2 — Services page controller.
   Live search uses the Fetch API and a Django ORM endpoint that returns
   server-rendered result markup. Know More records the signed Recently Viewed
   cookie as soon as the card is opened, so a quick Book Now navigation cannot
   lose the view while the public JSON details are still loading. */
(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    const results = document.getElementById("serviceResults");
    if (!results || !document.querySelector(".section--services-page")) return;

    const form = document.querySelector("[data-service-search-form]");
    const input = document.querySelector("[data-service-search-input]");
    const categorySelect = document.querySelector("[data-service-search-category]");
    const clearButton = document.querySelector("[data-service-search-clear]");
    const statusNode = document.querySelector("[data-service-search-status]");

    const reduceMotion = window.matchMedia
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false;

    let expandedCard = null;
    let panelSequence = 0;
    let detailSequence = 0;
    let detailQueue = Promise.resolve();
    let searchSequence = 0;
    let searchTimer = null;
    let recentViewSequence = Date.now();

    function resetExpandedState() {
      panelSequence += 1;
      detailSequence += 1;
      detailQueue = Promise.resolve();
      expandedCard = null;
    }

    function animateHeight(panel, from, to) {
      if (reduceMotion || !panel.animate) return Promise.resolve();
      const duration = 280;
      panel.classList.add("is-animating");
      panel.style.height = from + "px";
      const animation = panel.animate(
        [
          { height: from + "px", opacity: from === 0 ? 0 : 1 },
          { height: to + "px", opacity: 1 }
        ],
        { duration: duration, easing: "cubic-bezier(0.22, 0.7, 0.28, 1)" }
      );
      return animation.finished
        .catch(function () {})
        .then(function () {
          panel.classList.remove("is-animating");
          panel.style.height = "";
        });
    }

    function closeExpanded(immediate) {
      if (!expandedCard) return;
      const card = expandedCard;
      expandedCard = null;

      const panel = card.querySelector(".service-detail-panel");
      const button = card.querySelector(".know-more");
      const token = String(++panelSequence);

      card.setAttribute("data-panel-token", token);
      card.setAttribute("data-detail-request", String(++detailSequence));
      card.classList.remove("is-expanded");
      if (button) {
        button.setAttribute("aria-expanded", "false");
        button.removeAttribute("aria-busy");
        const label = button.querySelector(".know-more__label");
        if (label) label.textContent = "Know More";
      }
      card.removeAttribute("aria-busy");
      if (!panel || panel.hidden) return;

      if (immediate || reduceMotion || !panel.animate) {
        panel.hidden = true;
        panel.style.height = "";
        panel.classList.remove("is-animating");
        return;
      }

      const start = panel.getBoundingClientRect().height;
      panel.classList.add("is-animating");
      animateHeight(panel, start, 0).then(function () {
        if (card.getAttribute("data-panel-token") === token) panel.hidden = true;
      });
    }

    function clockIcon() {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 20 20");
      svg.setAttribute("width", "14");
      svg.setAttribute("height", "14");
      svg.setAttribute("aria-hidden", "true");
      const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      circle.setAttribute("cx", "10");
      circle.setAttribute("cy", "10");
      circle.setAttribute("r", "7");
      circle.setAttribute("fill", "none");
      circle.setAttribute("stroke", "currentColor");
      circle.setAttribute("stroke-width", "1.4");
      const hands = document.createElementNS("http://www.w3.org/2000/svg", "path");
      hands.setAttribute("d", "M10 6v4.3l2.8 1.7");
      hands.setAttribute("fill", "none");
      hands.setAttribute("stroke", "currentColor");
      hands.setAttribute("stroke-width", "1.4");
      hands.setAttribute("stroke-linecap", "round");
      svg.appendChild(circle);
      svg.appendChild(hands);
      return svg;
    }

    function arrowIcon() {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 20 20");
      svg.setAttribute("width", "14");
      svg.setAttribute("height", "14");
      svg.setAttribute("aria-hidden", "true");
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", "M4 10h11m-4.5-4.5L15 10l-4.5 4.5");
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", "currentColor");
      path.setAttribute("stroke-width", "1.6");
      path.setAttribute("stroke-linecap", "round");
      path.setAttribute("stroke-linejoin", "round");
      svg.appendChild(path);
      return svg;
    }

    function renderDetail(panel, service) {
      /* textContent keeps database-derived content safe from HTML injection. */
      panel.textContent = "";

      const category = document.createElement("span");
      category.className = "service-detail-category";
      category.textContent = service.category || "";

      const description = document.createElement("p");
      description.className = "service-detail-description";
      description.textContent = service.description || "";

      const duration = document.createElement("div");
      duration.className = "service-detail-duration";
      duration.appendChild(clockIcon());
      const durationText = document.createElement("span");
      durationText.textContent = service.duration_display || "";
      duration.appendChild(durationText);

      const price = document.createElement("p");
      price.className = "service-detail-price";
      price.textContent = service.price_display || "";

      const book = document.createElement("a");
      book.className = "book-now";
      book.href = service.book_url || "";
      const bookText = document.createElement("span");
      bookText.textContent = "Book Now";
      book.appendChild(bookText);
      book.appendChild(arrowIcon());

      panel.appendChild(category);
      panel.appendChild(description);
      panel.appendChild(duration);
      panel.appendChild(price);
      panel.appendChild(book);
    }

    function showDetailError(card, panel, token, message) {
      if (card.getAttribute("data-panel-token") !== token) return;
      panel.textContent = "";
      const error = document.createElement("p");
      error.className = "service-error";
      error.textContent = message;
      panel.appendChild(error);
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "service-retry";
      retry.textContent = "Try again";
      panel.appendChild(retry);
      animateHeight(panel, panel.getBoundingClientRect().height, panel.scrollHeight);
    }

    function recordView(card, token, serviceId) {
      /* POST as soon as Know More opens the card. The sequence lets the server
         reject a delayed older write after a newer view. */
      if (card.getAttribute("data-panel-token") !== token) return Promise.resolve(false);
      // Django renders a masked token outside the GET form. The results
      // wrapper survives grid refreshes, and the cookie can stay HttpOnly.
      const csrf = results.dataset.recordViewCsrf;
      if (!csrf) return Promise.resolve(false);

      const body = new URLSearchParams();
      recentViewSequence = Math.max(Date.now(), recentViewSequence + 1);
      body.set("view_sequence", String(recentViewSequence));

      return fetch(
        "/services/" + encodeURIComponent(serviceId) + "/record-view/",
        {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "X-CSRFToken": csrf,
            "X-Requested-With": "Fetch",
            "Content-Type": "application/x-www-form-urlencoded"
          },
          keepalive: true,
          body: body.toString()
        }
      )
        .then(function (response) {
          if (!response.ok) return false;
          if (
            !card.isConnected ||
            card.getAttribute("data-panel-token") !== token
          ) {
            return false;
          }
          card.setAttribute("data-recent-recorded", "true");
          return true;
        })
        .catch(function () {
          return false;
        });
    }

    function loadDetail(card, token) {
      /* The server writes the same signed history from this Fetch response, so
         a stale cached controller still registers the view through the detail
         endpoint even if the separate record-view POST is missing or cancelled. */
      const button = card.querySelector(".know-more");
      const panel = card.querySelector(".service-detail-panel");
      const id = card.getAttribute("data-service-id");
      const requestId = String(++detailSequence);

      card.setAttribute("data-detail-request", requestId);

      function isStale() {
        return (
          card.getAttribute("data-panel-token") !== token ||
          card.getAttribute("data-detail-request") !== requestId ||
          !card.classList.contains("is-expanded") ||
          expandedCard !== card
        );
      }

      /* Requests are serialised; stale clicks are discarded before a request
         starts, and token checks discard responses that arrive after a close. */
      detailQueue = detailQueue
        .then(function () {
          if (isStale()) return;
          return fetch("/services/" + encodeURIComponent(id) + "/detail-json/", {
            credentials: "same-origin",
            headers: {
              "X-Requested-With": "Fetch",
              Accept: "application/json"
            }
          })
            .then(function (response) {
              if (isStale()) return null;
              if (!response.ok) throw new Error("HTTP " + response.status);
              return response.json();
            })
            .then(function (service) {
              if (!service || isStale()) return;
              renderDetail(panel, service);
              return animateHeight(
                panel,
                panel.getBoundingClientRect().height,
                panel.scrollHeight
              ).then(function () {
                if (!isStale() && button) {
                  button.removeAttribute("aria-busy");
                  card.removeAttribute("aria-busy");
                }
              });
            })
            .catch(function (error) {
              const message =
                error && error.message === "HTTP 404"
                  ? "This service is no longer available."
                  : "Service details could not be loaded.";
              showDetailError(card, panel, token, message);
              if (!isStale() && button) {
                button.removeAttribute("aria-busy");
                card.removeAttribute("aria-busy");
              }
            });
        })
        .catch(function () {
          if (button && card.classList.contains("is-expanded")) {
            button.removeAttribute("aria-busy");
            card.removeAttribute("aria-busy");
          }
        });
    }

    function openCard(card) {
      if (expandedCard === card) return;
      closeExpanded(false);

      const panel = card.querySelector(".service-detail-panel");
      const button = card.querySelector(".know-more");
      const id = card.getAttribute("data-service-id");
      if (!panel || !button) return;

      expandedCard = card;
      card.classList.add("is-expanded");
      card.setAttribute("aria-busy", "true");
      button.setAttribute("aria-expanded", "true");
      button.setAttribute("aria-busy", "true");
      const label = button.querySelector(".know-more__label");
      if (label) label.textContent = "Show Less";

      const token = String(++panelSequence);
      card.setAttribute("data-panel-token", token);

      /* Register at interaction time. Waiting for the detail render allowed a
         quick Book Now navigation to cancel the POST before it was sent. */
      if (id) recordView(card, token, id);

      panel.hidden = false;
      panel.textContent = "";
      const loading = document.createElement("p");
      loading.className = "service-loading";
      loading.textContent = "Loading service details…";
      panel.appendChild(loading);
      animateHeight(panel, 0, panel.scrollHeight);
      loadDetail(card, token);
    }

    /* --- Live search ---------------------------------------------------- */

    function searchParams() {
      const params = new URLSearchParams();
      const query = input ? input.value.trim() : "";
      const category = categorySelect ? categorySelect.value : "all";
      if (query) params.set("q", query);
      if (category && category !== "all") params.set("category", category);
      return params;
    }

    function syncClearButton() {
      if (clearButton) clearButton.hidden = !input || !input.value.trim();
    }

    function updateHistory(params) {
      if (!form || !window.history.replaceState) return;
      const basePath = form.getAttribute("action") || window.location.pathname;
      const query = params.toString();
      window.history.replaceState(null, "", basePath + (query ? "?" + query : ""));
    }

    function runSearch(immediate) {
      if (!form || !input) return;
      window.clearTimeout(searchTimer);
      const sequence = ++searchSequence;
      const query = input.value.trim();
      syncClearButton();
      if (statusNode) statusNode.textContent = "";

      const execute = function () {
        const params = searchParams();
        const endpoint = form.getAttribute("data-search-endpoint") || form.getAttribute("action");
        const suffix = params.toString();
        const url = endpoint + (suffix ? "?" + suffix : "");

        fetch(url, {
          credentials: "same-origin",
          headers: {
            "X-Requested-With": "Fetch",
            Accept: "application/json"
          }
        })
          .then(function (response) {
            if (!response.ok) throw new Error("HTTP " + response.status);
            return response.json();
          })
          .then(function (data) {
            if (sequence !== searchSequence) return;
            closeExpanded(true);
            resetExpandedState();
            results.innerHTML = data.html || "";
            updateHistory(params);
            if (statusNode) {
              statusNode.textContent =
                "Search updated. " + (data.count || 0) + " matching services.";
            }
          })
          .catch(function () {
            if (sequence !== searchSequence) return;
            if (statusNode) {
              statusNode.textContent =
                "Search results could not be updated. Please try again.";
            }
          });
      };

      if (immediate || !query) execute();
      else searchTimer = window.setTimeout(execute, 270);
    }

    if (input) {
      input.addEventListener("input", function () {
        runSearch(false);
      });
    }
    if (categorySelect) {
      categorySelect.addEventListener("change", function () {
        runSearch(true);
      });
    }
    if (clearButton) {
      clearButton.addEventListener("click", function () {
        if (!input) return;
        input.value = "";
        syncClearButton();
        runSearch(true);
        input.focus();
      });
    }
    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        runSearch(true);
      });
    }
    syncClearButton();

    /* Delegation stays on the persistent wrapper so freshly rendered cards
       keep working Know More, Show Less and favourite controls. */
    results.addEventListener("click", function (event) {
      if (event.target.closest(".fav-form")) return;

      const retry = event.target.closest(".service-retry");
      if (retry) {
        const retryCard = retry.closest(".service-item");
        if (retryCard) {
          const token = retryCard.getAttribute("data-panel-token") || String(panelSequence);
          loadDetail(retryCard, token);
        }
        return;
      }

      const button = event.target.closest(".know-more");
      if (!button || button.disabled) return;
      const card = button.closest(".service-item");
      if (!card) return;

      if (expandedCard === card) closeExpanded(false);
      else openCard(card);
    });
  });
})();
