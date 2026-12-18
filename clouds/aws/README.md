<!-- Author: Animesh Kumar Dubey -->

# AWS deployment

This deployment variant follows the [project architecture](../../docs/architecture/aws.png).

## Cloud service mapping

EKS, VPC, ALB/WAF, MSK, RDS PostgreSQL, ElastiCache, S3, Bedrock, Secrets Manager/KMS, CloudWatch and X-Ray; isolated EKS sandbox and a warm-standby region.

The directories below are the infrastructure-as-code and Kubernetes deployment boundaries for this cloud. They are being implemented and validated in stages; do not apply unreviewed configuration to a real account.

- [Terraform](terraform/README.md)
- [Kubernetes](kubernetes/README.md)
- [Helm](helm/README.md)
