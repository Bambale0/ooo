# GROWTH-04: English web journey

The public directory now serves English at `/models?lang=en`; the legacy
`/price` and `/prices` aliases honor the same query. Unqualified links retain
the prior Russian default. The translated catalog and Russian catalog use
the same tariff rows, exact RUB prices, model IDs and endpoints. The canonical
URL is `/models` for Russian and `/models?lang=en` for English; each declares
the reciprocal language variants.

Catalog labels, billing units, modes requiring product explanation, filter
controls, empty states and docs links are covered. Dedicated model pages
and their embedded playground are not translated by this slice; relevant
links declare Russian. Category filtering remains available in the catalog.
Separate localized category URLs, signup, cabinet, checkout, legal copy
and locale persistence across authentication are follow-up work for #263.
