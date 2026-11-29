output "default_drift" {
  description = "True when the tenant's live default settings differ, as a set, from the declared ones at plan time; the apply that follows writes the declared ones."
  value       = local.drift["default"]
}

output "partner_drift" {
  description = "Partner tenant id to whether its live settings differ, as a set, from the declared ones at plan time."
  value       = { for tid in keys(var.partners) : tid => local.drift[tid] }
}

output "partners" {
  description = "Partner tenant id to { name, record_exists }: whether the partner record was present in the tenant when the plan read it."
  value = {
    for tid, p in var.partners : tid => {
      name          = p.name
      record_exists = contains(keys(local.live_partners), tid)
    }
  }
}

output "group_ids" {
  description = "Group display name to object id, for every group an outbound side named."
  value       = local.group_ids
}

output "application_ids" {
  description = "Service principal display name to application (client) id, for every application a side named."
  value       = local.app_ids
}
