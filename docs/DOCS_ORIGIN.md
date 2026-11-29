# Public reference URL

- Public reference: https://xn--e1aikcel5c5a.online/docs (нейроныч.online/docs).
- API requests and account workflows: unchanged API origin.
- Set `PUBLIC_DOCS_URL=https://xn--e1aikcel5c5a.online/docs` in the production environment; unset uses local API-origin URLs. Existing API-host /docs and /guide still work.
- Separate documentation sitemap: https://xn--e1aikcel5c5a.online/docs/sitemap.xml. API sitemap lists API-origin URLs only.
- Existing host: the apex virtual host is owned by a different service; add the exact routes in nginx/existing_host_docs.conf inside that HTTPS server, do not replace the root proxy or install standalone nginx/production.conf. Preserve its previous Swagger at /swagger and existing /openapi.json. Validate with nginx -t, reload (not restart), smoke apex home, /docs, /swagger, public assets, model PDF and Markdown, and API readiness. Roll back by restoring the prior vhost file and reloading.
- Old docs subdomain has no DNS record on the existing host; no DNS change or redirect from that unavailable host is claimed.
