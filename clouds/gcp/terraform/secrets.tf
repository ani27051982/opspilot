# Author: Animesh Kumar Dubey
# Secret Manager. Generated values go straight into Secret Manager; those of
# other services are created without a version, and the owner adds it later (never in Terraform).
# External Secrets Operator copies the secrets into the Kubernetes Secret the chart reads.

resource "random_password" "service_client" {
  length  = 48
  special = false
}

resource "random_password" "agents_client" {
  length  = 48
  special = false
}

# Sign the alerts of the anomaly model and of your monitoring.
resource "random_password" "source" {
  for_each = toset(["anomaly", "monitoring"])

  length  = 48
  special = false
}

resource "random_password" "keycloak_admin" {
  length  = 24
  special = false
}

locals {
  generated_secrets = {
    "database-password"          = random_password.db.result
    "service-client-secret"      = random_password.service_client.result
    "agents-client-secret"       = random_password.agents_client.result
    "anomaly-source-secret"      = random_password.source["anomaly"].result
    "monitoring-source-secret" = random_password.source["monitoring"].result
    "keycloak-admin-password"    = random_password.keycloak_admin.result
  }

  owner_secrets = [
    "backup-model-key",
    "clickhouse-password",
    "clickhouse-reader-password",
    "command-private-key",
    "databricks-client-secret",
    "neo4j-password",
    "primary-model-key",
  ]

  secret_names = toset(concat(keys(local.generated_secrets), local.owner_secrets))
}

resource "google_secret_manager_secret" "this" {
  for_each = local.secret_names

  # e.g. opspilot-dev-database-password
  secret_id = "${local.name}-${each.key}"

  replication {
    auto {}
  }

  depends_on = [google_project_service.this]
}

resource "google_secret_manager_secret_version" "generated" {
  for_each = toset(keys(local.generated_secrets))

  secret      = google_secret_manager_secret.this[each.key].id
  secret_data = local.generated_secrets[each.key]
}
