<!-- Author: Animesh Kumar Dubey -->

# Kubernetes and the clouds

| Folder | Holds |
|---|---|
| `chart/` | The Helm chart, the same for every cluster |
| `<cloud>/terraform/` | Network, cluster, PostgreSQL, Redis, Kafka, the locked store for audit files, secrets, identities, image registry |
| `<cloud>/helm/values.yaml` | What the chart needs to know about that cloud |
| `<cloud>/kubernetes/` | What the chart makes from it, for people who do not use Helm |
| `kind/` | The whole platform in a cluster on your own machine |

**CI validates all of this on every push, and uses the chart in a kind cluster. Nothing here has been applied
to a real cloud account, and doing so costs money.** The defaults make a small environment for development.

## On your own machine

```bash
kind create cluster
for part in api:services/java gateway:services/gateway agents:services/python sandbox:services/sandbox console:frontend; do
  docker build -t "opspilot-${part%%:*}:ci" "${part#*:}" && kind load docker-image "opspilot-${part%%:*}:ci"
done
clouds/kind/install.sh
```

## In a cloud

1. `cd clouds/<cloud>/terraform`, copy `terraform.tfvars.example` to `terraform.tfvars` and change it. Then
   `terraform init`, `terraform plan`, `terraform apply`. Read [backend.tf](aws/terraform/backend.tf) first:
   the state holds passwords.
2. Install in the cluster: External Secrets Operator, the Prometheus Operator (or set `monitoring.enabled` to
   `false`), a controller for the Kubernetes Gateway API (Azure and AWS), an OpenTelemetry Collector and a
   Keycloak. The top of `helm/values.yaml` names them, and the README of each cloud says what its load balancer
   needs. The collector
   brings the telemetry of the watched services to Kafka, like the pipelines `.../estate` in
   [this example](../infra/observability/otel-collector.yaml).
3. Make a database `opspilot` in ClickHouse Cloud with two users, `opspilot` and the
   [read-only](../infra/clickhouse/reader.xml) `reader`, a database in Neo4j Aura, and in Databricks a SQL
   warehouse, the schema `opspilot.history` and a service principal that may make a table there. All three run on
   each of the clouds.
4. Run `python -m app.signing` in `services/sandbox`. It prints a pair of keys for the commands.
5. Give these secrets their values in the cloud's secret store: `command-private-key`, `clickhouse-password`,
   `clickhouse-reader-password`, `neo4j-password`, `databricks-client-secret`, `primary-model-key` and
   `backup-model-key`. Terraform makes all the others.
6. Import [the realm](../infra/keycloak/opspilot-realm.json) into Keycloak without its seven people. Keep the two
   users `service-account-...`: they hold the roles with which the services call each other. Give the clients
   `opspilot-api` and `opspilot-agents` the secrets `service-client-secret` and `agents-client-secret`, put your
   address in place of `http://localhost:3000` in the client `opspilot-console`, and set `sslRequired` to
   `external`.
7. Build the images, push them to `registry_url` with the tag `0.2.0`, and replace each `<placeholder>` in
   `helm/values.yaml`: most are the `terraform output` of that name, the others come from steps 3 and 4 and, on
   Azure, from your Azure OpenAI. Put the address of your Keycloak in place of `sso.example.com`, and add
   `publicRoute.host`, the name under which people open the console.
8. `helm upgrade --install opspilot clouds/chart -n opspilot --create-namespace -f clouds/<cloud>/helm/values.yaml`

Your monitoring sends alerts to `/api/v1/alerts` and signs them with `monitoring-source-secret`, as `Source` in
[platform_client.py](../infra/e2e/platform_client.py) does. Deployments that OpsPilot may change need the label
`opspilot.dev/sandbox=true` and a place in the namespace `opspilot-sandbox`.

After a change to the chart run `clouds/check_chart.sh write`. CI refuses manifests that are out of date.

## Audit files

| Cloud | Lock | Before real use |
|---|---|---|
| AWS | The API locks each file for seven years (S3 Object Lock, compliance mode) | nothing |
| Azure | The storage account locks each new version | set `audit_lock = "Locked"` in a second apply |
| Google Cloud | The bucket locks each new file | set `audit_locked = true` |

Until then, an administrator could still take the rule away in Azure and Google Cloud. Afterwards nobody can.

## A second region

`standby_region` (AWS) and `geo_redundant` (Azure) keep copies of the database and of the audit files elsewhere.
On Google Cloud `standby_region` copies the database, and `audit_location` with a multi-region such as `EU` does the
same for the audit files. The services do not run there. To move, apply the Terraform again in that region, restore or
promote the copy, and install the chart.
