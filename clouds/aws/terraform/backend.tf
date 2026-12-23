# Author: Animesh Kumar Dubey
# Remote state. Terraform keeps state locally until you uncomment this block and run
# `terraform init -migrate-state`. The state holds generated passwords (random_password), so
# the bucket must be private, encrypted and versioned. Create it once, outside this module:
#
#   aws s3api create-bucket --bucket <state-bucket> --region <region> \
#     --create-bucket-configuration LocationConstraint=<region>
#   aws s3api put-bucket-versioning --bucket <state-bucket> --versioning-configuration Status=Enabled
#   aws s3api put-public-access-block --bucket <state-bucket> --public-access-block-configuration \
#     BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
#
# terraform {
#   backend "s3" {
#     bucket       = "<state-bucket>"
#     key          = "opspilot/aws/terraform.tfstate"
#     region       = "eu-west-1"
#     encrypt      = true
#     use_lockfile = true # S3-native state locking, no DynamoDB table needed
#   }
# }
