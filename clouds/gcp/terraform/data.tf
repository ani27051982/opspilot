# Author: Animesh Kumar Dubey
# Cloud SQL for PostgreSQL (private IP), Memorystore for Valkey (Private Service Connect) and
# Google Cloud Managed Service for Apache Kafka with its topics.

# --- PostgreSQL -----------------------------------------------------------------------------

resource "random_password" "db" {
  length = 32
  # Letters and digits only: the Python services put the password into a postgresql:// URL.
  special = false
}

resource "google_sql_database_instance" "this" {
  name             = "${local.name}-pg"
  region           = var.region
  database_version = "POSTGRES_${var.postgres_version}"

  settings {
    edition           = "ENTERPRISE"
    tier              = var.db_tier
    availability_type = var.db_high_availability ? "REGIONAL" : "ZONAL"
    disk_type         = "PD_SSD"
    disk_size         = 20
    disk_autoresize   = true
    user_labels       = local.labels

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.this.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }

    insights_config {
      query_insights_enabled = true
    }
  }

  # Production: true (the default), so terraform destroy cannot delete the instance.
  deletion_protection = var.deletion_protection

  depends_on = [google_service_networking_connection.private_services]
}

# With var.standby_region: a copy that follows the database and can be promoted when a region fails.
resource "google_sql_database_instance" "standby" {
  count = var.standby_region == "" ? 0 : 1

  name                 = "${local.name}-pg-standby"
  region               = var.standby_region
  database_version     = google_sql_database_instance.this.database_version
  master_instance_name = google_sql_database_instance.this.name

  settings {
    edition         = "ENTERPRISE"
    tier            = var.db_tier
    disk_type       = "PD_SSD"
    disk_autoresize = true
    user_labels     = local.labels

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.this.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }
  }

  deletion_protection = var.deletion_protection
}

# "opspilot" for the platform, plus a database for Keycloak.
resource "google_sql_database" "this" {
  for_each = toset(["opspilot", "keycloak"])

  name     = each.key
  instance = google_sql_database_instance.this.name
}

resource "google_sql_user" "opspilot" {
  name     = "opspilot"
  instance = google_sql_database_instance.this.name
  # The password is also in Terraform state; keep state in a private bucket.
  password = random_password.db.result
}

# --- Memorystore for Valkey -----------------------------------------------------------------
# Cluster mode disabled, so the API's single redis:// URL works. Auth and in-transit encryption
# are off to keep the client unchanged; the endpoint is reachable only inside the VPC.
# Production: IAM auth and TLS (the API then needs the server CA in its trust store).

resource "google_memorystore_instance" "this" {
  instance_id                 = "${local.name}-valkey"
  location                    = var.region
  mode                        = "CLUSTER_DISABLED"
  shard_count                 = 1
  replica_count               = 0
  node_type                   = var.valkey_node_type
  authorization_mode          = "AUTH_DISABLED"
  transit_encryption_mode     = "TRANSIT_ENCRYPTION_DISABLED"
  deletion_protection_enabled = var.deletion_protection

  desired_auto_created_endpoints {
    network    = google_compute_network.this.id
    project_id = var.project_id
  }

  depends_on = [google_network_connectivity_service_connection_policy.memorystore]
}

# --- Managed Service for Apache Kafka -------------------------------------------------------
# Clients use SASL_SSL on port 9092 with Google credentials (OAUTHBEARER through Workload
# Identity, or PLAIN with an access token); the API's identity has roles/managedkafka.client.

resource "google_managed_kafka_cluster" "this" {
  cluster_id = local.name
  location   = var.region

  capacity_config {
    vcpu_count   = var.kafka_vcpu_count
    memory_bytes = var.kafka_memory_gib * 1024 * 1024 * 1024
  }

  gcp_config {
    access_config {
      network_configs {
        subnet = google_compute_subnetwork.psc.id
      }
    }
  }

  rebalance_config {
    mode = "AUTO_REBALANCE_ON_SCALE_UP"
  }

  depends_on = [google_project_service.this]
}

resource "google_managed_kafka_topic" "this" {
  # Every topic the services use (services/python/app/topics.py). The Standard tier allows ten.
  for_each = toset([
    for name in ["incidents", "investigations", "changes", "catalog",
      "telemetry.metrics", "telemetry.logs", "telemetry.traces", "dead-letter"
    ] : "opspilot.${name}"
  ])

  topic_id           = each.key
  cluster            = google_managed_kafka_cluster.this.cluster_id
  location           = var.region
  partition_count    = 3
  replication_factor = 3
}
