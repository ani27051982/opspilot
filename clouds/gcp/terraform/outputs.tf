# Author: Animesh Kumar Dubey
# Values clouds/README.md and clouds/gcp/helm/values.yaml need.

output "project_id" {
  description = "Google Cloud project id."
  value       = var.project_id
}

output "region" {
  description = "Region."
  value       = var.region
}

output "cluster_name" {
  description = "GKE cluster name."
  value       = google_container_cluster.this.name
}

output "kubeconfig_command" {
  description = "Adds the cluster to your kubeconfig."
  value       = "gcloud container clusters get-credentials ${google_container_cluster.this.name} --region ${var.region} --project ${var.project_id}"
}

output "registry_url" {
  description = "Artifact Registry path that image names start with."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.this.repository_id}"
}

output "db_endpoint" {
  description = "Cloud SQL private IP address."
  value       = google_sql_database_instance.this.private_ip_address
}

output "db_connection_name" {
  description = "Cloud SQL connection name (for the Cloud SQL Auth Proxy, if you use it)."
  value       = google_sql_database_instance.this.connection_name
}

output "kafka_bootstrap_servers" {
  description = "Managed Kafka bootstrap address (SASL_SSL, port 9092)."
  value       = google_managed_kafka_cluster.this.bootstrap_address
}

output "redis_endpoint" {
  description = "Memorystore for Valkey discovery endpoint (host:port), reachable inside the VPC."
  value = try(
    "${google_memorystore_instance.this.endpoints[0].connections[0].psc_auto_connection[0].ip_address}:${google_memorystore_instance.this.endpoints[0].connections[0].psc_auto_connection[0].port}",
    "see `gcloud memorystore instances describe ${google_memorystore_instance.this.instance_id} --location ${var.region}`",
  )
}

output "secret_names" {
  description = "Secret Manager secret ids, keyed by purpose."
  value       = { for key, secret in google_secret_manager_secret.this : key => secret.secret_id }
}

output "audit_bucket" {
  description = "Bucket of the audit files."
  value       = google_storage_bucket.audit.name
}

output "public_static_ip_name" {
  description = "Global static IP name for publicRoute.addresses in helm/values.yaml."
  value       = google_compute_global_address.public.name
}

output "public_static_ip" {
  description = "Global static IP address; point your DNS A record here."
  value       = google_compute_global_address.public.address
}

output "workload_service_accounts" {
  description = "Google service account per workload; goes into the iam.gke.io/gcp-service-account annotation."
  value       = { for key, sa in google_service_account.workload : key => sa.email }
}
