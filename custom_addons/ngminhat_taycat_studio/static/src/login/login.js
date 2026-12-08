/** @odoo-module **/

// Frontend assets on /web/login are lazy-loaded after DOMContentLoaded,
// so bind a delegated click handler immediately when this module loads.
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
