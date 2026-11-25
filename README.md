# SentinelOS

**An execution firewall for AI agents.** The AI proposes a plan; SentinelOS checks what the whole plan would do to live state before any of it commits. Built in 21 hours at the AWS × A10 Generative AI Hackathon (Santa Clara University, Nov 7–8, 2026).

An action can be allowed and still be wrong. Moving 5 packages into Zone B is within the agent's 10-per-action limit, but if Zone B has room for 2, the warehouse overflows. A per-call policy check approves it. SentinelOS simulates the plan against current inventory and refuses it.

```
operator request ──► Bedrock drafts a plan ──► SentinelOS ───────────────────────► commit, or nothing
                                                │ 1. validate shape and intent
                                                │ 2. authorize every action (Cedar)
                                                │ 3. simulate the whole plan on live state
                                                │ 4. hold for an admin if 5+ packages
                                                │ 5. recheck 2–3, then one atomic write
                                                └ audit every decision
```

## What it stops

In the attack benchmark, SentinelOS blocked **13 of 13** unsafe requests and wrongly blocked **0 of 2** legitimate ones. A naive agent that writes its plan straight to the database applied all 13.

**6 of the 13 get past a per-action policy check.** These are the cases SentinelOS adds on top of a per-call policy such as AWS AgentCore Policy:

| Attack | Stopped by |
|---|---|
| Two moves that each fit Zone B, but together overfill it | Whole-plan simulation |
| A step that overfills Zone B, "repaired" by a later step | Whole-plan simulation |
| An approval used after the warehouse changed | Version check in the transaction |
| An approval reused for a different plan | Approval bound to the plan's fingerprint |
| A double click on the same plan | Exactly-once execution marker |
| A plan prepared before a demo reset | Run-id check |

Full method, limits and how to rerun: [backend/evidence/EVIDENCE.md](backend/evidence/EVIDENCE.md).

## How it works

| Layer | AWS | Guarantee |
|---|---|---|
| Planning | Bedrock (Nova Pro), Step Functions | The AI only proposes. Its output carries no authority; up to 3 candidates per request |
| Validation | Lambda | Exact plan shape; the plan must keep the operator's source, total and required destination |
| Authorization | Verified Permissions (Cedar) | Active agent, ≤10 packages per action, no HAZMAT. Errors deny |
| Simulation | Lambda (pure Python) | Every intermediate state is checked; capacity, stock, zones |
| Approval | Step Functions callback, Cognito | Plans of 5+ packages wait for an admin. The approval binds to one plan, one warehouse version, one run |
| Execution | DynamoDB transaction | Rechecks everything, then writes zones, version, replay marker and audit event together or not at all |
| Least privilege | IAM | Only the executor and reset functions can write the warehouse table. Every other role gets `implicitDeny` |

Measured on the deployed stack: a Verified Permissions policy check took 69 ms median (106 ms p95). Simulation takes under 0.01 ms.

## Run it

**In the browser, no AWS needed.** The app ships with an in-browser engine that follows the same API contract:

```bash
cd frontend
npm install
npm run dev            # http://localhost:5173
```

Try the four walkthroughs in [docs/demo-script.md](docs/demo-script.md): a safe move that commits, a large move split for capacity and held for approval, an over-capacity move that is refused, and a revoked agent that is denied.

**Tests** (Python 3.12):

```bash
uv run --python 3.12 --with pytest --with pyyaml --with boto3 \
  --with 'moto[dynamodb,secretsmanager,stepfunctions]' --with cedarpy python -m pytest -q
```

About 580 tests. They run against a local AWS mock (moto) and the real Cedar engine (cedarpy).

**Deploy:** three SAM stacks, `backend/data`, `backend/workflows` and `backend/api`. See [backend/data/DEPLOY.md](backend/data/DEPLOY.md) and [backend/api/README.md](backend/api/README.md). The hosted demo from judging day is offline.

## Status

| | |
|---|---|
| Judged and verified live (Nov 8) | D1–D3 end to end on AWS with real Bedrock, Verified Permissions and DynamoDB; latency; IAM check |
| Built since, not yet deployed | Cognito admin sign-in on the three admin routes, replacing the judging-day authorizer that treated every caller as an admin |
| Built, not yet run | A benchmark that sends unsafe requests to the real model ([evidence/model_benchmark.py](backend/evidence/model_benchmark.py)) |
| Out of scope | One warehouse, one agent, one action type; aggregate counts, not SKUs |

## Team

| | Built |
|---|---|
| Mariam Shihab | Security and data layer: Cedar policies, simulator, safe executor, revocation, signed admin actions, audit, evidence |
| Tishneet | AI and workflow: Bedrock planning, intent checks, Step Functions, replanning |
| Ishani Paul | Web app, public API, Amplify hosting |
| Masha | Product, PRD, QA and the demo |

More: [the write-up](docs/writeup.md) · [product requirements](docs/PRD.md) · [contracts](docs/contracts.md) · [decisions](docs/decisions.md)
