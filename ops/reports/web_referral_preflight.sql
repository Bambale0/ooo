-- GROWTH-03. Aggregate-only migration preflight; run on a read-only replica or snapshot.
WITH attribution_map AS (
    SELECT a.referred_telegram_id, a.referrer_partner_id,
           CASE
               WHEN a.referred_partner_id IS NOT NULL AND
                    (p.id IS NULL OR a.referred_partner_id <> p.id) THEN 'identity_conflict'
               WHEN p.id IS NOT NULL AND occupied.id IS NOT NULL AND occupied.id <> a.id
                    THEN 'canonical_collision'
               WHEN a.referred_partner_id IS NOT NULL THEN 'already_canonical'
               WHEN p.id IS NOT NULL THEN 'safe_backfill'
               ELSE 'legacy_only'
           END AS classification
    FROM referral_attributions AS a
    LEFT JOIN partners AS p ON p.telegram_id = a.referred_telegram_id
    LEFT JOIN referral_attributions AS occupied ON occupied.referred_partner_id = p.id
),
commission_map AS (
    SELECT CASE WHEN c.kind IN ('api_topup', 'api_topup_refund', 'development_order')
                THEN c.kind ELSE 'other' END AS event_kind,
           CASE
               WHEN a.classification IN ('identity_conflict', 'canonical_collision') THEN 'manual_review'
               WHEN a.classification IN ('already_canonical', 'safe_backfill') THEN 'unambiguous_partner'
               WHEN a.classification IS NULL AND p.id IS NOT NULL THEN 'attribution_missing'
               ELSE 'legacy_only'
           END AS classification
    FROM referral_commissions AS c
    LEFT JOIN attribution_map AS a ON a.referred_telegram_id = c.referred_telegram_id
    LEFT JOIN partners AS p ON p.telegram_id = c.referred_telegram_id
)
SELECT 'attributions.' || classification AS metric, COUNT(*) AS row_count
FROM attribution_map GROUP BY classification
UNION ALL
SELECT 'attributions.direct_or_invalid', COUNT(*)
FROM attribution_map WHERE referrer_partner_id IS NULL
UNION ALL
SELECT 'commissions.' || event_kind || '.' || classification, COUNT(*)
FROM commission_map GROUP BY event_kind, classification
UNION ALL
SELECT 'partners.without_telegram', COUNT(*) FROM partners WHERE telegram_id IS NULL
ORDER BY metric;
