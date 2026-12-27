<!-- Author: Animesh Kumar Dubey -->

# Design

![High-level design](architecture/hld.png)

## The rules it follows

1. **Agents advise, people decide.** No agent can change anything. The code that can is in another service,
   behind a policy and another person.
2. **No claim without a fact.** Every fact has a number, a time and a source. An advice that names a fact which
   does not exist is thrown away.
3. **An incident never waits for the agents.** They have three minutes. If they are away, slow or not sure, a
   person gets the incident.
4. **Unknown is not done.** When the answer to a command is lost, the change is taken back and not repeated.
5. **No answer is a no.** Without the policy or the sandbox nothing is changed.
6. **Nothing is lost and nothing counts twice.** Every event has a key, every change is saved together with
   its message, and every message may be read again.

## Parts

![Components](architecture/lld-components.png)

| Part | Does | Runs as |
|---|---|---|
| `gateway` | Checks signatures and tokens, limits sources and people, breaks the circuit when the API is away. Events have their own bulkhead, so an alert storm cannot stop people from working | Java, Spring Cloud Gateway |
| `opspilot-api` | Alerts, incidents, investigations, changes, catalog, audit | Java, Spring Boot |
| `policy` | Says whether a change is allowed, and how many people have to agree | Open Policy Agent |
| `sandbox` | Tries, carries out and undoes the four changes | Python, FastAPI |
| `investigator` | Runs the agents | Python worker, LangGraph |
| `tools` | What the agents may read | Python, MCP |
| `agent-service` | Evidence, logs, map, runbooks and reports for the console | Python, FastAPI |
| `anomaly-watcher` | Raises an alert when signals look unusual | Python worker |
| `telemetry-worker`, `catalog-worker`, `history-worker` | Bring telemetry to ClickHouse, services to Neo4j and events to Databricks | Python workers |
| AI gateway | Knows the two models and their keys, counts tokens | Envoy AI Gateway |

## From alert to advice

![Investigation](architecture/lld-investigation-sequence.png)

An alert joins an open incident when it is about the same service, or when the incident opened in the last ten
minutes and its service calls the other one or is called by it, directly or within three steps. The first signs may
gather for 30 seconds before the agents begin, because the first alert is seldom the most telling one.

A **supervisor** sends the specialists one after the other and may ask one of them again. **Triage** sets the
severity, unless a person did. **Correlation** looks for the service where it began: trouble travels upwards, so that is an unwell
service that calls nothing unwell. **Hypothesis** ranks what it could be. **Runbook** and earlier incidents
come from pgvector or Pinecone. The **planner** picks one of the four changes or none.

Then a **guard** that is plain code, and no model, checks the result: does every fact exist, is it fresh, is
there enough of it, is the change on the list and does it fit the cause? One no, and a person gets the incident
together with everything that was found. After a change that was undone nothing more is
proposed for that service in the next hour, because there is more to it than the agents saw.

Models are asked through the gateway, the second one when the first does not answer. Each company has a token
budget for each hour. The answer has to fit a schema, or it is asked for once more.

## A change

![Change](architecture/lld-change-sequence.png)

The saga runs on DBOS, which keeps each finished step in PostgreSQL. A pod that restarts continues its own
sagas, and that is why the API is a StatefulSet in Kubernetes. `Boundary` is the only way to a command: it
takes only an approved change, in time, with enough approvals of people who did not ask for it. The database
refuses an approval of an own request too.

The [policy](../policy/change.rego) allows four actions within limits, refuses everything while somebody has
stopped all changes, and wants a second approval for a risky change of an important service. It is asked again
right before the command, because days may have passed.

In Compose the sandbox holds made-up services, and a simulation lets a copy of them run ahead. With
`SANDBOX_TARGET=kubernetes` it changes real deployments with the label `opspilot.dev/sandbox=true` in one
namespace. There the simulation is a server-side dry run, and its service account may do nothing else.

## Finding the unusual

The model is an autoencoder: it learned from 20,000 windows of five minutes how the signals of a healthy
service move together. It was tested on 10,000 windows that it never saw. It found every one of the six kinds of
faults and raised a false alarm in 0.14% of the healthy ones. It says which signals were unusual. It is trained
with PyTorch and saved as plain arrays, so serving needs only NumPy. All of these windows are synthetic, so real
services would need a model of their own.

## Data and events

![Tables](architecture/lld-data-model.png)

The audit trail is a chain: each entry holds the hash of the one before it, a trigger refuses changes, and new
entries go to a file that object storage locks for seven years.

## Limits, time-outs and breakers

| Call | Time limit | At once | Breaker opens at | When it is open |
|---|---|---|---|---|
| Gateway to API, people | 11 s | 100 | half of 10 calls failed | A plain message. Reads are tried again twice, writes never |
| Gateway to API, events | 11 s | 150 | half of 10 | 503, and the sender repeats with the same key |
| Gateway to API, reports | 26 s | 5 | half of 10 | A plain message |
| Storing new alerts | 3 s for a free place | 6 | none | 503, and the sender repeats. People keep the other database connections |
| An investigation | 3 min | 3 | three in a row failed | Incidents go to people for a minute, then one tries the agents again |
| A question to a model | 45 s | 6 | three in a row failed, for a minute | The other model |
| A tool | 5 s, asked twice | 15 | five in a row failed | The agents go on without it, and say so |
| API to policy | 1 s, 3 tries | 20 | half of 5 | Every change is refused |
| API to sandbox, simulation | 10 s, 3 tries | 5 | half of 5 | Changes cannot be tried |
| API to sandbox, command | 30 s, never repeated | 5 | half of 5 | The command is not sent |
| API to sandbox, health and undo | 10 s, up to 12 looks, and 30 s, 3 tries | 5 | half of 5, a breaker of their own | A person has to look, and gets a mail |
| API to agent service | 5 s, reports 20 s | 20, reports 3 | half of 10, reports half of 5 | The page says so, and nothing else changes |

Each source may send 100 events a second, and each person 20 reads and 20 changes. Each address may send 500 requests.
A request waits at most half a second for each of these counters in Redis and then passes without being counted.
The breaker for the agents is a question to the table of investigations, so every pod gives the same answer.

## Watching it

The gateway, the API, the agent service, the tools and the workers send traces, metrics and logs to one
OpenTelemetry Collector, which removes tokens and e-mail addresses from the logs. The AI gateway shows its
metrics itself. The telemetry of the watched services takes a way of its own, through Kafka to ClickHouse. One trace
shows a request from the gateway to the agent service. Grafana has one dashboard. The
[17 alert rules](../clouds/chart/files/alerts.yml) say what happened and what to do, have tests of their own,
and are the same in Docker Compose and in Kubernetes.

## What is not in it

The pictures [aws.png](architecture/aws.png), [azure.png](architecture/azure.png) and
[gcp.png](architecture/gcp.png) are the target for a company that uses this for real services. The platform does
what their middle part shows, with three differences: the API asks the policy, and not the gateway; alerts,
deployments and services come in signed through the gateway, and not through Kafka; and Databricks holds one table
of events, while the anomaly model is trained in this repository. These things around it are not built, because
they only make sense with a real cloud account: a web application firewall, a service mesh with mutual TLS,
encryption keys of your own, signed images, Argo CD, the clouds' own dashboards, tracing, event and evaluation
services, a cluster of its own for the sandbox, and services that run in a second region. The copies of the data
in a second region are built. The "production change adapter" of the pictures is on purpose the sandbox adapter: it
can only reach the one namespace that you give it.
