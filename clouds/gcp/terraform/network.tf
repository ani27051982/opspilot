# Author: Animesh Kumar Dubey
# Custom-mode VPC: a GKE subnet with secondary ranges, a subnet for Private Service Connect
# endpoints (Memorystore, Managed Kafka), Cloud NAT for private nodes, private services access
# for Cloud SQL, and a global static IP for the HTTPS load balancer.

resource "google_compute_network" "this" {
  name                    = local.name
  auto_create_subnetworks = false

  depends_on = [google_project_service.this]
}

resource "google_compute_subnetwork" "gke" {
  name                     = "${local.name}-gke"
  region                   = var.region
  network                  = google_compute_network.this.id
  ip_cidr_range            = var.subnet_cidr
  private_ip_google_access = true

  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = var.pods_cidr
  }

  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = var.services_cidr
  }
}

resource "google_compute_subnetwork" "psc" {
  name                     = "${local.name}-psc"
  region                   = var.region
  network                  = google_compute_network.this.id
  ip_cidr_range            = var.psc_subnet_cidr
  private_ip_google_access = true
}

resource "google_compute_router" "this" {
  name    = local.name
  region  = var.region
  network = google_compute_network.this.id
}

# Private nodes reach the internet (image pulls from public registries, model downloads) via NAT.
resource "google_compute_router_nat" "this" {
  name                               = local.name
  router                             = google_compute_router.this.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}

# Private services access: Cloud SQL gets a private IP from this range.
resource "google_compute_global_address" "private_services" {
  name          = "${local.name}-private-services"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 20
  network       = google_compute_network.this.id
}

resource "google_service_networking_connection" "private_services" {
  network                 = google_compute_network.this.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.private_services.name]
}

# Memorystore creates its Private Service Connect endpoints through this policy.
resource "google_network_connectivity_service_connection_policy" "memorystore" {
  name          = "${local.name}-memorystore"
  location      = var.region
  service_class = "gcp-memorystore"
  description   = "PSC endpoints for Memorystore for Valkey"
  network       = google_compute_network.this.id

  psc_config {
    subnetworks = [google_compute_subnetwork.psc.id]
  }

  depends_on = [google_project_service.this]
}

# Static IP for the public Gateway (spec.addresses with type NamedAddress).
resource "google_compute_global_address" "public" {
  name = "${local.name}-public"
}
