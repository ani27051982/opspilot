# Author: Animesh Kumar Dubey
# Workload Identity: each Kubernetes service account impersonates one Google service account
# (annotation iam.gke.io/gcp-service-account on the Kubernetes service account).

locals {
  workloads = {
    # External Secrets Operator reads Secret Manager.
    external-secrets = {
      namespace       = "external-secrets"
      service_account = "external-secrets"
    }
    opspilot-api = {
      namespace       = var.app_namespace
      service_account = "opspilot-api"
    }
    opspilot-agents = {
      namespace       = var.app_namespace
      service_account = "opspilot-agents"
    }
  }
}

resource "google_service_account" "workload" {
  for_each = local.workloads

  # account_id: 6-30 characters, e.g. opspilot-dev-api.
  account_id   = substr("${local.name}-${trimprefix(each.key, "opspilot-")}", 0, 30)
  display_name = "${each.key} (${local.name})"
}

resource "google_service_account_iam_member" "workload_identity" {
  for_each = local.workloads

  service_account_id = google_service_account.workload[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[${each.value.namespace}/${each.value.service_account}]"

  depends_on = [google_container_cluster.this]
}

# External Secrets: read only this environment's secrets.
resource "google_secret_manager_secret_iam_member" "external_secrets" {
  for_each = google_secret_manager_secret.this

  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.workload["external-secrets"].email}"
}

# API: produce and consume on the Managed Kafka cluster.
resource "google_project_iam_member" "api_kafka" {
  project = var.project_id
  role    = "roles/managedkafka.client"
  member  = "serviceAccount:${google_service_account.workload["opspilot-api"].email}"
}

# The workers and the topics job use one account.
resource "google_project_iam_member" "agents_kafka" {
  project = var.project_id
  role    = "roles/managedkafka.client"
  member  = "serviceAccount:${google_service_account.workload["opspilot-agents"].email}"
}

# Only the API writes audit files. It reads one back to see whether a try before a restart wrote it.
resource "google_storage_bucket_iam_member" "audit" {
  for_each = toset(["roles/storage.objectCreator", "roles/storage.objectViewer"])

  bucket = google_storage_bucket.audit.name
  role   = each.key
  member = "serviceAccount:${google_service_account.workload["opspilot-api"].email}"
}
