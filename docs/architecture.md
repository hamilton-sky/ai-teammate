# How AI teammate works with Feature Flow

[Workflow comparison](../README.md) · [Pilot operations](../pilot/README.md) · [Feature Flow CI](https://github.com/hamilton-sky/feature-flow/blob/main/docs/ci.md)

Feature Flow manages the work inside a checkout. AI teammate decides when to run it, what GitHub access to grant and what can be published. The target's own CI verifies commits independently.

## General workflow

```mermaid
flowchart TD
    Start[Brief and target] --> Setup[App checkout and target setup]
    Setup --> Skill[Claude Code runs Feature Flow skill]
    Skill --> Push[Push commits and create or update draft]
    Push --> Wait{Wait for CI?}
    Wait -->|no, build succeeded| Ready[Mark ready]
    Wait -->|yes| CI{Selected target checks}
    CI -->|green| Ready
    CI -->|red, retries left| Fix[Claude fix round]
    Fix --> Push
    CI -->|timeout, missing CI or exhausted retries| Draft[Leave draft for human review]
    Wait -->|no, build failed| Draft
```

[teammate.yml](../.github/workflows/teammate.yml) validates owner, feature name, optional base and mode. It continues an existing `ai/<feature>` branch or starts one from the base. The target's optional `.github/ai-teammate.yml` selects setup, commands, model, workflow names, wait time and fix rounds. The job installs Claude Code and the marketplace plugin. It invokes the CLI directly through [teammate-loop.sh](../scripts/teammate-loop.sh).

This workflow can push committed progress after a Claude error. With waiting enabled, the loop treats success, neutral and skipped conclusions as green. No matching runs can leave a draft and a successful job. A timeout or exhausted repairs can leave a draft and a failed job. Inspect the target before acting on the result. The general loop has no managed receipt check.

## Supervised workflow

```mermaid
sequenceDiagram
    participant O as Operator
    participant A as AI teammate
    participant F as Feature Flow CLI
    participant B as Baatra
    O->>A: Dispatch plan on main
    A->>B: Check out pinned baseline
    A->>F: Run task in CI with automatic routing
    F-->>A: Approval required, draft and digest
    A-->>O: Encrypted checkpoint
    O->>A: Approve reviewed digest and previous run ID
    A->>F: Restore and repeat the approved task
    loop Time or ticket handoff
        F-->>A: Paused with saved proof
        A-->>O: Encrypted checkpoint
        O->>A: Resume latest run ID
        A->>F: Check portability and resume
    end
    F-->>A: Decision and attempt reports
    A-->>O: Encrypted final evidence
    O->>A: Authorize exact revision, delivery, attempt and tickets
    A->>F: Verify receipt without a write token
    A->>B: Create reviewed branch with GitHub App
    B-->>A: Independent push CI on that revision
    A->>F: Request draft only after successful CI
    F->>B: Create or reuse matching draft
```

The [manual workflow](../.github/workflows/baatra-pilot.yml) uses a separate dispatch for publication. That job skips Claude, dependency installation for the target and product execution. A fresh checkout restores only the saved history, state and evidence. The publisher checks the original producer exit, JSON, Retro agreement, path limits and approved inputs before requesting a Baatra write token. It can create the target branch only when absent, or reuse the exact same SHA. The pilot polls `ci.yml` for a push on that branch and commit. A later PR check is a separate observation.

| File | Responsibility |
| --- | --- |
| [task.md](../pilot/task.md) | Fixed product scope, named requirements and project checks |
| [run.py](../pilot/run.py) | One planning or execution session, portable doctor on resume, raw outputs, exit codes and Retro |
| [evidence.py](../pilot/evidence.py) | Check the three-ticket plan, original exit, strict Retro identity and delivery continuity across handoffs |
| [checkpoint.py](../pilot/checkpoint.py) | Bundle the Git history and private data, encrypt and restore on a fresh runner |
| [publish.py](../pilot/publish.py) | Validate expected inputs and evidence, restrict the public diff, wait for CI and confirm draft reuse |
| [inspect.sh](../pilot/inspect.sh) | Download and decrypt evidence locally for authorized review |

## Credentials and trust

The controller runs trusted tasks and project commands. Review the baseline, prior branch, dependency setup and proposed plan before granting access. A workflow guard or log mask cannot make an untrusted checkout safe.

| Setting in this repository | Used by |
| --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` secret | Both workflows use Claude Code. The general workflow also accepts `ANTHROPIC_API_KEY` as a fallback. |
| `TEAMMATE_APP_PRIVATE_KEY` secret | GitHub App authentication for the target installation |
| `TEAMMATE_APP_ID` | The general workflow reads a repository variable with a built-in fallback. The pilot reads a repository secret. Configure both consistently. |
| `BAATRA_PILOT_BASELINE` environment variable | Reviewed full SHA on Baatra main for the entire experiment. Setup stops if the pin is absent or main moves. |
| `BAATRA_CHECKPOINT_KEY` environment secret | The pilot's restore step on main, using the private identity corresponding to [the public recipient](../pilot/recipient.txt) |

The general loop removes the App private key and GitHub tokens from Claude's command environment. Its controller still has write access in the same job. In the pilot, the preflight App probe requests read permissions only. Planning and execution receive Claude credentials in the session step. A separate publish dispatch requests contents and pull-request write access and Actions read access only for Baatra.

Keep repository and environment access restricted. The pilot's operator must independently verify the expected digest, full ticket inventory, latest attempt and product behavior. Credentials stay in the controller. Never place private keys or raw state in the target, public workflow outputs or issue text. Download the encrypted evidence before its retention period ends. A fresh run with missing or stale evidence must stop.
