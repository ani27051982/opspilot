# Author: Animesh Kumar Dubey
# Inputs. The defaults build a small, single-region development environment.

# --- Naming and placement -------------------------------------------------------------------

variable "subscription_id" {
  description = "Azure subscription id. Leave null to use ARM_SUBSCRIPTION_ID or the az CLI default."
  type        = string
  default     = null
}

variable "project_name" {
  description = "Short name used in every resource name."
  type        = string
  default     = "opspilot"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,15}$", var.project_name))
    error_message = "project_name must be 3-16 characters: lower-case letters, digits and hyphens, starting with a letter."
  }
}

variable "environment" {
  description = "Environment name, e.g. dev, staging or prod."
  type        = string
  default     = "dev"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,9}$", var.environment))
    error_message = "environment must be 2-10 lower-case letters or digits, starting with a letter."
  }
}

variable "location" {
  description = "Azure region for every resource. Check that it offers Azure Managed Redis and Application Gateway for Containers."
  type        = string
  default     = "westeurope"
}

variable "tags" {
  description = "Extra tags added to every resource."
  type        = map(string)
  default     = {}
}

# --- Network --------------------------------------------------------------------------------

variable "vnet_cidr" {
  description = "Virtual network address space (a /16). Subnets are carved from it."
  type        = string
  default     = "10.50.0.0/16"

  validation {
    condition     = can(cidrhost(var.vnet_cidr, 0)) && tonumber(split("/", var.vnet_cidr)[1]) <= 16
    error_message = "vnet_cidr must be a valid IPv4 CIDR of /16 or larger."
  }
}

variable "pod_cidr" {
  description = "Pod address range for Azure CNI Overlay. Must not overlap the VNet or anything it peers with."
  type        = string
  default     = "192.168.0.0/16"
}

# --- AKS ------------------------------------------------------------------------------------

variable "kubernetes_version" {
  description = "AKS Kubernetes minor version. Check `az aks get-versions -l <location>`."
  type        = string
  default     = "1.37"

  validation {
    condition     = can(regex("^1\\.[0-9]{2}$", var.kubernetes_version))
    error_message = "kubernetes_version must look like 1.37."
  }
}

variable "aks_sku_tier" {
  description = "AKS tier: Free (no SLA) or Standard (uptime SLA, recommended for production)."
  type        = string
  default     = "Free"

  validation {
    condition     = contains(["Free", "Standard", "Premium"], var.aks_sku_tier)
    error_message = "aks_sku_tier must be Free, Standard or Premium."
  }
}

variable "api_server_authorized_ip_ranges" {
  description = "CIDRs allowed to reach the AKS API server. Empty allows all; set your own IP range."
  type        = list(string)
  default     = []
}

variable "system_node_vm_size" {
  description = "VM size of the system/app node pool."
  type        = string
  default     = "Standard_D4s_v5"
}

variable "system_node_min_count" {
  description = "Minimum nodes in the system/app pool (cluster autoscaler)."
  type        = number
  default     = 2
}

variable "system_node_max_count" {
  description = "Maximum nodes in the system/app pool (cluster autoscaler)."
  type        = number
  default     = 4

  validation {
    condition     = var.system_node_max_count >= var.system_node_min_count
    error_message = "system_node_max_count must be at least system_node_min_count."
  }
}

# --- Data services --------------------------------------------------------------------------

variable "postgres_version" {
  description = "Azure Database for PostgreSQL flexible server major version (16 or 17)."
  type        = string
  default     = "17"

  validation {
    condition     = contains(["16", "17"], var.postgres_version)
    error_message = "postgres_version must be 16 or 17."
  }
}

variable "postgres_sku_name" {
  description = "Flexible server compute SKU. B_Standard_B1ms is burstable and cheapest; use GP_Standard_D2ds_v5 or larger for production."
  type        = string
  default     = "B_Standard_B2s"
}

variable "postgres_storage_mb" {
  description = "Flexible server storage in MB."
  type        = number
  default     = 32768
}

variable "postgres_backup_retention_days" {
  description = "Days of automated backups (7-35)."
  type        = number
  default     = 7

  validation {
    condition     = var.postgres_backup_retention_days >= 7 && var.postgres_backup_retention_days <= 35
    error_message = "postgres_backup_retention_days must be between 7 and 35."
  }
}

variable "redis_sku_name" {
  description = "Azure Managed Redis SKU. Balanced_B0 is the smallest; Balanced_B1 or higher for production."
  type        = string
  default     = "Balanced_B0"
}

variable "redis_high_availability" {
  description = "Replicate Azure Managed Redis across nodes. Doubles the cost; recommended for production."
  type        = bool
  default     = false
}

variable "eventhubs_sku" {
  description = "Event Hubs tier with a Kafka endpoint: Standard or Premium."
  type        = string
  default     = "Standard"

  validation {
    condition     = contains(["Standard", "Premium"], var.eventhubs_sku)
    error_message = "eventhubs_sku must be Standard or Premium (Basic has no Kafka endpoint)."
  }
}

variable "eventhubs_capacity" {
  description = "Throughput units (Standard) or processing units (Premium)."
  type        = number
  default     = 1
}

# --- Registry, storage, identity ------------------------------------------------------------

variable "acr_sku" {
  description = "Azure Container Registry tier."
  type        = string
  default     = "Standard"

  validation {
    condition     = contains(["Basic", "Standard", "Premium"], var.acr_sku)
    error_message = "acr_sku must be Basic, Standard or Premium."
  }
}

variable "app_namespace" {
  description = "Kubernetes namespace of the Helm release; federated identity credentials are bound to it."
  type        = string
  default     = "opspilot"
}

variable "deletion_protection" {
  description = "Add a CanNotDelete lock on the resource group and enable Key Vault purge protection."
  type        = bool
  default     = false
}

variable "audit_keep_days" {
  description = "Days that an audit file cannot be changed or deleted."
  type        = number
  default     = 2555
}

variable "audit_lock" {
  description = "Unlocked while you try things, because the days can still be changed. Set Locked in production; nobody can undo that."
  type        = string
  default     = "Unlocked"

  validation {
    condition     = contains(["Unlocked", "Locked"], var.audit_lock)
    error_message = "audit_lock must be Unlocked or Locked."
  }
}

variable "geo_redundant" {
  description = "Keep copies of the database backups and the audit files in Azure's paired region. The database part can only be chosen when it is created."
  type        = bool
  default     = false
}
