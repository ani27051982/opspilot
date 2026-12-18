<!-- Author: Animesh Kumar Dubey -->

# GCP deployment

This deployment variant follows the [project architecture](../../docs/architecture/gcp.png).

## Cloud service mapping

GKE, VPC, Cloud Load Balancing/Armor, Managed Kafka, Cloud SQL PostgreSQL, Memorystore, Cloud Storage, Vertex AI, Secret Manager/KMS, Cloud Monitoring/Trace; isolated GKE sandbox.

The directories below are the infrastructure-as-code and Kubernetes deployment boundaries for this cloud. They are being implemented and validated in stages; do not apply unreviewed configuration to a real account.

- [Terraform](terraform/README.md)
- [Kubernetes](kubernetes/README.md)
- [Helm](helm/README.md)
