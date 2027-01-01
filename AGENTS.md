# AGENTS.md - Agent Development Guidelines

## Quick Reference

- [1. Core Mandates & Rules](#1-core-mandates--rules)
  - [1.1. Non-negotiables (Forbidden Rules)](#11-non-negotiables-forbidden-rules)
  - [1.2. Knowledge Architecture](#12-knowledge-architecture)
- [2. Technology Stack](#2-technology-stack)
- [3. Development Workflows](#3-development-workflows)
  - [3.1. Issue-Driven Development (IDD)](#31-issue-driven-development-idd)
  - [3.2. Specification Document Creation Process](#32-specification-document-creation-process)
  - [3.3. Test-Driven Development (TDD)](#33-test-driven-development-tdd)
- [4. Issue Management Guidelines](#4-issue-management-guidelines)
- [5. Commit Guidelines](#5-commit-guidelines)
- [6. Development Logs](#6-development-logs)
- [7. CI/CD Pipeline](#7-ci-cd-pipeline-githubworkflows-ciyml)
- [8. Project Architecture & Map](#8-project-architecture--map)
- [9. Operational Guidelines](#9-operational-guidelines)
  - [9.1. Git Management and .gitignore](#91-git-management-and-gitignore)
  - [9.2. Tooling and Version Management](#92-tooling-and-version-management)
  - [9.3. Quick Reference Maintenance](#93-quick-reference-maintenance)
- [10. Playwright Browser Automation Tasks](#10-playwright-browser-automation-tasks)
- [11. Self-Reflection and Self-Correction](#11-self-reflection-and-self-correction)

## 1. Core Mandates & Rules

### 1.1. Non-negotiables (Forbidden Rules)
These rules are the "Constitution" of the project. AI agents must adhere to them strictly. Violation is considered a task failure.

- **Language Policy**: All development logs (`development_logs/`), thinking processes, and reporting to the user MUST be in **Japanese**.
- **Test-First Mandate**: Never modify production code (`src/`, `scripts/`, etc.) without adding or updating corresponding tests (unit, integration, or E2E).
- **Strict Dependency Management**: Never use a library not listed in `package.json` or `pyproject.toml`. Propose additions to the user and obtain approval first.
- **No Silent Failures**: Never ignore errors from shell commands or programs. Analyze, report, and halt if necessary.
- **Strict Scope Adherence**: Never perform work outside the scope defined in `docs/issues/[ID]/`. Record discoveries as new issues instead of implementing them immediately.
- **Prefer Automation**: Always prefer automating repetitive tasks (refactoring, file moves, cleanup) via scripts instead of manual execution.
- **No Hardcoded Secrets**: Use environment variables or credentials files. Never commit `.env` or API keys.

### 1.2. Knowledge Architecture
Intelligence in this workspace is managed in a hierarchical structure. Always refer to higher-level documents as the "Source of Truth."

1.  **Project Management (GitHub Issues)**: The Single Source of Truth for tasks, status, and project-level decisions.
2.  **Universal Guidelines (`AGENTS.md`)**: This file. Global rules, architecture principles, and forbidden actions.
3.  **Task Specifications (`docs/issues/[ID]/`)**: Task-specific "Blueprints" (`requirements.md`, `design.md`, `tasks.md`) that detail the implementation of a GitHub Issue.
4.  **Audit Logs (`development_logs/`)**: The "Resume" of decisions. Historical context for *why* things were done.

```mermaid
graph TD
    subgraph "Source of Truth"
        GHI[GitHub Issues]
    end

    subgraph "Execution Layer"
        APP[Applications / Agents]
    end

    subgraph "Knowledge Layer"
        AGENTS[AGENTS.md: Principles]
        ISS[docs/issues/ID/: Blueprints]
        LOGS[development_logs/: Session History]
    end

    GHI --> ISS
    AGENTS --> ISS
    ISS --> APP
    LOGS -.-> ISS
```

## 2. Technology Stack

(Refer to [README.md](./README.md) for the specific versions and setup commands.)

- **Language**: TypeScript (pnpm), Python (Poetry)
- **UI Automation**: Playwright (`@playwright/test`)
- **Monorepo**: pnpm workspaces
- **CI/CD**: GitHub Actions

## 3. Development Workflows

### 3.1. Issue-Driven Development (IDD)
All work is managed through **GitHub Issues**.

0.  **Sync `main`**: Ensure local `main` is up-to-date before branching.
1.  **Issue Definition**: Define task as a GitHub Issue (The Source of Truth).
2.  **Start Development**: Run `.ops/scripts/dev-start.sh [Issue ID]` to create a branch and setup directories.
    - This script automates branching: `[type]/[issue-number]-[short-description]`.
    - It creates the blueprint directory: `docs/issues/[ID]/`.
3.  **Implementation**: Follow TDD cycle based on the blueprints.
4.  **Commits**: Link to issues (e.g., `Closes #123`).
5.  **PR/CI**: Create PR, run CI, human review.
6.  **Merge**: Approved PRs are merged into `main`.

### 3.2. Blueprint Creation Process
For every GitHub Issue, detail the implementation plan in `docs/issues/[ID]/`:
- **`requirements.md`**: User stories and acceptance criteria.
- **`design.md`**: Architecture, components, interfaces, and test strategy.
- **`tasks.md`**: Checklist of atomic implementation steps.

### 3.3. Test-Driven Development (TDD)
- **Coverage**: All changes to `src/` or `scripts/` MUST have tests.
- **Red-Green-Refactor**: Write failing test -> Minimal code to pass -> Improve code/tests.
- **POM**: Use Page Object Model in `src/pages/` and reusable components in `src/components/`.

## 4. Issue Management Guidelines
- **One Issue, One PR**: Keep scope small.
- **Definition of Done**: Every issue needs a clear checklist.
- **No Scope Creep**: Create new issues for new tasks.

## 5. Commit Guidelines
- **Conventional Commits**: `<type>(<scope>): <subject>` (e.g., `feat(spotify): add login. Closes #12`).
- **Atomic Commits**: Each commit represents one logical change.

## 6. Development Logs
**注: すべての開発ログは日本語で記述されます。**
- **Location**: `development_logs/`.
- **Naming**: `YYYY-MM-DD-issue-[ID]-session-[N].md`.
- **Content**: Action summary, decisions, and rationale.

## 7. CI/CD Pipeline
GitHub Actions runs on every push/PR to `main`, performing lint, format, test, and report uploads.

## 8. Project Architecture & Design Principles (Ideal State)
This workspace adheres to a pnpm workspaces monorepo structure. **The physical location of files is documented in [README.md](./README.md).** Any deviation from the following principles is considered "Technical Debt."

- **`apps/` (Executables & Deployables)**: Target-specific logic and entry points.
    - **`agents/`**: Autonomous AI agents.
    - **`web-bots/`**: Browser automation entry points.
    - **`tools/`**: Internal workspace CLI tools.
- **`libs/` (Reusable Modules)**: Domain logic independent of execution entry points.
    - **`shared/`**: Cross-language utilities (AI wrappers, logging, prompts).
    - **`typescript/`**: TS-specific Page Objects, test helpers.
    - **`python/`**: Python-specific data logic, API clients.

### 🚀 Placement Rules
1.  **Executable?** -> `apps/[category]/[name]`.
2.  **Shared Logic?** -> `libs/[category]/[name]`.
3.  **Workspace Automation?** -> `tools/`.

## 9. Operational Guidelines

### 9.1. Git Management
- **Strict Management**: Only commit essential files.
- **Proactive `.gitignore`**: Add generated files immediately.
- **Precise Staging**: Avoid `git add .`. Prefer `git add <file>`.

### 9.2. Tooling & Documentation
- **Official Docs**: Prioritize official documentation over assumptions.
- **Version Awareness**: Check for breaking changes in major updates.

### 9.3. Quick Reference Maintenance
- Update the Quick Reference section when headers change.

## 10. Playwright Browser Automation Tasks
- **Debugging**: Use `page.pause()` in headed mode.
- **Locators**: Prefer semantic locators (`getByTestId`, `getByRole`).
- **Stability**: Use `waitForTimeout` or `locator.waitFor` strategically.
- **Flaky UI**: Use `expect().toPass()` for retries on unstable elements.

## 11. Self-Reflection and Self-Correction
- Agents must critically evaluate their work using internal rubrics and "Chain of Thought" reasoning.
- Repeat "Plan → Execute → Evaluate → Revise" cycle until quality is met.


## GitHub Actions 使用ポリシー
新規ワークフロー追加・定期実行追加時は、my-environment `docs/agent-ops/github-actions-policy.md` を正本として参照すること（無料枠2,000分/月・1実行最低1分切り上げ、高頻度ポーリング/dispatch多発禁止、月間見積りをPR/Issueに明記）。

## QAゲート（マージ規則）
PRは commit status `qa/review` が success でない限りマージしない（中央QAゲートが自動で付ける。憲章は my-environment `docs/agent-ops/qa-agent.md` 10章、mainのbranch protection必須チェック）。例外は本人の明示的上書き `qa-override` ラベルのみ。ブロッカー指摘には修正か証拠付き反証で応答する。Tier2撮影対象は `.qa/apps.yaml` で宣言する。
