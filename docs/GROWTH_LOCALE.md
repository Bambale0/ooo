# GROWTH-04: English web journey

The public directory now serves English at `/models?lang=en`; the legacy
`/price` and `/prices` aliases honor the same query. Unqualified links retain
the prior Russian default. The translated catalog and Russian catalog use
the same tariff rows, exact RUB prices, model IDs and endpoints. The canonical
URL is `/models` for Russian and `/models?lang=en` for English; each declares
the reciprocal language variants.

Catalog labels, billing units, modes requiring product explanation, filter
controls, empty states and docs links are covered. Public model and category
pages also honor the explicit language. Their links, headings, model examples,
pricing, metadata and applicable anonymous calls to action preserve English.
Shared model contract limits, signed-in playground, downloadable instructions,
signup, cabinet, checkout, legal copy and locale persistence across
authentication remain follow-up work for #263. Legacy Russian content included
on English pages is language-marked; downloadable copy is labeled Russian.
