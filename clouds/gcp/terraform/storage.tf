# Author: Animesh Kumar Dubey
# The audit files. The bucket keeps every file unchanged for var.audit_keep_days, whoever writes it.

resource "google_storage_bucket" "audit" {
  name                        = "${var.project_id}-${local.name}-audit"
  location                    = coalesce(var.audit_location, var.region)
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  retention_policy {
    retention_period = var.audit_keep_days * 24 * 60 * 60
    is_locked        = var.audit_locked
  }
}
