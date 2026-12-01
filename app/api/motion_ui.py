"""Approved cinematic artwork and progressive HTML enhancements.

All assets are first-party static media. No model requests are made by this UI.
"""

MOTION_MEDIA = {
    "motion-hero.mp4": "video/mp4",
    "motion-transform.mp4": "video/mp4",
    "motion-chrome.mp4": "video/mp4",
    **{f"motion-{name}.webp": "image/webp" for name in (
        "hero-poster", "transform-poster", "chrome-poster",
        "ai-image-generation", "video-generation", "llm-text-models",
        "audio-speech", "code-api", "multimodal-tools", "neural-infrastructure", "mascot-portrait",
    )},
}
CATEGORY_ART = {
    "text": "llm-text-models",
    "llm": "llm-text-models",
    "image": "ai-image-generation",
    "video": "video-generation",
}


def artwork(name: str, *, lazy: bool = True) -> str:
    asset = f"motion-{name}.webp"
    if asset not in MOTION_MEDIA:
        raise ValueError("unapproved_motion_asset")
    loading = ' loading="lazy"' if lazy else ' fetchpriority="high"'
    return (
        f'<img src="/ui/{asset}" width="1000" height="1250"'
        f'{loading} decoding="async" alt="">'
    )


def hero_art(ru: bool) -> str:
    play = "Движение: включено" if ru else "Motion: on"
    replay = "Повторить заставку" if ru else "Replay intro"
    return (
        '<div class="hero-art motion-hero-art" aria-hidden="true">'
        '<img class="motion-legacy" src="/ui/neuronych.webp" width="473" height="1000" alt="">'
        '<picture class="motion-mobile-art">'
        '<source media="(max-width: 859px)" srcset="/ui/motion-mascot-portrait.webp">'
        '<img src="/ui/motion-hero-poster.webp" width="1280" height="720" fetchpriority="high" alt="">'
        '</picture>'
        '<video id="motion-hero" data-src="/ui/motion-hero.mp4" poster="/ui/motion-hero-poster.webp" '
        'preload="none" muted playsinline disablepictureinpicture tabindex="-1"></video>'
        '<canvas class="motion-pixel-field" aria-hidden="true"></canvas>'
        '</div><div class="motion-controls">'
        f'<button type="button" id="motion-play" data-motion-toggle aria-pressed="true" hidden>{play}</button>'
        f'<button type="button" id="motion-replay" hidden>{replay}</button></div>'
    )


def transform_scene(ru: bool) -> str:
    title = "Один API.<br>Разные формы." if ru else "One API.<br>Many forms."
    label = "Трансформация" if ru else "Transformation"
    hint = "Прокрутите, чтобы изменить форму" if ru else "Scroll to change its form"
    link = "Исследовать модели" if ru else "Explore models"
    play = "Движение: включено" if ru else "Motion: on"
    return (
        '<section class="motion-scroll" aria-labelledby="motion-story-title">'
        '<div class="motion-stage"><div class="motion-stage-visual" aria-hidden="true">'
        '<video id="motion-transform" data-src="/ui/motion-transform.mp4" '
        'poster="/ui/motion-transform-poster.webp" preload="none" muted playsinline '
        'disablepictureinpicture tabindex="-1"></video>'
        '<canvas class="motion-halftone" aria-hidden="true"></canvas></div>'
        '<div class="motion-stage-copy"><p class="eyebrow">01 / ' + label + '</p>'
        f'<h2 id="motion-story-title">{title}</h2><a class="button" href="#possibilities">{link} ↗</a>'
        '<button class="motion-local-control" type="button" data-motion-toggle '
        f'aria-pressed="true" hidden>{play}</button></div>'
        '<div class="motion-stage-index" aria-hidden="true"><span>01 — 03</span>'
        '<span class="motion-progress"></span>'
        f'<span class="motion-scroll-hint">{hint}</span></div></div></section>'
    )


def chrome_scene(ru: bool) -> str:
    headline = "Из идеи — в продукт." if ru else "From idea to product."
    play = "Движение: включено" if ru else "Motion: on"
    return (
        '<section class="motion-chrome" aria-label="Neironych">'
        '<video id="motion-chrome" data-src="/ui/motion-chrome.mp4" poster="/ui/motion-chrome-poster.webp" '
        'preload="none" muted playsinline loop disablepictureinpicture aria-hidden="true" tabindex="-1"></video>'
        f'<div><p class="eyebrow">02 / API</p><h2>{headline}</h2>'
        '<button class="motion-local-control" type="button" data-motion-toggle '
        f'aria-pressed="true" hidden>{play}</button>'
        '</div></section>'
    )
