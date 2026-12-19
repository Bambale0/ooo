"""Regression cases for the read-only GROWTH-03 migration preflight."""

import sqlite3
import unittest
from pathlib import Path


class ReferralPreflightTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE partners (id TEXT PRIMARY KEY, telegram_id TEXT UNIQUE);
            CREATE TABLE referral_attributions (
                id TEXT PRIMARY KEY, referred_partner_id TEXT UNIQUE,
                referred_telegram_id TEXT UNIQUE, referrer_partner_id TEXT
            );
            CREATE TABLE referral_commissions (
                referred_telegram_id TEXT, kind TEXT, amount_rub NUMERIC
            );
            INSERT INTO partners VALUES ('owner', '1'), ('a', '2'), ('b', '3'),
                ('c', '4'), ('web', NULL), ('d', '5'), ('x', '6');
            INSERT INTO referral_attributions VALUES
                ('already', 'a', '2', 'owner'),
                ('move', NULL, '3', 'owner'),
                ('no_code', NULL, '4', NULL),
                ('not_registered', NULL, '99', 'owner'),
                ('wrong_identity', 'd', '6', 'owner'),
                ('collision', NULL, '5', 'owner');
            INSERT INTO referral_commissions VALUES
                ('2', 'api_topup', 7), ('3', 'api_topup', 14),
                ('3', 'api_topup_refund', -7), ('99', 'development_order', 100),
                ('5', 'api_topup', 21), ('6', 'development_order', 200);
        """)
        self.db.execute("PRAGMA query_only = ON")

    def test_only_unambiguous_links_are_backfill_candidates(self):
        sql = (Path(__file__).resolve().parents[1] / "ops/reports/web_referral_preflight.sql").read_text()
        counts = dict(self.db.execute(sql).fetchall())
        self.assertEqual(counts["attributions.safe_backfill"], 2)
        self.assertEqual(counts["attributions.legacy_only"], 1)
        self.assertEqual(counts["attributions.identity_conflict"], 1)
        self.assertEqual(counts["attributions.canonical_collision"], 1)
        self.assertEqual(counts["attributions.direct_or_invalid"], 1)
        self.assertEqual(counts["commissions.api_topup.unambiguous_partner"], 2)
        self.assertEqual(counts["commissions.api_topup.manual_review"], 1)
        self.assertEqual(counts["commissions.api_topup_refund.unambiguous_partner"], 1)
        self.assertEqual(counts["commissions.development_order.legacy_only"], 1)
        self.assertEqual(counts["commissions.development_order.manual_review"], 1)
        self.assertEqual(counts["partners.without_telegram"], 1)
