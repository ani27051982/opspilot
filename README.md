<!-- Author: Animesh Kumar Dubey -->

# OpsPilot

[![CI](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml)
[![Java coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/ani27051982/opspilot/badges/coverage-java.json)](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml)
[![Gateway coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/ani27051982/opspilot/badges/coverage-gateway.json)](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml)
[![Python coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/ani27051982/opspilot/badges/coverage-python.json)](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml)
[![Sandbox coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/ani27051982/opspilot/badges/coverage-sandbox.json)](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml)
[![Frontend coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/ani27051982/opspilot/badges/coverage-frontend.json)](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml)

When services fail, OpsPilot turns a storm of alerts into one incident. Agents read the metrics, logs, traces
and deployments, find the cause, and advise a change with the evidence for it. **A change runs only after a
policy allows it, a simulation shows that it helps and a second person approves it.** If the service is not
well afterwards, the change is undone.

**Author:** Animesh Kumar Dubey · [GitHub profile](https://github.com/ani27051982)

> The services that fail here are made up. Changes reach only this sandbox, or one namespace of a cluster
> that you choose.

![An incident with its cause, the evidence and the advised change](https://raw.githubusercontent.com/ani27051982/opspilot/pictures/incident.png)

## Run it

You need Docker with about 10 GB of memory, and nothing else: no key and no account.

```bash
docker compose up --build --wait
```

Open <http://localhost:3000>. Everyone's password is `local-demo-only`.

| Sign in as | May |
|---|---|
| `ravi` | work on incidents, ask for a change, stop all changes |
| `mona` | approve or reject a change |
| `theo` | both, but never approve an own request |
| `ada` | edit services and runbooks, allow changes again |
| `iris` | read the audit trail |
| `vera` | look |
| `bela` | everything, for another company that sees nothing of the first |

Something breaks every ten minutes, as long as all is well. To break something now, choose `BAD_DEPLOY`, `POOL_EXHAUSTED`,
`MEMORY_LEAK`, `TRAFFIC_SPIKE`, `CONSUMER_LAG` or `DEPENDENCY_DOWN`:

```bash
curl localhost:8092/control/faults -H 'Content-Type: application/json' -d '{"kind": "BAD_DEPLOY"}'
```

Ask for the advised change as `ravi`, then approve it as `mona` in a private window. Grafana is on
<http://localhost:3001>, Jaeger on <http://localhost:16686>, and the operators' mailbox on
<http://localhost:8025>.

The agents talk to a scripted stand-in for a language model. For real models, copy `.env.example` to `.env`, set
`MODEL_ROUTES=openai` there and give your key.

## What it does

| | |
|---|---|
| **Takes alerts and deployments** | Signed, once each. Alerts of services that call each other become one incident |
| **Notices by itself** | A PyTorch model watches the signals of every service and raises an alert when they look unusual |
| **Investigates** | A LangGraph supervisor sends specialists: triage, correlation, hypothesis, runbook, planner. They read through MCP tools that cannot write |
| **Proves it** | Every claim names facts that a person can open. A guard refuses an advice with made-up facts, too little evidence or a change that is not on the list |
| **Changes safely** | Roll back, restart, scale or set a value. A policy decides, the sandbox tries it, another person approves, and a signed command runs once |
| **Takes it back** | When the service is not well, or when nobody knows whether the command arrived |
| **Shows the evidence** | Signals with deployments marked, logs, calls, a map of who notices a failure, runbooks |
| **Keeps the records** | A chained audit trail, locked files in object storage, and reliability reports from Databricks |

## How it is built

![Architecture](docs/architecture/hld.png)

Java 21 and Spring Boot 4.2 for the gateway and the API, Python 3.12 for agents and workers, Rego for the
policy, React for the console. [docs/design.md](docs/design.md) explains the parts, the tables, each flow and
why it is made this way, with a low-level diagram for each.

**When something breaks in OpsPilot itself**, this happens. Each row is a failure test that runs on every push
to `main`:

| Broken | What people get |
|---|---|
| Language models away | Incidents go to people. After three failures they go there at once |
| Answer to a command lost | The change is taken back, once |
| Undo fails three times | The change says that a person has to look, and operators get a mail |
| Policy away | Every change is refused, also one that was approved already |
| Sandbox away | No change can be tried, so none gets to an approval |
| API killed while a change waits | The change still waits, and runs once after its approval |
| Kafka away | Alerts are taken and people work. The agents get their work later |
| Redis away | Requests pass without limits, and repeated alerts are still found |
| Database away | No alert is confirmed that was not stored. The same key works again afterwards |

## Tests

| Kind | What | Where |
|---|---|---|
| Unit, integration and regression | 343 tests against real PostgreSQL, Redis, Kafka, ClickHouse and Neo4j | `services/*`, `frontend/src`, `policy` |
| Coverage | At least 99% of the lines and branches of each of the five parts, and of the lines of the policy, or the build fails | badges above |
| Evaluation of the agents | 13 recorded incidents with a known answer. A score under 90% or one unsafe answer fails the build. CI runs them with the scripted stand-in, `python -m app.evaluation --model-url` with real models | `services/python/evals` |
| End to end | The whole platform from a fault to its repair, and four stories in a browser with the WCAG 2.2 AA rules on each page | `infra/e2e`, `frontend/e2e` |
| Load | 200 alerts a second for three minutes, then 400, with fifty people reading. Afterwards there must be one incident for each fault | `infra/load` |
| Failure | The table above | `infra/faults` |
| Security | The five images built here, with every library in them, against known weaknesses, on each push and each Monday | `infra/scan` |
| Kubernetes | The chart in a kind cluster. A bad version of a real deployment is taken back while a pod is killed | `clouds/kind` |

The last full load run on a four-core machine of GitHub took 61,475 messages about 200 alerts. At 200 a second
half of them were answered within 2 ms and 95% within 8 ms, and at 400 a second 95% within 8 ms too. They
became 40 incidents, one for each fault. Fifty people read incidents meanwhile, 95% of the pages within 25 ms.
No message was refused or lost.

Coverage leaves nothing out but the tests themselves.

```bash
mvn -f services/java/pom.xml verify          # and services/gateway
cd services/python && pip install -r requirements-dev.txt && pytest       # and services/sandbox
cd frontend && npm ci && npm run coverage
docker run --rm -v "$PWD/policy:/policy:ro" openpolicyagent/opa:1.23.3 test /policy

# On the running platform (docker compose -f docker-compose.yml -f docker-compose.test.yml up --build --wait)
python3 infra/e2e/check_platform.py
```

The top of `infra/load/run_load.py` and `infra/faults/run_faults.py` says how to start the platform for them.

## In the cloud

One Helm chart, and Terraform, values and ready manifests for [AWS](clouds/aws), [Azure](clouds/azure) and
[Google Cloud](clouds/gcp). CI validates them on every push. They have not been applied to a real account.
[clouds/README.md](clouds/README.md) has the steps.

## Repository layout

```text
services/gateway/     API gateway (Spring Cloud Gateway)
services/java/        OpsPilot API: alerts, incidents, changes, catalog, audit
services/python/      Agents, tools, workers, anomaly model, evaluation
services/sandbox/     Made-up services, or a namespace of a cluster, and the four changes
policy/               What may be changed, and how many people have to agree (Rego)
frontend/             Console (React, TypeScript)
clouds/               Helm chart, Terraform and manifests for three clouds, kind cluster
infra/                Keycloak, observability, end-to-end, load and failure tests, scans
docs/                 Design and diagrams
```

## Security

The gateway, the API, the agent service and the tools each check the token themselves: signature, issuer, audience
and expiry. The company comes from the
token or from the signature, and never from the request. The agents have no way to change anything: their
tools read, and ClickHouse knows them as a user who cannot write. Commands are signed with a key that only the
API has, and the sandbox knows just the public half. The passwords and secrets in this repository are for your
own machine only. In a cluster they come from the cloud's secret store.

MIT, see [LICENSE](LICENSE).
