output "default_drift" {
  description = "Whether the live default settings differed, as a set, from the declared ones when this plan read them."
  value       = module.cross_tenant_access.default_drift
}

output "partner_drift" {
  description = "Partner tenant id to whether its live settings differed, as a set, from the declared ones when this plan read them."
  value       = module.cross_tenant_access.partner_drift
}

output "partners" {
  description = "Partner tenant id to { name, record_exists }."
  value       = module.cross_tenant_access.partners
}

output "group_ids" {
  description = "Group display name to object id for every group an outbound side named."
  value       = module.cross_tenant_access.group_ids
}

output "application_ids" {
  description = "Service principal display name to application id for every application a side named."
  value       = module.cross_tenant_access.application_ids
}
