# Author: Animesh Kumar Dubey
# EKS Pod Identity: one IAM role per Kubernetes service account. A pod gets AWS credentials only
# through its service account, so no access keys exist anywhere.
#
#   kube-system/aws-load-balancer-controller -> manage the ALB of the public Gateway
#   kube-system/ebs-csi-controller-sa         -> make volumes
#   external-secrets/external-secrets         -> read this environment's Secrets Manager secrets
#   <app_namespace>/opspilot-api             -> MSK (IAM auth), write audit files
#   <app_namespace>/opspilot-agents          -> MSK

module "pod_identity_lb_controller" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                            = "${local.name}-aws-lbc"
  attach_aws_lb_controller_policy = true

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = "kube-system"
      service_account = "aws-load-balancer-controller"
    }
  }
}

module "pod_identity_ebs_csi" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                      = "${local.name}-ebs-csi"
  attach_aws_ebs_csi_policy = true

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = "kube-system"
      service_account = "ebs-csi-controller-sa"
    }
  }
}

module "pod_identity_external_secrets" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                                  = "${local.name}-external-secrets"
  attach_external_secrets_policy        = true
  external_secrets_secrets_manager_arns = [for secret in aws_secretsmanager_secret.this : secret.arn]
  # The secrets use the AWS managed key, which needs no extra KMS permission.
  external_secrets_kms_decrypt_all_keys = false

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = "external-secrets"
      service_account = "external-secrets"
    }
  }
}

# The API and the workers read and write the same Kafka topics.
locals {
  msk_statements = [
    {
      sid = "MskCluster"
      # Every producer here is idempotent, which has a permission of its own.
      actions   = ["kafka-cluster:Connect", "kafka-cluster:DescribeCluster", "kafka-cluster:WriteDataIdempotently"]
      resources = [aws_msk_serverless_cluster.events.arn]
    },
    {
      sid = "MskTopics"
      actions = [
        "kafka-cluster:CreateTopic",
        "kafka-cluster:DescribeTopic",
        "kafka-cluster:ReadData",
        "kafka-cluster:WriteData",
      ]
      # arn:aws:kafka:<region>:<account>:topic/<cluster-name>/<cluster-uuid>/*
      resources = ["${replace(aws_msk_serverless_cluster.events.arn, ":cluster/", ":topic/")}/*"]
    },
    {
      sid       = "MskConsumerGroups"
      actions   = ["kafka-cluster:AlterGroup", "kafka-cluster:DescribeGroup"]
      resources = ["${replace(aws_msk_serverless_cluster.events.arn, ":cluster/", ":group/")}/*"]
    },
  ]
}

module "pod_identity_api" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                 = "${local.name}-api"
  attach_custom_policy = true

  # The only one that may write audit files. It cannot shorten a lock or delete a version.
  policy_statements = concat(local.msk_statements, [
    {
      sid       = "WriteAuditFiles"
      actions   = ["s3:PutObject", "s3:PutObjectRetention"]
      resources = ["${aws_s3_bucket.audit.arn}/*"]
    },
  ])

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = var.app_namespace
      service_account = "opspilot-api"
    }
  }
}

module "pod_identity_agents" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = "~> 2.12"

  name                 = "${local.name}-agents"
  attach_custom_policy = true

  policy_statements = local.msk_statements

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = var.app_namespace
      service_account = "opspilot-agents"
    }
  }
}

