# Author: Animesh Kumar Dubey
# Provider and Terraform versions. Major versions are pinned; minor and patch releases float.

terraform {
  # Variable validations that refer to other variables need Terraform 1.9 or later.
  required_version = ">= 1.9.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}
