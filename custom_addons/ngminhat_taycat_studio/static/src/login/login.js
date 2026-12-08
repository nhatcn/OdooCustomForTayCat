/** @odoo-module **/

// Frontend assets on /web/login are lazy-loaded after DOMContentLoaded,
// so bind delegated handlers directly on document when this module evaluates.
document.addEventListener("click", (ev) => {
    const toggleBtn = ev.target.closest(".o_ce_toggle_pw");
    if (!toggleBtn) {
        return;
    }
    ev.preventDefault();
    const wrap = toggleBtn.closest(".o_ce_input_wrap") || toggleBtn.parentElement;
    const pwInput = wrap && wrap.querySelector(".o_ce_password_input, input[name='password']");
    if (!pwInput) {
        return;
    }
    const isHidden = pwInput.type === "password";
    pwInput.type = isHidden ? "text" : "password";
    toggleBtn.setAttribute("aria-pressed", String(isHidden));
    const icon = toggleBtn.querySelector("i");
    if (icon) {
        icon.classList.toggle("fa-eye", !isHidden);
        icon.classList.toggle("fa-eye-slash", isHidden);
    }
});

// Track pointer smoothly across the Liquid Glass card for cursor specular refraction.
let rafId = 0;
let nextGx = "50%";
let nextGy = "18%";
let activeCard = null;

function flushSpecular() {
    rafId = 0;
    if (activeCard && activeCard.isConnected) {
        activeCard.style.setProperty("--gx", nextGx);
        activeCard.style.setProperty("--gy", nextGy);
    }
}

document.addEventListener("pointermove", (ev) => {
    if (ev.pointerType && ev.pointerType !== "mouse") {
        return;
    }
    const card = ev.target.closest(".o_ce_login_card");
    if (!card) {
        if (activeCard) {
            activeCard.classList.remove("is-hovered");
            activeCard = null;
        }
        return;
    }
    if (activeCard !== card) {
        if (activeCard) {
            activeCard.classList.remove("is-hovered");
        }
        activeCard = card;
        activeCard.classList.add("is-hovered");
    }
    const rect = card.getBoundingClientRect();
    nextGx = `${Math.round(ev.clientX - rect.left)}px`;
    nextGy = `${Math.round(ev.clientY - rect.top)}px`;
    if (!rafId) {
        rafId = window.requestAnimationFrame(flushSpecular);
    }
});

document.addEventListener("pointerleave", () => {
    if (activeCard) {
        activeCard.classList.remove("is-hovered");
        activeCard = null;
    }
});
