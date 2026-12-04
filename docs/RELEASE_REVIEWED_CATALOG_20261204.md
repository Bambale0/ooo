# Scoped publication of live-reviewed models

Catalog revision: e227250750c791d1. The release manifest is intentionally
limited to 28 previously reconciled native provider smokes: 21 text models,
four image models, three video models. All seven Claude cache schedules have
separate cache-creation/read regression fixtures. Magi requires the completed
smoke review PR; publication blockers always take precedence.

After the protected production schema migration, exact-revision CI/CD and
live readiness have succeeded, run inside the deployed application:

```sh
python -m app.catalog.release_reviewed_20261204
```

This dry run rolls back each model transaction. Review the report. To commit
only the models that pass every check, pass `--apply --revision <deployed SHA>`.
The command checks the exact provider revision and each live contract, all
procurement rows and partner snapshot coverage, current FX, native docs,
existing disabled capabilities, and the normal enable gate. It can add a
missing hourly Claude price by the independently verified multiplier, using
the existing input tariff and standard cohort publication logic. Explicitly
advertised zero-cost token dimensions are provisioned at zero through the
existing free-rate gate. It never
changes existing retail rates or historical charges, deletes rows, or enables
unreviewed or provider-blocked models. Extra price dimensions require separate
review. Each model commits atomically; failed models roll back without affecting
the others. Reruns do not duplicate activation or price variants.

The provider smoke evidence does not substitute for a client-authenticated
production end-to-end generation. Verify the public catalog, account catalog,
playground controls and gateway settlement after publication. This command does
not dispatch a deployment, apply migrations, or submit paid requests.

## Follow-up provider revision

Live catalog revision `935ba1be1da55345` still contains 70 models and all
original release-manifest contracts except Magi 2 match the reviewed endpoint, category
and complete procurement exactly. Magi 2 now advertises USD 0.068/second;
the confirmed previous smoke used USD 0.072/second. It remains blocked by
the per-model comparison until the new rate is reconciled. The explicit
live-revision allowlist does not bypass any individual price, docs, routing,
smoke or cohort checks. Other changed models remain outside this release.

## Additional image smoke evidence

Against catalog 935ba1be1da55345: GPT Image 2.6 Flare and Sunburst both
returned valid 2160x2160 image bytes for a single 4K low-quality request,
with exactly one provider request and USD 0.015 cost each. Seedream 5.0 Flash
returned a valid 1088x1088 1K image, one request, USD 0.009. Their full
procurement schedules match the reviewed contracts. All three join the
explicit manifest, subject to complete production price and route checks.
