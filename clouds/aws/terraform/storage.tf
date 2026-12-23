# Author: Animesh Kumar Dubey
# The audit files. The API gives each file a lock (COMPLIANCE), and until that is over nobody can change
# or delete it, not even the owner of the account.

resource "aws_s3_bucket" "audit" {
  bucket_prefix = "${local.name}-audit-"
  # Only possible from the start. A bucket with locked files cannot be destroyed.
  object_lock_enabled = true
}

resource "aws_s3_bucket_public_access_block" "audit" {
  bucket = aws_s3_bucket.audit.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "audit" {
  bucket = aws_s3_bucket.audit.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "audit" {
  bucket = aws_s3_bucket.audit.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}
