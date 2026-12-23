# Author: Animesh Kumar Dubey
# Provider and Terraform versions. Major versions are pinned; minor and patch releases float.

terraform {
  # Variable validations that refer to other variables need Terraform 1.9 or later.
  required_version = ">= 1.9.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}
