# Author: Animesh Kumar Dubey
# Azure Container Registry. The repositories (opspilot-gateway, opspilot-api and so on) are created
# on first push.

resource "azurerm_container_registry" "this" {
  name                          = "acr${local.flat_unique}"
  location                      = azurerm_resource_group.this.location
  resource_group_name           = azurerm_resource_group.this.name
  sku                           = var.acr_sku
  admin_enabled                 = false
  anonymous_pull_enabled        = false
  public_network_access_enabled = true
  tags                          = local.tags
}

# The kubelet identity pulls images; no registry passwords exist.
resource "azurerm_role_assignment" "aks_acr_pull" {
  scope                = azurerm_container_registry.this.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_kubernetes_cluster.this.kubelet_identity[0].object_id
  principal_type       = "ServicePrincipal"
}
