# Author: Animesh Kumar Dubey
# With var.standby_region: a second Region from which everything can be rebuilt. The database can be
# restored there to any moment (point-in-time), and every audit file arrives there with its lock.
# To move, apply this module again with that Region and restore the database from the copy.

locals {
  standby = var.standby_region == "" ? 0 : 1
}

resource "aws_kms_key" "standby" {
  count    = local.standby
  provider = aws.standby

  description         = "Database backups of ${local.name}"
  enable_key_rotation = true
}

resource "aws_db_instance_automated_backups_replication" "standby" {
  count    = local.standby
  provider = aws.standby

  source_db_instance_arn = aws_db_instance.postgres.arn
  kms_key_id             = aws_kms_key.standby[0].arn
  retention_period       = var.db_backup_retention_days
}

resource "aws_s3_bucket" "audit_standby" {
  count    = local.standby
  provider = aws.standby

  bucket_prefix       = "${local.name}-audit-copy-"
  object_lock_enabled = true
}

resource "aws_s3_bucket_public_access_block" "audit_standby" {
  count    = local.standby
  provider = aws.standby

  bucket                  = aws_s3_bucket.audit_standby[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "audit_standby" {
  count    = local.standby
  provider = aws.standby

  bucket = aws_s3_bucket.audit_standby[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

data "aws_iam_policy_document" "replication_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["s3.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "replication" {
  count = local.standby

  statement {
    actions   = ["s3:GetReplicationConfiguration", "s3:ListBucket"]
    resources = [aws_s3_bucket.audit.arn]
  }

  statement {
    actions = [
      "s3:GetObjectVersionForReplication",
      "s3:GetObjectVersionAcl",
      "s3:GetObjectVersionTagging",
      "s3:GetObjectRetention",
      "s3:GetObjectLegalHold",
    ]
    resources = ["${aws_s3_bucket.audit.arn}/*"]
  }

  statement {
    actions   = ["s3:ReplicateObject", "s3:ReplicateTags"]
    resources = ["${aws_s3_bucket.audit_standby[0].arn}/*"]
  }
}

resource "aws_iam_role" "replication" {
  count = local.standby

  name               = "${local.name}-audit-copy"
  assume_role_policy = data.aws_iam_policy_document.replication_trust.json
}

resource "aws_iam_role_policy" "replication" {
  count = local.standby

  role   = aws_iam_role.replication[0].id
  policy = data.aws_iam_policy_document.replication[0].json
}

resource "aws_s3_bucket_replication_configuration" "audit" {
  count = local.standby

  bucket = aws_s3_bucket.audit.id
  role   = aws_iam_role.replication[0].arn

  rule {
    id     = "everything"
    status = "Enabled"

    filter {}

    delete_marker_replication {
      status = "Disabled"
    }

    destination {
      bucket = aws_s3_bucket.audit_standby[0].arn
    }
  }

  depends_on = [aws_s3_bucket_versioning.audit, aws_s3_bucket_versioning.audit_standby]
}
