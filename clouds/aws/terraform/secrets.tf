# Author: Animesh Kumar Dubey
# Secrets Manager. Generated values are written straight into the secret store; those
# of other services are created empty, and the owner sets their values later (never in Terraform).
# External Secrets Operator copies them into the Kubernetes Secret the chart reads.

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
  # Secrets whose value Terraform generates.
  generated_secrets = {
    "database-password"          = random_password.db.result
    "service-client-secret"      = random_password.service_client.result
    "agents-client-secret"       = random_password.agents_client.result
    "anomaly-source-secret"      = random_password.source["anomaly"].result
    "monitoring-source-secret" = random_password.source["monitoring"].result
    "keycloak-admin-password"    = random_password.keycloak_admin.result
  }

  # Secrets whose value the owner sets after apply (see the deployment guide).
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

resource "aws_secretsmanager_secret" "this" {
  for_each = local.secret_names

  name                    = "${local.secret_prefix}/${each.key}"
  description             = "OpsPilot ${each.key} (${var.environment})"
  recovery_window_in_days = var.secret_recovery_window_days
}

resource "aws_secretsmanager_secret_version" "generated" {
  for_each = toset(keys(local.generated_secrets))

  secret_id     = aws_secretsmanager_secret.this[each.key].id
  secret_string = local.generated_secrets[each.key]
}
