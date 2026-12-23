# Author: Animesh Kumar Dubey
# Key Vault (RBAC mode). Generated values go straight into Key Vault; those of
# other services get a placeholder that the owner replaces later (Terraform then ignores the value).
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

resource "azurerm_key_vault" "this" {
  name                       = "kv-${local.flat_unique}"
  location                   = azurerm_resource_group.this.location
  resource_group_name        = azurerm_resource_group.this.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = var.deletion_protection
  # Production: public_network_access_enabled = false plus a private endpoint.
  public_network_access_enabled = true
  tags                          = local.tags
}

# Lets whoever runs terraform write the secrets below.
resource "azurerm_role_assignment" "key_vault_terraform" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

locals {
  generated_secrets = {
    "database-password"          = random_password.db.result
    "service-client-secret"      = random_password.service_client.result
    "agents-client-secret"       = random_password.agents_client.result
    "anomaly-source-secret"      = random_password.source["anomaly"].result
    "monitoring-source-secret" = random_password.source["monitoring"].result
    "keycloak-admin-password"    = random_password.keycloak_admin.result
    "redis-url"                  = "rediss://:${azurerm_managed_redis.this.default_database[0].primary_access_key}@${azurerm_managed_redis.this.hostname}:${azurerm_managed_redis.this.default_database[0].port}"
    # The Python workers take the user name and the password one by one.
    "kafka-sasl-username" = "$ConnectionString"
    "kafka-sasl-password" = azurerm_eventhub_namespace_authorization_rule.app.primary_connection_string
    # Spring Kafka reads this as spring.kafka.properties.sasl.jaas.config.
    "kafka-sasl-jaas-config" = "org.apache.kafka.common.security.plain.PlainLoginModule required username=\"$ConnectionString\" password=\"${azurerm_eventhub_namespace_authorization_rule.app.primary_connection_string}\";"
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
}

resource "azurerm_key_vault_secret" "generated" {
  for_each = toset(keys(local.generated_secrets))

  name         = each.key
  value        = local.generated_secrets[each.key]
  key_vault_id = azurerm_key_vault.this.id
  content_type = "text/plain"

  depends_on = [azurerm_role_assignment.key_vault_terraform]
}

resource "azurerm_key_vault_secret" "owner" {
  for_each = toset(local.owner_secrets)

  name         = each.key
  value        = "replace-me"
  key_vault_id = azurerm_key_vault.this.id
  content_type = "text/plain"

  # The owner sets the real value with `az keyvault secret set`; Terraform leaves it alone.
  lifecycle {
    ignore_changes = [value]
  }

  depends_on = [azurerm_role_assignment.key_vault_terraform]
}

resource "azurerm_management_lock" "resource_group" {
  count = var.deletion_protection ? 1 : 0

  name       = "do-not-delete"
  scope      = azurerm_resource_group.this.id
  lock_level = "CanNotDelete"
  notes      = "Remove this lock before terraform destroy."
}
