# Author: Animesh Kumar Dubey
# OpsPilot on Google Cloud: provider, APIs, shared names and labels.
# Nothing here is applied by CI; CI only runs fmt, init -backend=false and validate.

provider "google" {
  project = var.project_id
  region  = var.region

  default_labels = local.labels
}

locals {
  name = "${var.project_name}-${var.environment}"

  labels = merge(
    {
      project     = var.project_name
      environment = var.environment
      managed-by  = "terraform"
    },
    var.labels,
  )
}

# APIs this module uses. They stay enabled on destroy, because other things in the project may
# depend on them.
resource "google_project_service" "this" {
  for_each = toset([
    "artifactregistry.googleapis.com",
    "compute.googleapis.com",
    "container.googleapis.com",
    "iam.googleapis.com",
    "managedkafka.googleapis.com",
    "memorystore.googleapis.com",
    "networkconnectivity.googleapis.com",
    "secretmanager.googleapis.com",
    "servicenetworking.googleapis.com",
    "sqladmin.googleapis.com",
    "storage.googleapis.com",
  ])

  service            = each.key
  disable_on_destroy = false
}
