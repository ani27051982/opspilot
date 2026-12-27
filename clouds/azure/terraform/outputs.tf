# Author: Animesh Kumar Dubey
# Values clouds/README.md and clouds/azure/helm/values.yaml need.

output "resource_group" {
  description = "Resource group holding everything."
  value       = azurerm_resource_group.this.name
}

output "tenant_id" {
  description = "Entra ID tenant (for workload identity and Key Vault)."
  value       = data.azurerm_client_config.current.tenant_id
}

output "cluster_name" {
  description = "AKS cluster name."
  value       = azurerm_kubernetes_cluster.this.name
}

output "kubeconfig_command" {
  description = "Adds the cluster to your kubeconfig (then run `kubelogin convert-kubeconfig -l azurecli`)."
  value       = "az aks get-credentials --resource-group ${azurerm_resource_group.this.name} --name ${azurerm_kubernetes_cluster.this.name}"
}

output "oidc_issuer_url" {
  description = "AKS OIDC issuer URL."
  value       = azurerm_kubernetes_cluster.this.oidc_issuer_url
}

output "registry_url" {
  description = "ACR login server for image names."
  value       = azurerm_container_registry.this.login_server
}

output "registry_name" {
  description = "ACR name for `az acr login --name`."
  value       = azurerm_container_registry.this.name
}

output "db_endpoint" {
  description = "PostgreSQL flexible server host name (private DNS)."
  value       = azurerm_postgresql_flexible_server.this.fqdn
}

output "kafka_bootstrap_servers" {
  description = "Event Hubs Kafka endpoint (SASL_SSL, port 9093)."
  value       = "${azurerm_eventhub_namespace.this.name}.servicebus.windows.net:9093"
}

output "redis_endpoint" {
  description = "Azure Managed Redis endpoint (TLS); the full URL with key is the Key Vault secret redis-url."
  value       = "${azurerm_managed_redis.this.hostname}:${azurerm_managed_redis.this.default_database[0].port}"
}

output "key_vault_name" {
  description = "Key Vault name."
  value       = azurerm_key_vault.this.name
}

output "key_vault_uri" {
  description = "Key Vault URI for the External Secrets ClusterSecretStore."
  value       = azurerm_key_vault.this.vault_uri
}

output "secret_names" {
  description = "Key Vault secret names."
  value       = sort(concat(keys(local.generated_secrets), local.owner_secrets))
}

output "audit_endpoint" {
  description = "Address of the audit files, for config.audit.endpoint."
  value       = trimsuffix(azurerm_storage_account.audit.primary_blob_endpoint, "/")
}

output "alb_subnet_id" {
  description = "Subnet id for the ApplicationLoadBalancer custom resource (Application Gateway for Containers)."
  value       = azurerm_subnet.alb.id
}

output "workload_identity_client_ids" {
  description = "Client id per workload; goes into the azure.workload.identity/client-id service-account annotation."
  value       = { for key, identity in azurerm_user_assigned_identity.workload : key => identity.client_id }
}
