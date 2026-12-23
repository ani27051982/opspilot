# Author: Animesh Kumar Dubey
# Inputs. The defaults build a small, single-region development environment.

# --- Naming and placement -------------------------------------------------------------------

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

variable "region" {
  description = "AWS Region for every resource."
  type        = string
  default     = "eu-west-1"
}

variable "tags" {
  description = "Extra tags added to every resource."
  type        = map(string)
  default     = {}
}

# --- Network --------------------------------------------------------------------------------

variable "vpc_cidr" {
  description = "VPC address range. Private subnets get /20s from it and public subnets /24s."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0)) && tonumber(split("/", var.vpc_cidr)[1]) <= 16
    error_message = "vpc_cidr must be a valid IPv4 CIDR of /16 or larger."
  }
}

variable "az_count" {
  description = "Number of Availability Zones (2 or 3). MSK Serverless needs at least 2."
  type        = number
  default     = 2

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "az_count must be 2 or 3."
  }
}

variable "single_nat_gateway" {
  description = "One shared NAT gateway (cheaper) instead of one per AZ. Use false in production."
  type        = bool
  default     = true
}

# --- EKS ------------------------------------------------------------------------------------

variable "kubernetes_version" {
  description = "EKS Kubernetes minor version. Check `aws eks describe-cluster-versions` for the versions in standard support."
  type        = string
  default     = "1.37"

  validation {
    condition     = can(regex("^1\\.[0-9]{2}$", var.kubernetes_version))
    error_message = "kubernetes_version must look like 1.37."
  }
}

variable "cluster_endpoint_public_access_cidrs" {
  description = "CIDRs allowed to reach the public EKS API endpoint. Restrict this to your own IP range."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "system_node_instance_types" {
  description = "Instance types of the system/app node group."
  type        = list(string)
  default     = ["m7i.large"]
}

variable "system_node_min_count" {
  description = "Minimum nodes in the system/app node group."
  type        = number
  default     = 2
}

variable "system_node_max_count" {
  description = "Maximum nodes in the system/app node group."
  type        = number
  default     = 4

  validation {
    condition     = var.system_node_max_count >= var.system_node_min_count
    error_message = "system_node_max_count must be at least system_node_min_count."
  }
}

variable "system_node_desired_count" {
  description = "Initial nodes in the system/app node group (later changes are ignored by the EKS module)."
  type        = number
  default     = 2
}

# --- Data services --------------------------------------------------------------------------

variable "postgres_version" {
  description = "RDS for PostgreSQL major version (16 or 17)."
  type        = string
  default     = "17"

  validation {
    condition     = contains(["16", "17"], var.postgres_version)
    error_message = "postgres_version must be 16 or 17."
  }
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.medium"
}

variable "db_allocated_storage" {
  description = "Initial RDS storage in GiB; storage autoscaling may grow it to 5x."
  type        = number
  default     = 20

  validation {
    condition     = var.db_allocated_storage >= 20
    error_message = "db_allocated_storage must be at least 20 GiB."
  }
}

variable "db_multi_az" {
  description = "Run RDS as Multi-AZ (a standby in a second AZ). Recommended for production."
  type        = bool
  default     = false
}

variable "db_backup_retention_days" {
  description = "Days of automated RDS backups (point-in-time recovery window)."
  type        = number
  default     = 7

  validation {
    condition     = var.db_backup_retention_days >= 1 && var.db_backup_retention_days <= 35
    error_message = "db_backup_retention_days must be between 1 and 35."
  }
}

variable "valkey_major_version" {
  description = "Major engine version of the ElastiCache Serverless for Valkey cache."
  type        = string
  default     = "8"
}

variable "valkey_max_storage_gb" {
  description = "Upper limit of cache data storage in GB (caps the serverless bill)."
  type        = number
  default     = 1
}

# --- Registry, storage and secrets ----------------------------------------------------------

variable "image_repositories" {
  description = "ECR repositories to create, one per image."
  type        = list(string)
  default     = ["opspilot-gateway", "opspilot-api", "opspilot-agents", "opspilot-sandbox", "opspilot-console"]

  validation {
    condition     = length(var.image_repositories) > 0
    error_message = "image_repositories needs at least one entry."
  }
}

variable "app_namespace" {
  description = "Kubernetes namespace of the Helm release; Pod Identity associations are bound to it."
  type        = string
  default     = "opspilot"
}

variable "secret_recovery_window_days" {
  description = "Days a deleted secret can be restored. 0 deletes immediately (handy for throwaway environments)."
  type        = number
  default     = 7

  validation {
    condition     = var.secret_recovery_window_days == 0 || (var.secret_recovery_window_days >= 7 && var.secret_recovery_window_days <= 30)
    error_message = "secret_recovery_window_days must be 0 or between 7 and 30."
  }
}

variable "deletion_protection" {
  description = "Protect RDS from deletion and take a final snapshot. Set true for anything you care about."
  type        = bool
  default     = false
}

variable "force_destroy" {
  description = "Let terraform destroy delete non-empty ECR repositories. Keep false outside throwaway environments."
  type        = bool
  default     = false
}

variable "standby_region" {
  description = "Second Region that gets the database backups and the audit files as they are written. Empty for none."
  type        = string
  default     = ""
}
