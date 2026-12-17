// The poster panel's "›" affordance looks tappable, so it is: clicking it
// scrolls the card's horizontal panel strip to the details panel, and the
// "‹ Cartaz" button in the details panel scrolls back. Swiping still works
// exactly as before; this only adds the click path people already try.
document.addEventListener("click", (event) => {
    const button = event.target.closest(
        '[data-function="reels-panel-next"], [data-function="reels-panel-back"]'
    );
    if (!button) return;

    const panels = button.closest(".reels-card-panels");
    if (!panels) return;

    const toDetails = button.dataset.function === "reels-panel-next";
    const reducedMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    ).matches;

    panels.scrollTo({
        left: toDetails ? panels.clientWidth : 0,
        behavior: reducedMotion ? "auto" : "smooth",
    });
});
