# How AI teammate works with Skywrights and Feature Flow

[Workflow comparison](../README.md) · [Managed operations](managed.md) · [Pilot operations](../pilot/README.md) · [Feature Flow CI](https://github.com/hamilton-sky/feature-flow/blob/main/docs/ci.md)

Feature Flow manages the work inside a checkout. AI teammate decides when to run it, what GitHub access to grant and what can be published. The target's own CI verifies commits independently.

## General workflow

AI teammate starts the agent. The agent reads the [Skywrights](https://github.com/hamilton-sky/skywrights) book and does the work. `skywrights check` decides. Each part has one job.

```mermaid
flowchart TD
    Start[Brief and target] --> Step{Plan merged on base, or mode fix?}
    Step -->|no| Plan[Agent writes skywrights/plans/feature.md only]
    Plan -->|other files changed, error| Stop[Fail. Nothing pushed]
    Plan --> PlanPR[Push ai/plan-feature, open plan PR]
    PlanPR --> Yes[Person merges the plan: the yes]
    Yes -->|start again| Step
    Step -->|yes| Build[Agent builds, names the plan in each commit]
    Build -->|error or no commits| Stop
    Build --> Check{skywrights check}
    Check -->|fix it, rounds left| Build
    Check -->|broken| Stop
    Check -->|pass, fix it, needs you| Push[Plain push, create or update draft]
    Push -->|fix it or needs you| Told[Draft, fix-it or needs-you]
    Push --> Wait{Wait for CI?}
    Wait -->|no| Unverified[Draft, unverified]
    Wait -->|yes| CI{Required checks, then the skywrights job}
    CI -->|all success, review pass| Verified[Draft, verified]
    CI -->|review needs you| Needs[Draft, needs-you]
    CI -->|any other conclusion| Failed[Draft, failed]
    CI -->|missing or timeout| Pending[Draft, pending]
```

[teammate.yml](../.github/workflows/teammate.yml) validates owner, feature name, optional base and mode. It picks the step: the plan counts only once it is merged into the base branch. It reads `.github/ai-teammate.yml` from the base branch, never from the work branch. The job installs the pinned Skywrights release and Claude Code or Codex, and runs [teammate-loop.sh](../scripts/teammate-loop.sh).

The plan step may change only `skywrights/plans/<feature>.md`; it opens a normal pull request, because merging it is the person's yes. The build step runs `skywrights check` on the runner before the push. "fix it" goes back to the agent at most `check-rounds` times, with the check's answer as data. "needs you" never goes back. The work is pushed as a draft either way, so it isn't lost with the runner. When the target has the skywrights job, its status on the pull request is the last word. The loop never forces, marks ready or repairs CI from logs. `fix-rounds` and `commands` are ignored. [Offline tests](../tests/general/test_loop.py) cover each transition.

The agent opens no pull request itself: it gets no GitHub credentials, and the loop pushes and opens the pull request after it exits. This keeps the Skywrights rule that the agent can't set its own status or change workflows.

## Managed workflow

```mermaid
flowchart LR
    V[validate: owner, inputs, policy, newest run] --> S[source: read token, encrypted base]
    S --> P[produce: engine run, Claude only]
    V --> P
    P --> C[(encrypted checkpoint)]
    C --> P
    C --> Y[verify: receipt, paths, reports, no token]
    Y --> W[publish: approved environment, write token, exact push, CI, draft]
```

[managed.yml](../.github/workflows/managed.yml) and the [managed package](../managed/) form a thin connector. The engine decides routes, tickets, verification, retries and reports. The connector validates trusted inputs and policy, binds approvals to the plan run and digest, rejects stale, replayed or cross-repository checkpoints, keeps raw evidence private and encrypted, checks the producer record against its exit and commit, and only then lets a separately approved job push and request a draft.

| File | Responsibility |
| --- | --- |
| [contract.py](../managed/contract.py) | Parse and check one `run --ci` result; map exits to a decision; 17-phase evidence map |
| [engine.py](../managed/engine.py) | Pinned executable, preflight, argv-only commands, raw stdout, stderr and exit capture |
| [policy.py](../managed/policy.py) | Validate the reviewed target policy kept in this repository |
| [lineage.py](../managed/lineage.py) | Operation inputs, allowed transitions, newest-run rule, task and digest binding |
| [checkpoint.py](../managed/checkpoint.py) | Seal and restore history, engine state and evidence with the managed age key |
| [ci.py](../managed/ci.py) | Strict reading of target CI for one commit |
| [steps.py](../managed/steps.py) | The job steps: validate, restore, produce, verify, publish |

See [managed operations](managed.md) for settings and [migration](migration.md) for compatibility and rollback.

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
| `CLAUDE_CODE_OAUTH_TOKEN` secret | All workflows use Claude Code. The general workflow also accepts `ANTHROPIC_API_KEY` as a fallback. |
| `CODEX_API_KEY` secret | The general workflow, for targets with `agent: codex` |
| `TEAMMATE_APP_PRIVATE_KEY` secret | GitHub App authentication for the target installation |
| `TEAMMATE_APP_ID` | The general workflow reads a repository variable with a built-in fallback. The pilot and the managed path read a repository secret. Configure both consistently. |
| `TEAMMATE_CHECKPOINT_RECIPIENT` variable, `TEAMMATE_CHECKPOINT_KEY` secret | The managed path's own checkpoint key pair, in the `ai-teammate-managed` and `ai-teammate-publish` environments. Never the pilot's. |
| `BAATRA_PILOT_BASELINE` environment variable | Reviewed full SHA on Baatra main for the entire experiment. Setup stops if the pin is absent or main moves. |
| `BAATRA_CHECKPOINT_KEY` environment secret | The pilot's restore step on main, using the private identity corresponding to [the public recipient](../pilot/recipient.txt) |

The general loop runs the agent as its own user, `teammate-agent`, with a clean environment that holds only its own vendor key. A process of the loop's user could read the loop's starting environment in `/proc`, and that holds the App private key. The agent owns its checkout, and the loop never runs git there after the agent started, because the agent could leave hooks or settings in its `.git`. Its commits come over as a `git bundle` into a clean clone made before it started; the plan comparison, `skywrights check` and the push run there. The App key sits in a file only the loop's user can read, not in any environment, and every process of the agent's user is stopped after each round. Its controller still has write access in the same job. The managed path separates these: the producer job holds only Claude credentials, and write access exists only in the publish job, which runs no target code. See [permissions per job](managed.md#permissions-per-job). In the pilot, the preflight App probe requests read permissions only. Planning and execution receive Claude credentials in the session step. A separate publish dispatch requests contents and pull-request write access and Actions read access only for Baatra.

Keep repository and environment access restricted. The pilot's operator must independently verify the expected digest, full ticket inventory, latest attempt and product behavior. Credentials stay in the controller. Never place private keys or raw state in the target, public workflow outputs or issue text. Download the encrypted evidence before its retention period ends. A fresh run with missing or stale evidence must stop.
