# The cross-tenant access policy: the default settings and every declared
# partner, owned in full, through the Microsoft Graph provider.
#
# This is the B2B perimeter. The default says what any other Entra tenant's
# users may reach here and what this tenant's users may accept elsewhere;
# a partner entry says the same for one named tenant and inherits what it
# does not say. The azuread provider has no resource for any of it, so the
# policy objects are PATCHed with msgraph_update_resource, the way the
# authentication methods policy is written by script (docs/adr/0012): a
# singleton that exists before Terraform and after it, whose properties
# this module owns while it is declared.
#
# Three things shape the code and are worth knowing before reading it.
#
# Names, never ids, for what lives here. Outbound sides name this tenant's
# groups, users, and service principals; the module resolves them. Inbound
# sides name the partner's people by object id, because those ids belong to
# the other tenant and nothing here can resolve them, and the cell carries a
# label beside each so a reviewer knows what the id is. The partner tenant
# id is the key of the map and the only other GUID a cell holds.
#
# The partner record is created once, by a person, outside this module.
# Graph answers POST policies/crossTenantAccessPolicy/partners without an
# id, so the provider cannot track the record as a resource it created. The
# module reads the live partner collection, refuses to plan a partner whose
# record is missing (the error says which call to make), and owns the
# record's body from then on. A partner's removal is the same step in
# reverse, after its entry leaves the cell.
#
# Graph returns target lists in its own order, and the provider reads lists
# positionally, so a body that is correct as a set would plan an update on
# every run. The module therefore sorts every target list it sends, ignores
# the body on read, and decides for itself when to write: a terraform_data
# per object carries a hash of the desired body and, when the live object
# differs from the desired one as a SET, the current time; a change to
# either replaces the update resource (destroy is a no-op, create is the
# PATCH). A portal edit is a diff on the next plan and is reverted on apply;
# a reordering by Graph is nothing.

# ---------------------------------------------------------------------------
# Name resolution. Every name any side mentions, looked up once.
# ---------------------------------------------------------------------------

locals {
  side_keys = {
    b2b_collaboration_inbound   = "b2bCollaborationInbound"
    b2b_collaboration_outbound  = "b2bCollaborationOutbound"
    b2b_direct_connect_inbound  = "b2bDirectConnectInbound"
    b2b_direct_connect_outbound = "b2bDirectConnectOutbound"
  }
  graph_sides = values(local.side_keys)

  # Every owner of a policy object: "default" and each partner tenant id.
  # A side is null when a partner inherits it; the default has no nulls.
  owner_sides = merge(
    { for side in keys(local.side_keys) : "default|${side}" => var.default[side] },
    merge([for tid, p in var.partners : { for side in keys(local.side_keys) : "${tid}|${side}" => p[side] }]...),
  )

  group_names = toset(flatten([for s in local.owner_sides : s == null ? [] : s.users.groups]))
  upns        = toset(flatten([for s in local.owner_sides : s == null ? [] : s.users.user_principal_names]))
  app_names   = toset(flatten([for s in local.owner_sides : s == null ? [] : s.applications.names]))
}

# The plural data sources, one name each: the singular azuread_group walks the
# membership of what it finds, which is slow on a large group and is not the
# question being asked.
data "azuread_groups" "by_name" {
  for_each = local.group_names

  display_names    = [each.value]
  security_enabled = true
}

data "azuread_users" "by_upn" {
  for_each = local.upns

  user_principal_names = [each.value]
}

data "azuread_service_principals" "by_name" {
  for_each = local.app_names

  display_names = [each.value]
}

locals {
  group_ids = { for name, g in data.azuread_groups.by_name : name => one(g.object_ids) }
  user_ids  = { for upn, u in data.azuread_users.by_upn : upn => one(u.object_ids) }
  # A cross-tenant target names an application by its application (client) id.
  app_ids = { for name, sp in data.azuread_service_principals.by_name : name => one(sp.client_ids) }
}

# ---------------------------------------------------------------------------
# The bodies Graph receives. Targets are sorted so the body is the same text
# for the same set; a null side on a partner is an explicit null, inherit.
# ---------------------------------------------------------------------------

locals {
  side_bodies = {
    for key, s in local.owner_sides : key => s == null ? null : {
      usersAndGroups = {
        accessType = s.users.access
        targets = [
          for t in sort(distinct(concat(
            s.users.all ? ["user:AllUsers"] : [],
            [for g in s.users.groups : "group:${local.group_ids[g]}"],
            [for u in s.users.user_principal_names : "user:${local.user_ids[u]}"],
            [for e in s.users.external : "${e.type}:${e.id}"],
          ))) : { target = split(":", t)[1], targetType = split(":", t)[0] }
        ]
      }
      applications = {
        accessType = s.applications.access
        targets = [
          for t in sort(distinct(concat(
            s.applications.all ? ["AllApplications"] : [],
            s.applications.office_365 ? ["Office365"] : [],
            [for n in s.applications.names : local.app_ids[n]],
            [for a in s.applications.app_ids : a.id],
          ))) : { target = t, targetType = "application" }
        ]
      }
    }
  }

  owners = merge({ default = var.default }, var.partners)

  bodies = {
    for owner, spec in local.owners : owner => {
      b2bCollaborationInbound  = local.side_bodies["${owner}|b2b_collaboration_inbound"]
      b2bCollaborationOutbound = local.side_bodies["${owner}|b2b_collaboration_outbound"]
      b2bDirectConnectInbound  = local.side_bodies["${owner}|b2b_direct_connect_inbound"]
      b2bDirectConnectOutbound = local.side_bodies["${owner}|b2b_direct_connect_outbound"]
      inboundTrust = spec.inbound_trust == null ? null : {
        isMfaAccepted                       = spec.inbound_trust.mfa_accepted
        isCompliantDeviceAccepted           = spec.inbound_trust.compliant_device_accepted
        isHybridAzureADJoinedDeviceAccepted = spec.inbound_trust.hybrid_joined_device_accepted
      }
      automaticUserConsentSettings = spec.automatic_user_consent == null ? null : {
        inboundAllowed  = spec.automatic_user_consent.inbound_allowed
        outboundAllowed = spec.automatic_user_consent.outbound_allowed
      }
    }
  }

  default_body   = local.bodies["default"]
  partner_bodies = { for tid in keys(var.partners) : tid => local.bodies[tid] }
}

