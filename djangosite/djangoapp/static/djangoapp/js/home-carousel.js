/* HOMEFIX V2 — homepage-only category carousel controller.
   Presentation only: no service data, filtering, booking, auth, form,
   database, or shared script.js behaviour is modified.

   The six supplied categories remain the only accessible slides. Three
   non-focusable visual copies make the loop continuous; the controller
   always centres the real slide for the active category where possible,
   switching between identical copies only while a slide is off screen. */
(function () {
    "use strict";

    var COPY_COUNT = 3;
    var AUTOPLAY_MS = 5000;
    var DRAG_THRESHOLD = 40;
    var AXIS_THRESHOLD = 6;

    function initCarousel(root) {
        var originals = Array.prototype.slice.call(root.querySelectorAll("[data-category-card]"));
        var viewport = root.querySelector(".category-carousel__viewport");
        var track = root.querySelector(".category-carousel__track");
        var previousButton = root.querySelector("[data-carousel-prev]");
        var nextButton = root.querySelector("[data-carousel-next]");
        var dotButtons = Array.prototype.slice.call(root.querySelectorAll("[data-carousel-dot]"));
        var toggleButton = root.querySelector("[data-carousel-toggle]");
        var announcement = root.querySelector("[data-carousel-announcement]");

        if (originals.length < 2 || !viewport || !track || !previousButton || !nextButton) {
            return;
        }

        var count = originals.length;

        /* Build the visual loop. Copy 0 is the original, accessible sequence. */
        var slides = [];
        var clones = [];

        for (var copy = 0; copy < COPY_COUNT; copy += 1) {
            slides[copy] = [];
            originals.forEach(function (card, index) {
                var slide = card;

                if (copy > 0) {
                    slide = card.cloneNode(true);
                    slide.setAttribute("aria-hidden", "true");
                    slide.setAttribute("data-copy", String(copy));
                    slide.removeAttribute("id");
                    Array.prototype.forEach.call(
                        slide.querySelectorAll("a, button, input, select, textarea, [tabindex]"),
                        function (focusable) { focusable.setAttribute("tabindex", "-1"); }
                    );
                    track.appendChild(slide);
                    clones.push(slide);
                } else {
                    slide.setAttribute("data-copy", "0");
                }

                slide.setAttribute("data-category-index", String(index));
                slides[copy][index] = slide;
            });
        }

        var active = 0;
        var marked = originals.findIndex(function (card) {
            return card.classList.contains("is-active");
        });
        if (marked >= 0) {
            active = marked;
        }

        var target = active;
        var rendered = active;
        var animation = null;
        var frame = 0;
        var metrics = null;
        var autoTimer = null;
        var drag = null;
        var suppressClick = false;
        var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
        var pauseState = {
            hover: false,
            pointer: false,
            focus: false,
            hidden: document.visibilityState === "hidden",
            outside: false,
            user: false
        };

        /* The header is normal-flow, so no height is deducted. The carousel
           is deliberately allowed to exceed one viewport for legibility. */
        function syncAvailableHeight() {
            var available = Math.max(320, window.innerHeight);
            root.style.setProperty("--hf-header-height", "0px");
            root.style.setProperty("--hf-services-available", available + "px");
        }

        function wrap(value) {
            return ((value % count) + count) % count;
        }

        function now() {
            return window.performance && performance.now ? performance.now() : Date.now();
        }

        /* CSS cubic-bezier(.22, 1, .36, 1), solved for the horizontal axis
           so the rAF-driven carousel matches the shared entrance easing. */
        function editorialEasing(progress) {
            if (progress <= 0) return 0;
            if (progress >= 1) return 1;

            var lower = 0;
            var upper = 1;
            var t = progress;

            for (var step = 0; step < 12; step += 1) {
                t = (lower + upper) / 2;
                var inverse = 1 - t;
                var x = 3 * inverse * inverse * t * 0.22 +
                        3 * inverse * t * t * 0.36 +
                        t * t * t;
                if (x < progress) {
                    lower = t;
                } else {
                    upper = t;
                }
            }

            return 1 - Math.pow(1 - t, 3);
        }

        function measure() {
            var styles = window.getComputedStyle(root);
            var card = originals[0];
            var cardWidth = card.offsetWidth || 380;
            var gap = parseFloat(styles.getPropertyValue("--carousel-gap"));
            if (!isFinite(gap)) gap = 32;

            var scaleNear = parseFloat(styles.getPropertyValue("--scale-near")) || 0.84;
            var scaleFar = parseFloat(styles.getPropertyValue("--scale-far")) || 0.68;

            /* Equal visible edge-to-edge gaps are calculated from scaled
               widths, never from the unscaled card width alone. */
            var vw = viewport.clientWidth || window.innerWidth;
            var peek = Math.max(48, Math.min(96, cardWidth * scaleFar * 0.32));
            var minGapForPeek = ((vw / 2) + peek - (cardWidth / 2) - (cardWidth * scaleNear) - (cardWidth * scaleFar)) / 2;
            if (isFinite(minGapForPeek)) {
                gap = Math.max(20, Math.min(48, Math.max(gap, minGapForPeek)));
            }

            var nearStep = (cardWidth / 2) + gap + (cardWidth * scaleNear / 2);
            var farStep = nearStep + (cardWidth * scaleNear / 2) + gap + (cardWidth * scaleFar / 2);

            metrics = {
                cardWidth: cardWidth,
                gap: gap,
                nearStep: nearStep,
                farStep: farStep,
                scaleNear: scaleNear,
                scaleFar: scaleFar,
                duration: parseFloat(styles.getPropertyValue("--carousel-duration")) || 520
            };
        }

        function updateStatus() {
            var index = wrap(Math.round(target));

            dotButtons.forEach(function (dot, dotIndex) {
                if (dotIndex === index) {
                    dot.classList.add("is-active");
                    dot.setAttribute("aria-current", "true");
                } else {
                    dot.classList.remove("is-active");
                    dot.removeAttribute("aria-current");
                }
            });

            if (announcement) {
                var heading = originals[index].querySelector("h3");
                announcement.textContent = heading ? ("Showing " + heading.textContent.trim()) : "";
            }
        }

        function render(position) {
            if (!metrics) {
                measure();
            }

            var m = metrics;
            var wrapped = wrap(position);
            var activeCategory = wrap(Math.round(target));

            /* Hide every visual instance first, then place exactly one
               instance of each category. This prevents stale clones from
               remaining visible after a wrap. */
            clones.forEach(function (slide) { slide.setAttribute("aria-hidden", "true"); });
            slides.forEach(function (copySlides) {
                copySlides.forEach(function (slide) {
                    slide.style.opacity = "0";
                    slide.style.pointerEvents = "none";
                    slide.style.zIndex = "1";
                    slide.dataset.slot = "hidden";
                });
            });

            originals.forEach(function (card, index) {
                var isActive = index === activeCategory;
                var explore = card.querySelector(".category-explore");

                card.setAttribute("aria-hidden", isActive ? "false" : "true");
                if (explore) {
                    /* Only the exposed slide keeps its Explore Services link
                       in the keyboard order; other visible cards remain
                       pointer-clickable. Visual clones are never focusable. */
                    if (isActive) {
                        explore.removeAttribute("tabindex");
                    } else {
                        explore.setAttribute("tabindex", "-1");
                    }
                }
            });

            originals.forEach(function (unused, index) {
                if (index !== activeCategory) {
                    unused.removeAttribute("aria-current");
                }
            });
            originals[activeCategory].setAttribute("aria-current", "true");

            originals.forEach(function (card, index) {
                var relative = index - wrapped;
                var copyDelta = 0;

                if (relative > count / 2) {
                    relative -= count;
                    copyDelta = -1;
                } else if (relative < -count / 2) {
                    relative += count;
                    copyDelta = 1;
                }

                var copyIndex = (copyDelta + COPY_COUNT) % COPY_COUNT;
                var slide = slides[copyIndex][index];
                var distance = Math.abs(relative);
                var direction = relative < 0 ? -1 : 1;
                var x;
                var scale;

                if (distance <= 1) {
                    x = relative * m.nearStep;
                    scale = 1 + (m.scaleNear - 1) * distance;
                } else if (distance <= 2) {
                    x = direction * (m.nearStep + (distance - 1) * (m.farStep - m.nearStep));
                    scale = m.scaleNear + (m.scaleFar - m.scaleNear) * (distance - 1);
                } else {
                    x = direction * (m.farStep + (distance - 2) * ((m.cardWidth * m.scaleFar) + m.gap));
                    scale = m.scaleFar;
                }

                var opacity = distance <= 2 ? 1 : Math.max(0, 1 - (distance - 2) * 1.8);
                slide.style.transform =
                    "translate(-50%, -50%) translate(" + x.toFixed(2) + "px, 0px) scale(" + scale.toFixed(4) + ")";
                slide.style.opacity = opacity.toFixed(3);
                slide.style.pointerEvents = opacity > 0.1 && distance <= 2.05 ? "auto" : "none";
                slide.style.zIndex = String(50 - Math.round(distance * 10));
                slide.dataset.slot = String(Math.round(relative));
            });
        }

        function stopAnimation() {
            if (frame) {
                window.cancelAnimationFrame(frame);
                frame = 0;
            }
            animation = null;
        }

        function tick(timestamp) {
            frame = 0;
            if (!animation) {
                return;
            }

            var currentAnimation = animation;
            var progress = Math.min(1, (timestamp - currentAnimation.start) / currentAnimation.duration);
            rendered = currentAnimation.from + (currentAnimation.to - currentAnimation.from) * editorialEasing(progress);
            render(rendered);

            if (progress < 1) {
                frame = window.requestAnimationFrame(tick);
            } else {
                rendered = currentAnimation.to;
                animation = null;
                render(rendered);
            }
        }

        function canAutoplay() {
            return !pauseState.user &&
                !(motionQuery && motionQuery.matches) &&
                !pauseState.hover &&
                !pauseState.pointer &&
                !pauseState.focus &&
                !pauseState.hidden &&
                !pauseState.outside;
        }

        function updateToggle() {
            if (!toggleButton) {
                return;
            }
            var paused = !canAutoplay();
            toggleButton.setAttribute("aria-pressed", paused ? "true" : "false");
            toggleButton.setAttribute("aria-label", paused ? "Play carousel" : "Pause carousel");
            toggleButton.disabled = !!(motionQuery && motionQuery.matches);
        }

        function pauseAutoplay() {
            if (autoTimer) {
                window.clearTimeout(autoTimer);
                autoTimer = null;
            }
            updateToggle();
        }

        function scheduleAutoplay() {
            if (autoTimer) {
                window.clearTimeout(autoTimer);
                autoTimer = null;
            }
            if (canAutoplay()) {
                autoTimer = window.setTimeout(function () {
                    autoTimer = null;
                    if (canAutoplay()) {
                        moveBy(1);
                    }
                }, AUTOPLAY_MS);
            }
            updateToggle();
        }

        function moveBy(delta) {
            if (!delta) {
                return;
            }

            target += delta;
            updateStatus();

            if (motionQuery && motionQuery.matches) {
                stopAnimation();
                rendered = target;
                render(rendered);
                scheduleAutoplay();
                return;
            }

            animation = {
                from: rendered,
                to: target,
                start: now(),
                duration: metrics ? metrics.duration : 520
            };

            if (!frame) {
                frame = window.requestAnimationFrame(tick);
            }
            scheduleAutoplay();
        }

        previousButton.addEventListener("click", function () { moveBy(-1); });
        nextButton.addEventListener("click", function () { moveBy(1); });

        dotButtons.forEach(function (dot, index) {
            dot.addEventListener("click", function () {
                var currentIndex = wrap(Math.round(target));
                var delta = index - currentIndex;
                if (delta > count / 2) delta -= count;
                if (delta < -count / 2) delta += count;
                moveBy(delta);
            });
        });

        if (toggleButton) {
            toggleButton.addEventListener("click", function () {
                if (motionQuery && motionQuery.matches) {
                    return;
                }
                pauseState.user = !pauseState.user;
                if (pauseState.user) {
                    pauseAutoplay();
                } else {
                    scheduleAutoplay();
                }
            });
        }

        viewport.addEventListener("keydown", function (event) {
            if (event.key === "ArrowLeft") {
                event.preventDefault();
                moveBy(-1);
            } else if (event.key === "ArrowRight") {
                event.preventDefault();
                moveBy(1);
            }
        });

        /* One pointer path handles mouse drag and touch swipe. touch-action:
           pan-y preserves vertical page scrolling until a horizontal intent
           is detected. */
        viewport.addEventListener("pointerdown", function (event) {
            if (event.pointerType === "mouse" && event.button !== 0) {
                return;
            }
            if (drag) {
                return;
            }

            pauseState.pointer = true;
            pauseAutoplay();
            stopAnimation();

            drag = {
                id: event.pointerId,
                startX: event.clientX,
                startY: event.clientY,
                from: rendered,
                fromTarget: target,
                axis: null,
                horizontal: false
            };
            // Capture only after horizontal intent. Capturing a plain click
            // here would retarget it from the category link to the viewport.
        });

        viewport.addEventListener("pointermove", function (event) {
            if (!drag || event.pointerId !== drag.id || !metrics) {
                return;
            }

            var dx = event.clientX - drag.startX;
            var dy = event.clientY - drag.startY;

            if (!drag.axis && (Math.abs(dx) > AXIS_THRESHOLD || Math.abs(dy) > AXIS_THRESHOLD)) {
                drag.axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
            }
            if (drag.axis !== "x") {
                return;
            }

            if (event.cancelable && event.pointerType === "mouse") {
                event.preventDefault();
            }

            if (!drag.horizontal) {
                drag.horizontal = true;
                root.classList.add("is-dragging");
                if (viewport.setPointerCapture) {
                    try { viewport.setPointerCapture(event.pointerId); } catch (error) { /* capture is optional */ }
                }
            }
            var position = drag.from - (dx / metrics.nearStep);
            var limit = 1.35;
            position = Math.max(drag.fromTarget - limit, Math.min(drag.fromTarget + limit, position));
            rendered = position;
            render(rendered);
        });

        function finishPointer(event, cancelled) {
            if (!drag || event.pointerId !== drag.id) {
                return;
            }

            var dx = event.clientX - drag.startX;
            var dy = event.clientY - drag.startY;
            var horizontal = !cancelled && Math.abs(dx) > DRAG_THRESHOLD && Math.abs(dx) > Math.abs(dy);
            var releaseFrom = rendered;

            suppressClick = !cancelled && drag.horizontal;
            if (horizontal) {
                target = drag.fromTarget + (dx < 0 ? 1 : -1);
                updateStatus();
            }

            drag = null;
            pauseState.pointer = false;
            root.classList.remove("is-dragging");

            if (viewport.releasePointerCapture) {
                try { viewport.releasePointerCapture(event.pointerId); } catch (error) { /* capture is optional */ }
            }

            if (horizontal && !(motionQuery && motionQuery.matches)) {
                animation = {
                    from: releaseFrom,
                    to: target,
                    start: now(),
                    duration: metrics ? metrics.duration : 520
                };
                if (!frame) {
                    frame = window.requestAnimationFrame(tick);
                }
            } else {
                stopAnimation();
                rendered = target;
                render(rendered);
            }

            if (suppressClick) {
                window.setTimeout(function () { suppressClick = false; }, 0);
            }
            scheduleAutoplay();
        }

        // Clean up even if the pointer is released outside before capture.
        window.addEventListener("pointerup", function (event) { finishPointer(event, false); });
        window.addEventListener("pointercancel", function (event) { finishPointer(event, true); });

        root.addEventListener("click", function (event) {
            if (!suppressClick) {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            if (event.stopImmediatePropagation) {
                event.stopImmediatePropagation();
            }
            suppressClick = false;
        }, true);

        root.addEventListener("pointerenter", function (event) {
            if (event.pointerType !== "mouse") {
                return;
            }
            pauseState.hover = true;
            pauseAutoplay();
        });
        root.addEventListener("pointerleave", function (event) {
            if (event.pointerType !== "mouse") {
                return;
            }
            pauseState.hover = false;
            scheduleAutoplay();
        });

        root.addEventListener("focusin", function () {
            pauseState.focus = true;
            pauseAutoplay();
        });
        root.addEventListener("focusout", function (event) {
            if (event.relatedTarget && root.contains(event.relatedTarget)) {
                return;
            }
            pauseState.focus = false;
            scheduleAutoplay();
        });

        document.addEventListener("visibilitychange", function () {
            pauseState.hidden = document.visibilityState === "hidden";
            if (pauseState.hidden) {
                pauseAutoplay();
            } else {
                scheduleAutoplay();
            }
        });

        if (window.IntersectionObserver) {
            var observer = new window.IntersectionObserver(function (entries) {
                pauseState.outside = !entries[0].isIntersecting;
                if (pauseState.outside) {
                    pauseAutoplay();
                } else {
                    scheduleAutoplay();
                }
            }, { threshold: 0.2 });
            observer.observe(root);
        }

        if (motionQuery) {
            var handleMotionChange = function () {
                stopAnimation();
                rendered = target;
                render(rendered);
                updateToggle();
                if (motionQuery.matches) {
                    pauseAutoplay();
                } else {
                    scheduleAutoplay();
                }
            };
            if (motionQuery.addEventListener) {
                motionQuery.addEventListener("change", handleMotionChange);
            } else if (motionQuery.addListener) {
                motionQuery.addListener(handleMotionChange);
            }
        }

        window.addEventListener("resize", function () {
            syncAvailableHeight();
            measure();
            render(rendered);
        });

        syncAvailableHeight();
        measure();
        root.classList.add("is-ready");
        render(rendered);
        updateStatus();
        updateToggle();
        scheduleAutoplay();
        window.requestAnimationFrame(function () {
            root.classList.add("is-animated");
        });
    }

    function start() {
        var carousels = document.querySelectorAll("[data-category-carousel]");
        Array.prototype.forEach.call(carousels, initCarousel);
    }

    /* The script is loaded immediately after the homepage carousel markup,
       so start directly and avoid a flash of the no-JavaScript fallback. */
    start();
})();
