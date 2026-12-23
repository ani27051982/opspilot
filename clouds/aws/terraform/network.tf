# Author: Animesh Kumar Dubey
# VPC with public subnets (load balancers, NAT) and private subnets (nodes, RDS, Valkey, MSK).

data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  azs = slice(data.aws_availability_zones.available.names, 0, var.az_count)
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.9"

  name = local.name
  cidr = var.vpc_cidr
  azs  = local.azs

  # /20 private subnets for nodes and pods (VPC CNI gives every pod a VPC address),
  # /24 public subnets for the ALB and the NAT gateway.
  private_subnets = [for i, az in local.azs : cidrsubnet(var.vpc_cidr, 4, i)]
  public_subnets  = [for i, az in local.azs : cidrsubnet(var.vpc_cidr, 8, 48 + i)]

  enable_nat_gateway   = true
  single_nat_gateway   = var.single_nat_gateway
  enable_dns_hostnames = true
  enable_dns_support   = true

  # Subnet discovery tags for the AWS Load Balancer Controller.
  public_subnet_tags = {
    "kubernetes.io/role/elb" = "1"
  }
  private_subnet_tags = {
    "kubernetes.io/role/internal-elb" = "1"
  }
}

# Data services accept connections only from the EKS nodes (pods use the node security group).
resource "aws_security_group" "data" {
  name        = "${local.name}-data"
  description = "PostgreSQL, Valkey and MSK, reachable only from EKS nodes"
  vpc_id      = module.vpc.vpc_id

  tags = {
    Name = "${local.name}-data"
  }
}

resource "aws_vpc_security_group_ingress_rule" "data_from_nodes" {
  for_each = {
    postgres = 5432
    valkey   = 6379
    msk-iam  = 9098
  }

  security_group_id            = aws_security_group.data.id
  referenced_security_group_id = module.eks.node_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = each.value
  to_port                      = each.value
  description                  = "${each.key} from EKS nodes"
}
