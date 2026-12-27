# Author: Animesh Kumar Dubey
# EKS with one managed node group.

module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 21.30"

  name               = local.name
  kubernetes_version = var.kubernetes_version

  # Public API endpoint so you can run kubectl from your machine; restrict the CIDRs.
  # Production: private endpoint only, reached through a VPN or bastion.
  endpoint_public_access       = true
  endpoint_public_access_cidrs = var.cluster_endpoint_public_access_cidrs

  # The identity that runs terraform apply becomes cluster admin through an access entry.
  enable_cluster_creator_admin_permissions = true

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.private_subnets

  addons = {
    coredns = {}
    # Pod Identity: pods get AWS credentials for their service account, no OIDC trust setup needed.
    eks-pod-identity-agent = {
      before_compute = true
    }
    kube-proxy = {}
    # Resource metrics for the HorizontalPodAutoscalers (EKS community add-on).
    metrics-server = {}
    # Volumes for the claims of the chart. EKS makes no default storage class itself, and the chart names none.
    aws-ebs-csi-driver = {
      configuration_values = jsonencode({
        defaultStorageClass = { enabled = true }
      })
    }
    # The network policies of the chart count only with this switch: it is off by default.
    vpc-cni = {
      before_compute = true
      configuration_values = jsonencode({
        enableNetworkPolicy = "true"
      })
    }
  }

  eks_managed_node_groups = {
    system = {
      ami_type       = "AL2023_x86_64_STANDARD"
      instance_types = var.system_node_instance_types
      min_size       = var.system_node_min_count
      max_size       = var.system_node_max_count
      desired_size   = var.system_node_desired_count

      labels = {
        "opspilot.io/pool" = "system"
      }
    }
  }
}
