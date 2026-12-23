# Author: Animesh Kumar Dubey
# Remote state. Terraform keeps state locally until you uncomment this block and run
# `terraform init -migrate-state`. The state holds generated passwords (random_password), so
# the storage account must be private, with blob versioning and soft delete. Create it once:
#
#   az group create -n <state-rg> -l <region>
#   az storage account create -n <stateaccount> -g <state-rg> -l <region> --sku Standard_ZRS \
#     --min-tls-version TLS1_2 --allow-blob-public-access false
#   az storage container create -n tfstate --account-name <stateaccount> --auth-mode login
#
# terraform {
#   backend "azurerm" {
#     resource_group_name  = "<state-rg>"
#     storage_account_name = "<stateaccount>"
#     container_name       = "tfstate"
#     key                  = "opspilot/azure/terraform.tfstate"
#     use_azuread_auth     = true # needs "Storage Blob Data Contributor" on the account
#   }
# }
