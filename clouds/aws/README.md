<!-- Author: Animesh Kumar Dubey -->

# OpsPilot on AWS

![What Terraform and the chart make](../../docs/architecture/deployment-aws.png)

EKS, a VPC with private nodes, MSK Serverless, RDS for PostgreSQL, ElastiCache for Valkey, S3 with Object Lock, Secrets Manager and ECR. The pods sign in with EKS Pod Identity.

The AWS Load Balancer Controller needs a little more than the chart makes: a GatewayClass `aws-alb` whose
LoadBalancerConfiguration has the scheme `internet-facing` (the default is `internal`), a TargetGroupConfiguration
with the target type `ip` for the service `opspilot-gateway`, and a certificate for your name in ACM. It finds the
certificate by the name and does not read the Secret `opspilot-tls`.

- [terraform/](terraform): the cloud's own parts
- [helm/values.yaml](helm/values.yaml): the settings of the [chart](../chart) for this cloud
- [kubernetes/](kubernetes/opspilot.yaml): the manifests that the chart makes from them

The steps are in [clouds/README.md](../README.md). CI validates everything here on each push. It has not been
applied to a real account. [The target picture](../../docs/architecture/aws.png) shows more than this;
[the design](../../docs/design.md#what-is-not-in-it) says what is missing.
