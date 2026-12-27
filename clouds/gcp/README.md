<!-- Author: Animesh Kumar Dubey -->

# OpsPilot on Google Cloud

![What Terraform and the chart make](../../docs/architecture/deployment-gcp.png)

GKE with private nodes, Managed Service for Apache Kafka, Cloud SQL for PostgreSQL, Memorystore for Valkey, Cloud Storage with a retention policy, Secret Manager and Artifact Registry. The pods sign in with Workload Identity.

The load balancer needs a certificate for your name in the Secret `opspilot-tls`, and a DNS entry for the address
from `terraform output public_static_ip`.

- [terraform/](terraform): the cloud's own parts
- [helm/values.yaml](helm/values.yaml): the settings of the [chart](../chart) for this cloud
- [kubernetes/](kubernetes/opspilot.yaml): the manifests that the chart makes from them

The steps are in [clouds/README.md](../README.md). CI validates everything here on each push. It has not been
applied to a real account. [The target picture](../../docs/architecture/gcp.png) shows more than this;
[the design](../../docs/design.md#what-is-not-in-it) says what is missing.
