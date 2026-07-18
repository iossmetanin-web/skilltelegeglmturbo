# Git Strategy — telegram-ai-master

Conventional Commits + short-lived feature branches. CI enforces format and quality gates.

## 1. Branch Naming

| Type | Pattern | Example |
|------|---------|---------|
| Feature | `feat/{ticket}-{desc}` | `feat/TG-142-user-onboarding-flow` |
| Bugfix | `fix/{ticket}-{desc}` | `fix/TG-089-callback-parse-error` |
| Hotfix | `hotfix/{ticket}-{desc}` | `hotfix/TG-201-session-leak-fix` |
| Refactor | `refactor/{ticket}-{desc}` | `refactor/TG-050-extract-repos` |
| Release | `release/v{major}.{minor}.{patch}` | `release/v1.3.0` |

Lowercase + hyphens, max 60 chars, always include ticket number. Lifetime < 3 days.

## 2. Commit Message Format

```
<type>(<scope>): <subject>

[optional body]
[optional footer]
```

### Allowed Types

| Type | Purpose | Example |
|------|---------|---------|
| `feat` | New feature | `feat(payment): add stripe webhook handler` |
| `fix` | Bug fix | `fix(chat): resolve N+1 in history loading` |
| `refactor` | Neither fixes nor adds | `refactor(db): extract generic CRUD base` |
| `perf` | Performance | `perf(llm): cache system prompts in Redis` |
| `docs` | Documentation | `docs(api): add OpenAPI spec` |
| `test` | Tests | `test(subscription): add upgrade flow tests` |
| `chore` | Build/CI/deps | `chore(deps): bump aiogram to 3.15.0` |

### Allowed Scopes

`payment` · `chat` · `user` · `subscription` · `db` · `llm` · `bot` · `config` · `admin` · `deps` · `ci` · `docker`

### Rules

- Subject: max 72 chars, imperative mood, no period.
- Body: wrap at 99 chars, explain **why** not **what**.
- Breaking: footer `BREAKING CHANGE: ...` or `!` after type.

## 3. Bot-Specific Commit Examples

```
feat(payment): add subscription upgrade via inline keyboard
Introduces SubscriptionService.upgrade_to_pro() with atomic
balance debit. Handlers delegate to service and render VM.
Closes TG-142

fix(chat): prevent callback data exceeding 64-byte limit
CallbackData classes now use compact field names (n instead of
page_number). Added unit test verifying encoded length.
Fixes TG-089

security(bot): validate deep-link payload with regex
Rejects payloads containing special characters.
Closes TG-201

perf(llm): implement sliding-window token caching
Caches identical prompt+system combinations. 24h TTL.
Reduces API costs ~30% for repetitive queries.
```

## 4. Pull Request Template

```markdown
## Summary
<!-- 1-2 sentences -->
## Type
- [ ] feat  - [ ] fix  - [ ] refactor  - [ ] security  - [ ] chore
## Security Review
- [ ] No secrets  - [ ] Input validated  - [ ] CallbackData typed  - [ ] Rate limited
## Related Issues
Closes TG-XXX
```

## 5. Branch Protection

| Rule | Setting |
|------|---------|
| `main` push | Disabled — PRs only |
| Required checks | `lint`, `type-check`, `unit-tests`, `security-scan` |
| Reviews | 1 approval (2 for `db/`, `security/`, `bot/`) |
| Merge strategy | Squash merge (single conventional commit on `main`) |
| Stale branches | Auto-delete 7 days after merge |

## 6. Release Process

### Semantic Versioning

| Change | Bump | Example |
|--------|------|---------|
| New feature (backward-compatible) | Minor | `1.2.0` → `1.3.0` |
| Bug fix | Patch | `1.3.0` → `1.3.1` |
| Breaking schema/API change | Major | `1.3.0` → `2.0.0` |

### Release Steps

| Step | Action |
|------|--------|
| 1 | Branch `release/v1.3.0` from `main`, update `pyproject.toml` |
| 2 | Generate changelog (collate PRs, note `BREAKING CHANGE`s) |
| 3 | Run `just test-all` — all green |
| 4 | Run security checklist (`rules/security-checklist.md`) — all 14 pass |
| 5 | Squash merge to `main`, tag `v1.3.0`, push tags |
| 6 | Deploy, smoke test (`/start` and `/help` respond) |

### Hotfix Process

1. Branch `hotfix/TG-XXX-...` from `main`
2. Fix, test, open PR against `main`
3. Merge, tag as `v{current}.patch`, deploy immediately