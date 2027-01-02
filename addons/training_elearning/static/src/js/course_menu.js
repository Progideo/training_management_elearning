// The course menu scrolls on its own: keep the current activity in view.
function showCurrent() {
    const menu = document.querySelector(".o_learning_menu");
    const current = menu?.querySelector(".o_learning_menu_items .o_current");
    if (!current) {
        return;
    }
    const frame = menu.getBoundingClientRect();
    const row = current.getBoundingClientRect();
    if (menu.scrollHeight > menu.clientHeight && row.bottom > frame.top + menu.clientHeight) {
        menu.scrollTop += row.top - frame.top - menu.clientHeight / 2;
    }
}
if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", showCurrent);
} else {
    showCurrent();
}
