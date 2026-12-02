/* =========================================
   HOMEFIX - JAVASCRIPT
   ========================================= */

document.addEventListener("DOMContentLoaded", function () {

    /* 1. MOBILE NAVIGATION */

    const menuToggle = document.getElementById("menuToggle");
    const navLinks = document.getElementById("navLinks");

    let menuCloseTimer = 0;
    let setMobileMenu = null;

    if (menuToggle && navLinks) {
        setMobileMenu = function (open) {
            window.clearTimeout(menuCloseTimer);
            if (open) {
                navLinks.classList.remove("is-closing");
                navLinks.classList.add("open");
                menuToggle.setAttribute("aria-expanded", "true");
                return;
            }
            if (!navLinks.classList.contains("open")) return;
            menuToggle.setAttribute("aria-expanded", "false");
            navLinks.classList.add("is-closing");
            const delay = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 220;
            menuCloseTimer = window.setTimeout(function () {
                navLinks.classList.remove("open", "is-closing");
            }, delay);
        };

        menuToggle.addEventListener("click", function () {
            setMobileMenu(!navLinks.classList.contains("open"));
        });
    }


    /* 2. SERVICE SEARCH AND CATEGORY FILTER
       The Services page uses a conventional Django GET form. Results are
       filtered by the ORM before rendering; no client-side filter remains. */


    /* 3. PASSWORD VISIBILITY */

    const passwordButtons = document.querySelectorAll(".password-toggle");

    function setPasswordToggleLabel(button, text, pressed) {
        const label = button.querySelector(".password-toggle__label");
        if (label) {
            label.textContent = text;
        } else {
            button.textContent = text;
        }
        button.setAttribute("aria-label", text + " password");
        button.setAttribute("aria-pressed", String(pressed));
    }

    passwordButtons.forEach(function (button) {
        button.addEventListener("click", function () {
            const targetId = button.dataset.passwordTarget;
            const passwordInput = document.getElementById(targetId);

            if (!passwordInput) return;

            if (passwordInput.type === "password") {
                passwordInput.type = "text";
                setPasswordToggleLabel(button, "Hide", true);
            } else {
                passwordInput.type = "password";
                setPasswordToggleLabel(button, "Show", false);
            }
        });
    });


    /* 4. SET MINIMUM BOOKING DATE TO TODAY */

    const dateInputs = document.querySelectorAll(
        'input[type="date"]'
    );

    const today = new Date();
    const localToday = [
        today.getFullYear(),
        String(today.getMonth() + 1).padStart(2, "0"),
        String(today.getDate()).padStart(2, "0")
    ].join("-");

    dateInputs.forEach(function (dateInput) {
        dateInput.min = localToday;
    });


    /* 5. DYNAMIC FIELD ERROR DISPLAY */

    function showFieldError(input, message) {
        input.classList.add("field-invalid");
        input.classList.remove("field-valid");

        let error = input.parentElement.querySelector(".field-error");

        if (!error) {
            error = document.createElement("span");
            error.className = "field-error";
            input.insertAdjacentElement("afterend", error);
        }

        error.textContent = message;
    }

    function clearFieldError(input) {
        input.classList.remove("field-invalid");

        const error = input.parentElement.querySelector(".field-error");

        if (error) {
            error.remove();
        }
    }


    /* 6. BOOKING FORM VALIDATION */

    const bookingForms = ["bookingForm", "editBookingForm"]
        .map(function (id) { return document.getElementById(id); })
        .filter(Boolean);

    function syncBookingTimeSlots(form) {
        const dateInput = form.querySelector('input[name="booking_date"]');
        const timeInputs = Array.from(form.querySelectorAll('input[type="radio"][name="booking_time"]'));
        if (!dateInput || !timeInputs.length) return;
        const isToday = dateInput.value === localToday;
        const originalDate = form.dataset.originalDate || "";
        const originalTime = form.dataset.originalTime || "";
        const now = new Date();
        const currentMinutes = now.getHours() * 60 + now.getMinutes();
        timeInputs.forEach(function (input) {
            const match = (input.value || "").match(/^(\d{2}):(\d{2})$/);
            if (!match) return;
            const slotMinutes = Number(match[1]) * 60 + Number(match[2]);
            const elapsedToday = isToday && slotMinutes <= currentMinutes;
            const keepOriginal = input.checked
                && originalDate && originalTime
                && dateInput.value === originalDate
                && input.value === originalTime;
            const shouldDisable = elapsedToday && !keepOriginal;
            input.disabled = shouldDisable;
            const option = input.closest('.slot-option');
            if (option) option.classList.toggle('is-disabled', shouldDisable);
            if (shouldDisable && input.checked) input.checked = false;
        });
    }

    bookingForms.forEach(function (bookingForm) {
        const dateInput = bookingForm.querySelector('input[name="booking_date"]');
        if (dateInput) {
            dateInput.addEventListener('change', function () { syncBookingTimeSlots(bookingForm); });
            dateInput.addEventListener('input', function () { syncBookingTimeSlots(bookingForm); });
        }
        syncBookingTimeSlots(bookingForm);
        bookingForm.addEventListener("submit", function (event) {
            let isValid = true;

            const service = bookingForm.querySelector(
                'select[name="service"]'
            );

            const date = bookingForm.querySelector(
                'input[name="booking_date"]'
            );

            const timeInputs = Array.from(bookingForm.querySelectorAll('[name="booking_time"]'));
            const timeField = timeInputs[0] || null;

            const phone = bookingForm.querySelector(
                'input[name="phone"]'
            );

            const address = bookingForm.querySelector(
                '[name="address"]'
            );

            [service, date, phone, address].forEach(function (field) {
                if (!field) return;

                clearFieldError(field);

                if (!field.value.trim()) {
                    showFieldError(field, "This field is required.");
                    isValid = false;
                }
            });

            if (timeInputs.length) {
                const slotFieldset = timeField ? timeField.closest(".slot-fieldset") : null;
                if (slotFieldset) slotFieldset.classList.remove("field-invalid");
                const existingErr = slotFieldset ? slotFieldset.querySelector(".field-error") : null;
                if (existingErr) existingErr.remove();
                const selectedTime = timeInputs.find(function (input) { return input.checked || (input.type !== "radio" && input.value); });
                if (!selectedTime) {
                    if (slotFieldset) {
                        const err = document.createElement("div");
                        err.className = "field-error";
                        err.textContent = "Please select a preferred time slot.";
                        slotFieldset.appendChild(err);
                        slotFieldset.classList.add("field-invalid");
                    } else if (timeField) {
                        showFieldError(timeField, "Please select a preferred time slot.");
                    }
                    isValid = false;
                } else if (date && date.value === localToday) {
                    const match = (selectedTime.value || "").match(/^(\d{2}):(\d{2})$/);
                    if (match) {
                        const now = new Date();
                        const mins = Number(match[1]) * 60 + Number(match[2]);
                        const current = now.getHours() * 60 + now.getMinutes();
                        if (mins <= current) {
                            if (slotFieldset) {
                                const err = document.createElement("div");
                                err.className = "field-error";
                                err.textContent = "Please select a time slot that has not already passed today.";
                                slotFieldset.appendChild(err);
                                slotFieldset.classList.add("field-invalid");
                            }
                            isValid = false;
                        }
                    }
                }
            }

            if (date && date.value && date.value < localToday) {
                showFieldError(date, "Please choose today or a future date.");
                isValid = false;
            }

            if (phone && phone.value.trim()) {
                const digits = phone.value.replace(/\D/g, "");

                if (digits.length < 10 || digits.length > 15) {
                    showFieldError(
                        phone,
                        "Enter a valid contact number."
                    );
                    isValid = false;
                }
            }

            if (address && address.value.trim().length < 10) {
                showFieldError(
                    address,
                    "Please enter a more complete address."
                );
                isValid = false;
            }

            if (!isValid) {
                event.preventDefault();

                const firstInvalid = bookingForm.querySelector(
                    ".field-invalid"
                );

                if (firstInvalid) {
                    if (firstInvalid.matches(".slot-fieldset")) {
                        const firstInput = firstInvalid.querySelector('input[name="booking_time"]');
                        if (firstInput) firstInput.focus();
                    } else {
                        firstInvalid.focus();
                    }
                }
            } else if (bookingForm.id === "bookingForm") {
                return window.confirm(
                    "Submit this booking with the selected details?"
                );
            }
        });
    });

    /* Single authoritative frontend slot controller. booking-checkout.js
       calls this; it does not maintain a second slot-disabling implementation. */
    window.HomefixBookingSlots = {
        sync: function (form) {
            if (form) syncBookingTimeSlots(form);
        }
    };

    /* 7. LIVE DESCRIPTION CHARACTER COUNTER */

    const descriptionFields = document.querySelectorAll(
        'textarea[name="description"], textarea[name="message"]'
    );

    descriptionFields.forEach(function (field) {
        const counter = document.createElement("div");
        counter.className = "character-counter";

        field.insertAdjacentElement("afterend", counter);

        function updateCounter() {
            counter.textContent =
                field.value.length + " characters entered";
        }

        field.addEventListener("input", updateCounter);
        updateCounter();
    });


    /* 8. CUSTOMER BOOKING CANCELLATION CONFIRMATION */

    const cancelForms = document.querySelectorAll(
        ".cancel-booking-form, .delete-booking-form"
    );

    cancelForms.forEach(function (form) {
        form.addEventListener("submit", function (event) {
            const confirmed = window.confirm(
                form.matches(".delete-booking-form")
                    ? "Are you sure you want to delete this booking?"
                    : "Are you sure you want to cancel this booking?"
            );

            if (!confirmed) {
                event.preventDefault();
            }
        });
    });


    /* 9. ADMIN SERVICE DELETION CONFIRMATION */

    const deleteForms = document.querySelectorAll(
        ".delete-service-form"
    );

    deleteForms.forEach(function (form) {
        form.addEventListener("submit", function (event) {
            const confirmed = window.confirm(
                "Are you sure you want to delete this service?"
            );

            if (!confirmed) {
                event.preventDefault();
            }
        });
    });


    /* 10. ADMIN BOOKING STATUS UPDATE CONFIRMATION */

    const statusForms = document.querySelectorAll(
        ".booking-status-update-form"
    );

    statusForms.forEach(function (form) {
        form.addEventListener("submit", function (event) {
            const confirmed = window.confirm(
                "Do you want to update this booking status?"
            );

            if (!confirmed) {
                event.preventDefault();
            }
        });
    });


    /* 11. CONTACT FORM CONFIRMATION */

    const contactForm = document.getElementById("contactForm");

    if (contactForm) {
        contactForm.addEventListener("submit", function (event) {
            if (!contactForm.checkValidity()) {
                event.preventDefault();
                contactForm.reportValidity();
                return;
            }

            const confirmed = window.confirm(
                "Are you sure you want to submit this message?"
            );

            if (!confirmed) {
                event.preventDefault();
            }
        });
    }


    /* 12. LIVE SERVICE PRICE PREVIEW ON SERVICE FORM */

    const serviceForm = document.getElementById("serviceForm");

    if (serviceForm) {
        const priceInput = serviceForm.querySelector(
            'input[name="price"]'
        );

        if (priceInput) {
            const preview = document.createElement("div");
            preview.className = "price-preview";

            priceInput.insertAdjacentElement("afterend", preview);

            function updatePricePreview() {
                const price = Number(priceInput.value);

                if (priceInput.value.trim() === "" ||
                    !Number.isFinite(price) ||
                    price < 0) {
                    preview.textContent = "Enter a valid service price.";
                } else {
                    preview.textContent =
                        "Service price preview: ₹" + price.toFixed(2);
                }
            }

            priceInput.addEventListener("input", updatePricePreview);
            updatePricePreview();
        }
    }


    /* 13. PROFILE IMAGE PREVIEW */

    const profilePictureInput = document.getElementById("id_profile_picture");
    if (profilePictureInput) {
        profilePictureInput.addEventListener("change", function () {
            const file = profilePictureInput.files[0];
            const nameEl = document.getElementById("profile-file-name");
            if (nameEl) nameEl.textContent = file ? file.name : "No file selected";
            if (!file) return;
            const reader = new FileReader();
            reader.onload = function (event) {
                const preview = document.getElementById("profileImagePreview");
                if (!preview) return;
                if (preview.tagName.toLowerCase() === "img") {
                    preview.src = event.target.result;
                    preview.alt = "Selected profile photograph preview";
                    return;
                }
                const img = document.createElement("img");
                img.id = "profileImagePreview";
                img.className = "hf-profile-photo";
                img.alt = "Selected profile photograph preview";
                img.src = event.target.result;
                preview.replaceWith(img);
            };
            reader.readAsDataURL(file);
        });
    }


    /* 14. AUTOMATIC ALERT DISMISSAL */

    const alerts = document.querySelectorAll(".alert");

    alerts.forEach(function (alertBox) {
        const closeButton = alertBox.querySelector(".alert-close");

        if (closeButton) {
            closeButton.addEventListener("click", function () {
                alertBox.remove();
            });
        }
    });


    /* 21. CLOSE MOBILE MENU AFTER NAVIGATION */

    if (menuToggle && navLinks && setMobileMenu) {
        navLinks.querySelectorAll("a").forEach(function (link) {
            link.addEventListener("click", function () {
                setMobileMenu(false);
            });
        });
    }

});
