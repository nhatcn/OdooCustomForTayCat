/** @odoo-module **/

document.addEventListener("DOMContentLoaded", () => {
    const toggleBtn = document.querySelector(".o_ce_toggle_pw");
    const pwInput = document.querySelector(".o_ce_password_input");
    if (toggleBtn && pwInput) {
        toggleBtn.addEventListener("click", () => {
            const isHidden = pwInput.type === "password";
            pwInput.type = isHidden ? "text" : "password";
            const icon = toggleBtn.querySelector("i");
            if (icon) {
                icon.classList.toggle("fa-eye", !isHidden);
                icon.classList.toggle("fa-eye-slash", isHidden);
            }
        });
    }
});
