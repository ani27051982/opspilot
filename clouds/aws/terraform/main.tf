# Author: Animesh Kumar Dubey
# OpsPilot on AWS: shared names, tags and the provider.
# Nothing here is applied by CI; CI only runs fmt, init -backend=false and validate.

provider "aws" {
  region = var.region

  default_tags {
    tags = local.tags
  }
}

# The second Region (standby.tf).
provider "aws" {
  alias  = "standby"
  region = coalesce(var.standby_region, var.region)

  default_tags {
    tags = local.tags
  }
}

locals {
  name = "${var.project_name}-${var.environment}"

  # Secrets Manager names start with this prefix, e.g. "opspilot/dev/database-password".
  secret_prefix = "${var.project_name}/${var.environment}"

  tags = merge(
    {
      project     = var.project_name
      environment = var.environment
      managed-by  = "terraform"
    },
    var.tags,
  )
}
