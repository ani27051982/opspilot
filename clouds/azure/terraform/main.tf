# Author: Animesh Kumar Dubey
# OpsPilot on Azure: provider, resource group, shared names and tags.
# Nothing here is applied by CI; CI only runs fmt, init -backend=false and validate.

provider "azurerm" {
  # Required for plan/apply (or set ARM_SUBSCRIPTION_ID); not needed by terraform validate.
  subscription_id = var.subscription_id

  # AzureRM 5.x registers no resource providers by default; register only what this module uses.
  resource_providers_to_register = [
    "Microsoft.Cache",
    "Microsoft.ContainerRegistry",
    "Microsoft.ContainerService",
    "Microsoft.DBforPostgreSQL",
    "Microsoft.EventHub",
    "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity",
    "Microsoft.Network",
    "Microsoft.ServiceNetworking",
    "Microsoft.Storage",
  ]

  features {
    key_vault {
      # Keep deleted secrets recoverable (soft delete) instead of purging them on destroy.
      purge_soft_delete_on_destroy = false
    }
  }
}

data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 5
  lower   = true
  upper   = false
  numeric = true
  special = false
}

locals {
  name = "${var.project_name}-${var.environment}"

  # Globally unique names (Key Vault, ACR, storage, Event Hubs, Redis, PostgreSQL) need a
  # random suffix. ACR and storage account names allow only letters and digits, and Key Vault
  # and storage names at most 24 characters, so they use the short "flat" form.
  unique      = "${local.name}-${random_string.suffix.result}"
  flat_unique = "${substr(replace("${var.project_name}${var.environment}", "-", ""), 0, 15)}${random_string.suffix.result}"

  tags = merge(
    {
      project     = var.project_name
      environment = var.environment
      managed-by  = "terraform"
    },
    var.tags,
  )
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}
