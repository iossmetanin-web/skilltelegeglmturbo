# Telegram AI Master

An enterprise-grade Agent Skill for AI coding agents that builds production Telegram bots with **aiogram 3.x** and **LLM integration**.

This is not a template repository. It is a **knowledge base** — a set of rules, patterns, and architectural guidance that teaches any AI coding agent (Claude Code, Codex, Cursor, Windsurf) to consistently produce high-quality Telegram bot code.

## What This Skill Enforces

- **Clean Architecture** with strict layer boundaries and dependency direction
- **aiogram 3.x best practices** — routers, middleware, FSM, magic filters, CallbackData factories
- **LLM integration** — provider abstraction, streaming, conversation memory, tool calling
- **Production infrastructure** — PostgreSQL (SQLAlchemy async), Redis (FSM, caching, rate limiting), Docker, CI/CD
- **Engineering discipline** — type hints, async everywhere, dependency injection (Dishka), structured logging, comprehensive testing

## Repository Structure

```
telegram-ai-master/
├── SKILL.md                 # Core skill — the rules AI agents follow
├── RESEARCH.md              # Analysis of 49 GitHub repositories that informed this skill
├── README.md                # This file
├── LICENSE                  # MIT
├── architecture/            # Deep-dive architectural documentation
│   ├── telegram-architecture.md
│   ├── aiogram-internals.md
│   ├── router-strategy.md
│   ├── middleware-system.md
│   ├── fsm-patterns.md
│   ├── llm-integration.md
│   ├── clean-architecture-telegram.md
│   ├── deployment.md
│   ├── testing-strategy.md
│   └── cqrs-and-events.md
├── rules/                   # Coding standards and checklists
│   ├── coding-standards.md
│   ├── anti-patterns.md
│   ├── security-checklist.md
│   ├── naming-conventions.md
│   └── git-strategy.md
├── patterns/                # Reusable design patterns with code
│   ├── repository-pattern.md
│   ├── unit-of-work.md
│   ├── dependency-injection.md
│   ├── middleware-patterns.md
│   ├── view-model-pattern.md
│   └── observer-pattern.md
├── examples/                # Production-grade code examples
│   ├── project-skeleton.py
│   ├── handler-with-service.py
│   ├── middleware-chain.py
│   ├── fsm-onboarding.py
│   ├── group-chat-bot.py
│   ├── llm-chat-bot.py
│   ├── repository-with-uow.py
│   ├── docker-compose-reference.yml
│   ├── test-handler-example.py
│   └── alembic-async-setup.md
├── templates/               # Copy-paste project scaffolding
│   ├── pyproject.toml
│   ├── dockerfile
│   ├── github-actions-ci.yml
│   ├── migration-template.py
│   └── config-template.py
├── checklists/              # Verification checklists
│   ├── production-checklist.md
│   ├── code-review-checklist.md
│   └── release-checklist.md
├── prompts/                 # LLM prompt engineering
│   ├── system-prompt-library.md
│   ├── prompt-engineering-guide.md
│   └── conversation-design.md
└── references/              # External references and further reading
    └── recommended-reading.md
```

## How to Use

### With Claude Code

```bash
claude
/install-skill https://github.com/your-username/skilltelegeglmturbo
```

### With Codex

```bash
npx skills add https://github.com/your-username/skilltelegeglmturbo
```

### Manual Installation

Copy `SKILL.md` into your project root or paste its contents into your AI coding agent's instructions.

### Quick Start

After installation, tell your agent:

> "Build a Telegram bot using aiogram 3.x with LLM-powered chat, user registration, and conversation history stored in PostgreSQL."

The skill will guide the agent to produce code that follows all architectural rules automatically.

## What Makes This Different

| Aspect | Typical AI Output | With This Skill |
|--------|------------------|-----------------|
| Architecture | Flat handlers with logic in callbacks | Clean Architecture with layered separation |
| Database | Raw SQL or global session | Repository pattern with async SQLAlchemy + UoW |
| LLM calls | Hardcoded OpenAI, no error handling | Provider abstraction, streaming, retry, memory |
| State management | MemoryStorage (breaks on restart) | Redis-backed FSM with cleanup strategies |
| Testing | No tests or mocked everything | Unit tests with fakes, integration tests, MockedBot E2E |
| Deployment | No Docker or broken Dockerfile | Multi-stage Docker with healthchecks and CI/CD |
| Configuration | Scattered env reads | Centralized Pydantic BaseSettings with SecretStr |

## Tech Stack

| Layer | Choice |
|-------|--------|
| Telegram framework | aiogram 3.x |
| DI container | Dishka |
| Database | PostgreSQL via SQLAlchemy 2.0 (async) |
| Migrations | Alembic (async) |
| Cache/FSM | Redis |
| LLM providers | OpenAI, Anthropic, OpenRouter |
| HTTP client | httpx |
| Formatting | ruff |
| Type checking | mypy (strict) |
| Testing | pytest + pytest-asyncio |
| Containers | Docker + Docker Compose |
| CI/CD | GitHub Actions |

## Research Foundation

This skill was built on systematic analysis of **49 high-quality GitHub repositories** spanning aiogram templates, Agent Skills specifications, Python architecture patterns, LLM SDKs, and production infrastructure. The full analysis is documented in [`RESEARCH.md`](RESEARCH.md).

## License

MIT