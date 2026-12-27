# Author: Animesh Kumar Dubey
# PostgreSQL (RDS), Valkey (ElastiCache Serverless) and Kafka (MSK Serverless with IAM auth).

# --- PostgreSQL -----------------------------------------------------------------------------
# One instance for the platform, with pgvector. Keycloak may use it too, with a database of its own that
# you make once: CREATE DATABASE keycloak.

resource "random_password" "db" {
  length = 32
  # Letters and digits only: the Python services put the password into a postgresql:// URL.
  special = false
}

resource "aws_db_subnet_group" "postgres" {
  name       = local.name
  subnet_ids = module.vpc.private_subnets
}

resource "aws_db_instance" "postgres" {
  identifier     = local.name
  engine         = "postgres"
  engine_version = var.postgres_version
  instance_class = var.db_instance_class

  allocated_storage     = var.db_allocated_storage
  max_allocated_storage = var.db_allocated_storage * 5
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = "opspilot"
  username = "opspilot"
  # The password is also in Terraform state; keep state in an encrypted, private backend.
  password = random_password.db.result
  port     = 5432

  db_subnet_group_name   = aws_db_subnet_group.postgres.name
  vpc_security_group_ids = [aws_security_group.data.id]
  publicly_accessible    = false

  # Production: multi_az = true, deletion_protection = true, longer backups.
  multi_az                   = var.db_multi_az
  backup_retention_period    = var.db_backup_retention_days
  deletion_protection        = var.deletion_protection
  skip_final_snapshot        = !var.deletion_protection
  final_snapshot_identifier  = var.deletion_protection ? "${local.name}-final" : null
  auto_minor_version_upgrade = true
  copy_tags_to_snapshot      = true
}

# --- Valkey (Redis-compatible) --------------------------------------------------------------
# Serverless caches always use TLS: clients connect with rediss://<endpoint>:6379.

resource "aws_elasticache_serverless_cache" "valkey" {
  name                 = local.name
  engine               = "valkey"
  major_engine_version = var.valkey_major_version
  description          = "Rate limits, repeated alerts and a small cache"
  subnet_ids           = module.vpc.private_subnets
  security_group_ids   = [aws_security_group.data.id]

  cache_usage_limits {
    data_storage {
      maximum = var.valkey_max_storage_gb
      unit    = "GB"
    }
    ecpu_per_second {
      maximum = 5000
    }
  }
}

# --- Kafka ----------------------------------------------------------------------------------
# MSK Serverless supports only IAM authentication (SASL_SSL on port 9098). The chart's job makes
# the topics.

resource "aws_msk_serverless_cluster" "events" {
  cluster_name = local.name

  vpc_config {
    subnet_ids         = module.vpc.private_subnets
    security_group_ids = [aws_security_group.data.id]
  }

  client_authentication {
    sasl {
      iam {
        enabled = true
      }
    }
  }
}
