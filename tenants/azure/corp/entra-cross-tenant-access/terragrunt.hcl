# Entra corp tenant cell: the B2B perimeter.
#
# Values only. No resources, no provider configuration, no logic. If you find
# yourself adding a resource here, it belongs in the stack.
#
# The default below is deny by default in both directions, for collaboration
# and for direct connect, with no trust of any partner's MFA or device claims
# and no automatic consent. Every partner is then an explicit exception in
# partners.hcl, the fragment beside this file: the subsidiary, which is the
# same organization in a second tenant, and the acquired organization in its
# coexistence phase (docs/adr/0025). The two inbound sides below use the
# AllUsers sentinel because a blocked side still has to say who it blocks.
#
# The partner tenant ids in partners.hcl are the only GUIDs this cell holds
# (a tenant has no name form); the group names are display names the
# directory provisions and the lifecycle engine keeps, and the application
# names are the display names of ../entra-enterprise-apps.
#
# tenant_id and subscription_id are not set here. root.hcl supplies them from
# ARM_TENANT_ID and ARM_SUBSCRIPTION_ID so no cell ever contains the tenant's
# own GUID.
#
# State key (derived by root.hcl): azure/corp/entra-cross-tenant-access/terraform.tfstate

include "root" {
  path = find_in_parent_folders("root.hcl")
}

# Fragments. One per map the cell sets; this stack composes one.
include "partners" {
  path = "partners.hcl"
}

terraform {
  source = "../../../../stacks/entra-cross-tenant-access"
}

inputs = {
  default = {
    b2b_collaboration_inbound = {
      users        = { access = "blocked", all = true }
      applications = { access = "blocked", all = true }
    }
    b2b_collaboration_outbound = {
      users        = { access = "blocked", all = true }
      applications = { access = "blocked", all = true }
    }
    b2b_direct_connect_inbound = {
      users        = { access = "blocked", all = true }
      applications = { access = "blocked", all = true }
    }
    b2b_direct_connect_outbound = {
      users        = { access = "blocked", all = true }
      applications = { access = "blocked", all = true }
    }
    inbound_trust = {
      mfa_accepted                  = false
      compliant_device_accepted     = false
      hybrid_joined_device_accepted = false
    }
    automatic_user_consent = {
      inbound_allowed  = false
      outbound_allowed = false
    }
  }
}
