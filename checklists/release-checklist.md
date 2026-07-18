# Release Checklist

> Follow these steps in order for every production release.

---

## Pre-Release

- [ ] All open PRs targeting this release are merged (or deferred with clear rationale)
- [ ] `CHANGELOG.md` is updated with version, date, and categorized changes (Added, Changed, Fixed, Removed)
- [ ] Version in `pyproject.toml` is bumped following SemVer (MAJOR.MINOR.PATCH)
- [ ] All CI checks pass on `main` (lint, typecheck, tests, coverage threshold)
- [ ] No `TODO` or `FIXME` comments remain for critical-path code in this release scope

## Migration Verification

- [ ] `alembic upgrade head` runs against a fresh database copy from production
- [ ] `alembic downgrade -1` runs cleanly
- [ ] `alembic upgrade head` re-applies successfully after downgrade
- [ ] Migration does not lock tables for longer than acceptable (check for `ALTER TABLE` on large tables)
- [ ] Data migrations (if any) are tested with production-scale data volume

## Build

- [ ] Docker image builds without warnings: `docker build -t bot:<version> .`
- [ ] Image is tagged with both version (`v1.2.3`) and `latest`
- [ ] Image size is reasonable (compare to previous release — investigate regressions >20%)
- [ ] Image runs and passes health check locally

## Staging Deployment

- [ ] Deploy image to staging environment
- [ ] Health check endpoint returns 200 within `start_period`
- [ ] Run smoke tests:
  - [ ] `/start` command responds
  - [ ] At least one LLM-powered query returns a valid response
  - [ ] Admin command executes successfully
  - [ ] FSM flow (if applicable) completes without error
- [ ] Check structured logs for unexpected warnings or errors
- [ ] Verify Sentry (or equivalent) is receiving events with correct tags

## Production Deployment

- [ ] Notify team in the release channel with version, changes summary, and ETA
- [ ] Deploy to production using the established pipeline
- [ ] Verify health check returns 200
- [ ] Run production smoke tests (same as staging)
- [ ] Monitor error rate in the first 15 minutes — compare to baseline
- [ ] Monitor LLM response latency — verify no regression

## Post-Release

- [ ] Git tag is created: `git tag v<version>` and pushed
- [ ] GitHub Release is published with changelog and artifacts
- [ ] Rollback procedure is confirmed: previous image tag is available and tested
- [ ] Monitoring dashboards show normal operation for at least 30 minutes
- [ ] Team is notified of successful deployment
- [ ] If issues are found: execute rollback, document incident, schedule hotfix