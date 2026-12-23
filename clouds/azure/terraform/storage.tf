# Author: Animesh Kumar Dubey
# The audit files. The account locks every new version of a file for var.audit_keep_days, whoever writes
# it. Shared keys are off: the API writes with its workload identity (Entra ID).

resource "azurerm_storage_account" "audit" {
  name                            = "st${local.flat_unique}"
  location                        = azurerm_resource_group.this.location
  resource_group_name             = azurerm_resource_group.this.name
  account_kind                    = "StorageV2"
  account_tier                    = "Standard"
  account_replication_type        = var.geo_redundant ? "GZRS" : "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true
  tags                            = local.tags

  # A new account starts Unlocked; set audit_lock to Locked in a second apply.
  immutability_policy {
    state                         = var.audit_lock
    period_since_creation_in_days = var.audit_keep_days
    allow_protected_append_writes = false
  }

  blob_properties {
    versioning_enabled = true
  }
}

resource "azurerm_storage_container" "audit" {
  name                  = "audit"
  storage_account_id    = azurerm_storage_account.audit.id
  container_access_type = "private"
}
