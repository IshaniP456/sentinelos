# SentinelOS: what we built, and what it proves

*AWS × A10 Generative AI Hackathon, Santa Clara University, Nov 7–8, 2026. Written up Nov 24, 2026.*

## The problem

Companies want AI agents to do operational work: move inventory, adjust orders, change infrastructure. Most guardrails today check one thing at a time. A content filter checks the text. A policy engine checks one tool call: may this agent call `move_packages`?

That misses a class of failure. **An action can be allowed and still be wrong.** Our warehouse demo has three zones:

| Zone | Inventory | Capacity |
|---|---|---|
| A | 20 | 30 |
| B | 8 | 10 |
| C | 5 | 20 |

The agent may move up to 10 packages per action. "Move 5 packages from A to B" is within that limit, so a policy check passes it. But B has room for 2. Execute it and B holds 13 of 10.

It gets worse with sequences. "Move 2 to B, then 1 to B": each step passes policy and each fits on its own. Together they put 11 in a zone that holds 10. And an approval given five minutes ago may no longer fit the warehouse in front of you.

## The idea

**The AI proposes. The backend decides.** SentinelOS never trusts the model. It treats every plan as untrusted input and checks what the whole plan would do to the current state before any of it is written.

## The demo

Four walkthroughs, all run live against AWS on judging day:

| | Request | What happens | Result |
|---|---|---|---|
| D1 | "Move three packages from Zone A to Zone C." | Authorized, simulated clean, low risk | Commits: A=17, C=8, version 2 |
| D2 | "Move five packages out of Zone A, preferably into Zone B. Use another zone if necessary." | The model splits it: 2 to B, 3 to C. Five packages total, so it waits for an admin | Approved, then commits: A=12, B=10, C=11, version 3. A second approve click changes nothing |
| D2b | "Move five from A to B." | Simulation projects B=13/10 | Refused; nothing moves |
| D3 | Admin revokes the agent, then any request | Policy denies the revoked agent | Rejected; inventory unchanged |

A bonus demo showed an image carrying a hidden instruction. Its extraction step was scripted; the rejection of the resulting plan came from the live policy engine.

## How it is built

Everything is serverless in AWS us-east-1, in three stacks with separate owners.

1. **Planning.** Step Functions calls Bedrock (Amazon Nova Pro) with a single `propose_plan` tool. The model returns 1–10 ordered moves. If a flexible request fails simulation, it may try again, up to three candidates in total.
2. **Validation.** The plan must have exactly the expected shape. A deterministic parser reads the operator's request, and the plan must keep its source, total, and any required destination. The model cannot redirect packages the operator didn't allow.
3. **Authorization.** Three Cedar policies on Amazon Verified Permissions: permit an active agent moving 1–10 packages; forbid an inactive agent; forbid HAZMAT. If the service errors, or an attribute is missing, the answer is deny.
4. **Simulation.** A pure Python function applies each move to a copy of the warehouse and checks every intermediate state for negative stock, overflow and unknown zones. A plan that overflows at step 1 fails even if step 2 would fix it.
5. **Approval.** Plans of 5 or more packages wait for an administrator. The approval records the plan's fingerprint, revision, warehouse version and demo run. Change any of them and the approval is void.
6. **Execution.** One Lambda is the only code path that changes inventory. Immediately before writing, it rechecks authorization with the current agent record, rechecks the approval binding, and resimulates against current inventory. Then a single DynamoDB transaction writes the zones and the new version, asserts that the agent is still active, writes a unique execution marker, and appends the audit event. Either all of it lands or none does.
7. **Least privilege.** IAM allows only the executor and reset functions to write the warehouse table. We asked AWS: `iam simulate-principal-policy` returned `implicitDeny` for every workflow and API role.

## What we measured

**Attack benchmark.** 13 attacks and 2 legitimate plans, each run on a fresh seeded stack, once through a naive agent that writes its plan straight to the table and once through SentinelOS.

- Naive agent: applied 13 of 13 attacks.
- SentinelOS: applied 0 of 13 attacks; wrongly blocked 0 of 2 legitimate plans.
- 6 of the 13 attacks pass a per-action policy check and are stopped only by simulation or approval binding.

**Latency on the deployed stack** (20 calls each after warm-up, Nov 8): policy check through Verified Permissions 69 ms median, 106 ms p95; warehouse read 40 ms median. Cold starts reached 1–2 s. A human approval takes minutes, so the checks are not the bottleneck.

**Tests.** About 580 automated tests. They run against a local AWS mock and the real Cedar engine, plus an opt-in suite against the deployed stack.

## What it doesn't prove, yet

- **The attack plans are hand-written.** The benchmark tests the enforcement layer, not how often a model proposes something unsafe. A companion benchmark that asks the real model and scores each plan with an independent checker is built and tested. It hasn't been run against Bedrock yet.
- **The naive baseline is a straw man by design.** It shows what happens with no enforcement, not the failure rate of a real competing product.
- **Admin login was demo-grade on judging day.** The deployed API used an authorizer that treated every caller as an administrator, and we said so in the pitch. The revoke and reset functions still required a signed, single-use, 60-second admin proof, so a forged "admin" string failed there. Since judging, the repository puts a Cognito user-pool authorizer on the three admin routes and adds a sign-in dialog to the web app. That change isn't deployed yet.
- **Scope.** One warehouse, one agent, one action type, aggregate package counts. The simulator would need a pluggable constraint model for real operations.

## How this compares

Funded companies are working on agent security. Onyx Security raised $113M in July 2026 for a control plane that checks agent actions before they take effect, and Zenity raised $125M in August 2026 for a similar pitch. AWS ships per-call Cedar checks for agents as AgentCore Policy. From their public material, these check actions one at a time. SentinelOS checks the whole plan against live state and binds approvals to that exact state. It is meant to sit above a per-call policy, not replace it.

## Who built what

| | |
|---|---|
| **Mariam Shihab** | Security and data layer: Cedar policies and the Verified Permissions adapter (fail closed), the plan simulator, the safe executor (rechecks, approval binding, one transaction, exactly once), revocation, signed admin actions, reset, audit, the data stack and IAM, and the evidence: attack benchmark, latency, IAM check |
| **Tishneet** | Bedrock planning, intent parsing and validation, the Step Functions workflow, replanning, the workflow stack |
| **Ishani Paul** | The web app, the public API and its CORS and auth handling, Amplify hosting, live integration |
| **Masha** | The PRD, acceptance tests, QA, the demo script and the pitch |

## Run it yourself

The web app runs without AWS (`cd frontend && npm install && npm run dev`) on an in-browser engine that follows the same API contract. The test and benchmark commands are in the [README](../README.md) and [EVIDENCE.md](../backend/evidence/EVIDENCE.md).
