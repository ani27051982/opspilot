<!-- Author: Animesh Kumar Dubey -->

# OpsPilot on Azure

![What Terraform and the chart make](../../docs/architecture/deployment-azure.png)

AKS, a virtual network with NAT, Event Hubs with its Kafka endpoint, Azure Database for PostgreSQL, Azure Managed Redis, Blob Storage with immutable versions, Key Vault and Container Registry. The API writes audit files, and External Secrets reads Key Vault, with workload identity. PostgreSQL, Event Hubs and Redis take a password or key, which Terraform puts into Key Vault.

Application Gateway for Containers needs an `ApplicationLoadBalancer` named `opspilot-alb` in the namespace
`alb-infra`, with the subnet from `terraform output alb_subnet_id`, and a certificate for your name in the Secret
`opspilot-tls`.

- [terraform/](terraform): the cloud's own parts
- [helm/values.yaml](helm/values.yaml): the settings of the [chart](../chart) for this cloud
- [kubernetes/](kubernetes/opspilot.yaml): the manifests that the chart makes from them

The steps are in [clouds/README.md](../README.md). CI validates everything here on each push. It has not been
applied to a real account. [The target picture](../../docs/architecture/azure.png) shows more than this;
[the design](../../docs/design.md#what-is-not-in-it) says what is missing.
