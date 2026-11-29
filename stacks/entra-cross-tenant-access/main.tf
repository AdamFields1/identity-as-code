# entra-cross-tenant-access stack
#
# One deployable unit for a tenant's B2B perimeter: the default cross-tenant
# access settings and every declared partner tenant, as one plan and one
# state file. Order of dependency inside the module:
#
#   name lookups (groups, users, service principals)  -->  bodies
#   live reads (default, partner collection)          -->  drift, the partner precondition
#   bodies + drift                                    -->  the PATCHes
#
# Tenant cells (tenants/azure/<tenant>/entra-cross-tenant-access/) supply
# values only: the default in terragrunt.hcl and the partners in the
# partners.hcl fragment beside it. The only GUIDs a cell carries are the
# partner tenant ids (a tenant has no name form) and, on inbound sides, the
# partner's own object ids beside a label, because those belong to the other
# tenant and nothing here can resolve them.
#
# Cross-stack references are by name. Outbound sides name groups the
# directory provisions (or the lifecycle engine keeps, docs/adr/0023) and
# applications the entra-enterprise-apps cell creates; a name that does not
# exist fails the plan with the name in the error.
#
# Deliberately NOT managed here: the partner record itself and the partner's
# identity synchronization object (both created once by a person with one
# Graph call, as the module README says; the module refuses to plan a
# partner whose record is missing), tenant restrictions, and the inbound
# redemption identity provider configuration.

module "cross_tenant_access" {
  source = "../../modules/entra/cross-tenant-access"

  default  = var.default
  partners = var.partners
}
