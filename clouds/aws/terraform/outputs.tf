# Author: Animesh Kumar Dubey
# Values clouds/README.md and clouds/aws/helm/values.yaml need.

output "region" {
  description = "AWS Region."
  value       = var.region
}

output "cluster_name" {
  description = "EKS cluster name."
  value       = module.eks.cluster_name
}

output "kubeconfig_command" {
  description = "Adds the cluster to your kubeconfig."
  value       = "aws eks update-kubeconfig --region ${var.region} --name ${module.eks.cluster_name}"
}

output "vpc_id" {
  description = "VPC id (the AWS Load Balancer Controller needs it)."
  value       = module.vpc.vpc_id
}

output "registry_url" {
  description = "ECR registry host for docker login and image names."
  value       = split("/", values(aws_ecr_repository.this)[0].repository_url)[0]
}

output "image_repositories" {
  description = "Full repository URL per image."
  value       = { for name, repo in aws_ecr_repository.this : name => repo.repository_url }
}

output "db_endpoint" {
  description = "RDS for PostgreSQL host name (private)."
  value       = aws_db_instance.postgres.address
}

output "db_port" {
  description = "RDS for PostgreSQL port."
  value       = aws_db_instance.postgres.port
}

output "kafka_bootstrap_servers" {
  description = "MSK Serverless bootstrap servers (SASL_SSL with IAM, port 9098)."
  value       = aws_msk_serverless_cluster.events.bootstrap_brokers_sasl_iam
}

output "msk_cluster_arn" {
  description = "MSK Serverless cluster ARN."
  value       = aws_msk_serverless_cluster.events.arn
}

output "redis_endpoint" {
  description = "ElastiCache Serverless for Valkey endpoint (TLS)."
  value       = "${aws_elasticache_serverless_cache.valkey.endpoint[0].address}:${aws_elasticache_serverless_cache.valkey.endpoint[0].port}"
}

output "redis_url" {
  description = "REDIS_URL for the API (rediss = TLS)."
  value       = "rediss://${aws_elasticache_serverless_cache.valkey.endpoint[0].address}:${aws_elasticache_serverless_cache.valkey.endpoint[0].port}"
}

output "secret_names" {
  description = "Secrets Manager secret names, keyed by purpose."
  value       = { for key, secret in aws_secretsmanager_secret.this : key => secret.name }
}

output "audit_bucket" {
  description = "S3 bucket of the audit files."
  value       = aws_s3_bucket.audit.bucket
}

output "pod_identity_role_arns" {
  description = "IAM roles bound to Kubernetes service accounts through EKS Pod Identity."
  value = {
    aws_load_balancer_controller = module.pod_identity_lb_controller.iam_role_arn
    external_secrets             = module.pod_identity_external_secrets.iam_role_arn
    opspilot_api                 = module.pod_identity_api.iam_role_arn
    opspilot_agents              = module.pod_identity_agents.iam_role_arn
  }
}
