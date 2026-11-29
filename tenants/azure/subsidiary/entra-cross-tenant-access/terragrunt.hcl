# Entra subsidiary tenant cell: the B2B perimeter.
#
# Values only. Same stack as corp. The default is the same deny-by-default in
# both directions; the one difference is in partners.hcl: the subsidiary
# names corp and nothing else, because inbound collaboration from outside the
# organization is confined to corp (README, "Multi-Tenant Identity
# Architecture") and the acquired organization reaches the subsidiary, if it
# ever needs to, through corp.
#
# tenant_id and subscription_id are not set here. root.hcl supplies them from
# ARM_TENANT_ID and ARM_SUBSCRIPTION_ID.
#
# State key (derived by root.hcl): azure/subsidiary/entra-cross-tenant-access/terraform.tfstate

include "root" {
  path = find_in_parent_folders("root.hcl")
}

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