# ---------------------------------------------------------------------------
# What the tenant holds now. One read of the default and one of the partner
# collection (every partner's full body comes back in it), compared to the
# desired bodies as sets.
# ---------------------------------------------------------------------------

data "msgraph_resource" "default" {
  url                    = "policies/crossTenantAccessPolicy/default"
  response_export_values = { all = "@" }
}

data "msgraph_resource" "partners" {
  url                    = "policies/crossTenantAccessPolicy/partners"
  response_export_values = { all = "@" }
}

locals {
  live_partners = { for p in try(data.msgraph_resource.partners.output.all.value, []) : lower(tostring(p.tenantId)) => p }

  # Desired and live, side by side under one comprehension, so the canonical
  # form is written once. A missing live partner canonicalises to all nulls.
  compared = merge(
    { "desired|default" = local.default_body },
    { for tid, b in local.partner_bodies : "desired|${tid}" => b },
    { "live|default" = data.msgraph_resource.default.output.all },
    { for tid in keys(var.partners) : "live|${tid}" => lookup(local.live_partners, tid, {}) },
  )

  canonical = {
    for key, b in local.compared : key => {
      sides = {
        for g in local.graph_sides : g => try(b[g], null) == null ? null : {
          users = try(b[g].usersAndGroups, null) == null ? null : {
            access  = lower(tostring(b[g].usersAndGroups.accessType))
            targets = sort([for t in b[g].usersAndGroups.targets : "${lower(tostring(t.targetType))}:${lower(tostring(t.target))}"])
          }
          applications = try(b[g].applications, null) == null ? null : {
            access  = lower(tostring(b[g].applications.accessType))
            targets = sort([for t in b[g].applications.targets : lower(tostring(t.target))])
          }
        }
      }
      trust = try(b.inboundTrust, null) == null ? null : {
        mfa       = tobool(b.inboundTrust.isMfaAccepted)
        compliant = tobool(b.inboundTrust.isCompliantDeviceAccepted)
        hybrid    = tobool(b.inboundTrust.isHybridAzureADJoinedDeviceAccepted)
      }
      consent = try(b.automaticUserConsentSettings, null) == null ? null : {
        inbound  = tobool(b.automaticUserConsentSettings.inboundAllowed)
        outbound = tobool(b.automaticUserConsentSettings.outboundAllowed)
      }
    }
  }

  drift = {
    for owner in keys(local.owners) : owner =>
    jsonencode(local.canonical["desired|${owner}"]) != jsonencode(local.canonical["live|${owner}"])
  }
}

# ---------------------------------------------------------------------------
# The writes. A terraform_data per object decides when; the update resource
# carries the body and ignores what Graph reads back.
# ---------------------------------------------------------------------------

resource "terraform_data" "default_body" {
  input = local.drift["default"] ? "${sha256(jsonencode(local.default_body))}|${timestamp()}" : sha256(jsonencode(local.default_body))
}

resource "msgraph_update_resource" "default" {
  url  = "policies/crossTenantAccessPolicy/default"
  body = local.default_body

  lifecycle {
    ignore_changes       = [body]
    replace_triggered_by = [terraform_data.default_body]
  }
}

resource "terraform_data" "partner_body" {
  for_each = local.partner_bodies

  input = local.drift[each.key] ? "${sha256(jsonencode(each.value))}|${timestamp()}" : sha256(jsonencode(each.value))
}

resource "msgraph_update_resource" "partner" {
  for_each = local.partner_bodies

  url  = "policies/crossTenantAccessPolicy/partners/${each.key}"
  body = each.value

  lifecycle {
    ignore_changes       = [body]
    replace_triggered_by = [terraform_data.partner_body[each.key]]

    precondition {
      condition     = contains(keys(local.live_partners), each.key)
      error_message = "Partner ${each.key} (${var.partners[each.key].name}) has no record in this tenant's cross-tenant access policy. Create it once, by a person with Policy.ReadWrite.CrossTenantAccess: POST policies/crossTenantAccessPolicy/partners with the body {\"tenantId\": \"${each.key}\"}, then plan again. The module owns the record's settings from then on; it never creates or deletes the record."
    }
  }
}

# The partner's identity synchronization policy: whether users the partner
# synchronizes into this tenant are accepted. The object is created by the
# first cross-tenant synchronization configuration or by one Graph PUT; this
# module PATCHes the one flag a target tenant decides.
resource "msgraph_update_resource" "identity_sync" {
  for_each = { for tid, p in var.partners : tid => p if p.inbound_user_sync_allowed != null }

  url = "policies/crossTenantAccessPolicy/partners/${each.key}/identitySynchronization"
  body = {
    userSyncInbound = { isSyncAllowed = each.value.inbound_user_sync_allowed }
  }

  depends_on = [msgraph_update_resource.partner]
}
