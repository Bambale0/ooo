(() => {
    const controls = document.getElementById("site-analytics");
    const registration = document.getElementById("registration-success");
    const counter = Number((controls || registration)?.dataset.counter);
    if (!counter || location.hostname !== "api.xn--e1aikcel5c5a.online") return;

    const choiceKey = "neuronych.analytics.v1";
    let active = false;
    let choice;
    try {
        choice = localStorage.getItem(choiceKey);
    } catch {
        return;
    }

    function startAnalytics() {
        if (active) return;
        active = true;
        window.ym ||= function () {
            (window.ym.a ||= []).push(arguments);
        };
        window.ym.l = Date.now();
        const tag = document.createElement("script");
        tag.async = true;
        tag.referrerPolicy = "no-referrer";
        tag.src = `https://mc.yandex.ru/metrika/tag.js?id=${counter}`;
        document.head.append(tag);

        const current = new URL(location.pathname, location.origin);
        const params = new URLSearchParams(location.search);
        for (const key of ["yclid", "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term"]) {
            const value = params.get(key);
            if (value) current.searchParams.set(key, value);
        }
        window.ym(counter, "init", { defer: true, webvisor: false, clickmap: false, trackLinks: false });
        window.ym(counter, "hit", current.href, { referer: document.referrer ? new URL(document.referrer).origin : "" });
    }

    if (registration) {
        const openCabinet = () => location.replace(registration.href);
        if (choice !== "allow") {
            openCabinet();
            return;
        }
        startAnalytics();
        window.ym(counter, "reachGoal", "registration_success", {}, openCabinet);
        return;
    }

    controls.hidden = false;
    controls.open = choice === null;
    controls.toggleAttribute("data-analytics-prompt", choice === null);
    if (choice === "allow") startAnalytics();
    controls.addEventListener("click", (event) => {
        const next = event.target.closest("button[data-analytics-choice]")?.dataset.analyticsChoice;
        if (!next) return;
        try {
            localStorage.setItem(choiceKey, next);
        } catch {
            return;
        }
        controls.open = false;
        controls.removeAttribute("data-analytics-prompt");
        if (next === "allow") startAnalytics();
        if (next === "decline" && active) location.reload();
    });
})();
