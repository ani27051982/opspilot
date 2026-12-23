# Author: Animesh Kumar Dubey
# Remote state. Terraform keeps state locally until you uncomment this block and run
# `terraform init -migrate-state`. The state holds generated passwords (random_password), so
# the bucket must be private and versioned. Create it once:
#
#   gcloud storage buckets create gs://<state-bucket> --location=<region> \
#     --uniform-bucket-level-access --public-access-prevention
#   gcloud storage buckets update gs://<state-bucket> --versioning
#
# terraform {
#   backend "gcs" {
#     bucket = "<state-bucket>"
#     prefix = "opspilot/gcp"
#   }
# }
