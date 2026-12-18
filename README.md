<!-- Author: Animesh Kumar Dubey -->

# OpsPilot

[![CI](https://img.shields.io/github/actions/workflow/status/ani27051982/opspilot/ci.yml?branch=main&label=CI)](https://github.com/ani27051982/opspilot/actions/workflows/ci.yml)
[![Coverage gate](https://img.shields.io/badge/coverage-gate%2080%25-blue)](https://github.com/ani27051982/opspilot/actions)
[![Java 21](https://img.shields.io/badge/Java-21-orange?logo=openjdk)](https://openjdk.org/)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue?logo=python&logoColor=white)](https://python.org/)
[![Docker](https://img.shields.io/badge/Docker-supported-2496ED?logo=docker&logoColor=white)](https://docker.com/)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-supported-326CE5?logo=kubernetes&logoColor=white)](https://kubernetes.io/)
[![Frontend](https://img.shields.io/badge/Frontend-React%20%2B%20TypeScript-61DAFB?logo=react&logoColor=black)](frontend/README.md)

Evidence-first incident intelligence, simulation, and governed remediation. Java APIs manage identity, incident cases, policy, approvals, and action boundaries. Python agents correlate telemetry, rank hypotheses, retrieve cited runbooks, and simulate proposed changes. Production changes require an explicitly approved, signed command.

## Author

**Animesh Kumar Dubey** · [GitHub profile](https://github.com/ani27051982)

> Portfolio implementation. Use synthetic telemetry and isolated sandbox clusters; do not connect this demo to production systems.

## Cloud implementations

| Cloud | Architecture | Deployment code |
|---|---|---|
| AWS | [View architecture](docs/architecture/aws.png) | [Terraform, Kubernetes, and Helm](clouds/aws/) |
| Google Cloud | [View architecture](docs/architecture/gcp.png) | [Terraform, Kubernetes, and Helm](clouds/gcp/) |
| Microsoft Azure | [View architecture](docs/architecture/azure.png) | [Terraform, Kubernetes, and Helm](clouds/azure/) |

## Architecture at a glance

- **Java:** Spring Boot incident, service catalog, policy, approval, and remediation APIs.
- **Frontend:** React/TypeScript SRE console for incident triage, agent evidence, sandbox simulation, and approval requests. [Frontend setup and local run guide](frontend/README.md).
- **Python:** LangGraph supervisor and specialist agents, PyTorch anomaly model adapter, retrieval gateway, and change simulator.
- **Data:** PostgreSQL for cases/audit, Redis for hot state and deduplication, Pinecone for vector retrieval, ClickHouse for telemetry, Neo4j for dependency relationships, and Databricks for historical analytics.
- **Telemetry and events:** OpenTelemetry, Kafka, and CI/CD/cloud events.
- **Safe action path:** read-only MCP tools → Kubernetes sandbox replay/simulation → approval workflow → signed command adapter → immutable evidence.

## Repository layout

```text
frontend/                      React and TypeScript incident console
services/java/                 Spring Boot APIs
services/python/               FastAPI agents and ML adapters
clouds/aws/                    AWS infrastructure and deployment
clouds/gcp/                    Google Cloud infrastructure and deployment
clouds/azure/                  Azure infrastructure and deployment
tests/                         Agent evaluation, safety, and integration plans
docs/architecture/             Supplied cloud architecture diagrams
```

The runnable starter adapters are under `services/java/` and `services/python/`. Provider integrations are explicit adapter seams; the demo does not claim to make real infrastructure changes.

## Run locally

Requirements: Docker Compose, Java 21, Maven, Python 3.12, Node.js 22 LTS, and npm 10+.

```bash
docker compose up --build
```

Run the React console in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

See [frontend/README.md](frontend/README.md) for UI tests and the production build.

Python checks:

```bash
cd services/python
pip install -r requirements-dev.txt
ruff check app tests
pytest --cov=app --cov-report=term-missing --cov-fail-under=80
```

Java checks:

```bash
mvn -B -f services/java/pom.xml verify
```

## CI and badges

GitHub Actions runs Python lint/tests with an 80% coverage gate, Java verification, frontend tests and production build, and container builds for pushes and pull requests. The CI badge reports the latest workflow status; the coverage badge describes the configured threshold.

## Security

- Store no production credentials, customer data, or real incident logs in this repository.
- Give MCP integrations read-only permissions by default.
- Require approval and a signed, allowlisted command before any production change.
- Keep the sandbox isolated from production credentials and networks.

## License

MIT. See [LICENSE](LICENSE).
