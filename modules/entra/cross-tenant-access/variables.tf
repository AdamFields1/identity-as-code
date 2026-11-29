# ---------------------------------------------------------------------------
# The shapes. A "side" is one direction of one B2B feature: who (users and
# groups) and what (applications), each with an access type and targets.
#
#   users.access / applications.access : allowed or blocked
#   users.all                          : the AllUsers sentinel
#   users.groups                       : this tenant's security groups by display
#                                        name (outbound sides only: outbound says
#                                        which of OUR people may go out)
#   users.user_principal_names         : this tenant's users by UPN (outbound only)
#   users.external                     : the PARTNER tenant's object ids with a label
#                                        (inbound sides only: inbound says which of
#                                        THEIR people may come in, and their ids are
#                                        not resolvable here)
#   applications.all / office_365      : the AllApplications and Office365 sentinels
#   applications.names                 : service principals in this tenant by display
#                                        name, resolved to the application (client) id
#   applications.app_ids               : application ids with a label, for an
#                                        application that has no service principal here
#
# Every side that is declared is owned in full: the targets the cell lists are
# the targets the policy has, in both directions, and anything added in the
# portal is a diff. On the default policy every side is required. On a
# partner a side left null is sent as JSON null, which Graph reads as "inherit
# from the default", so inheritance is a word in the cell and not an omission.
# ---------------------------------------------------------------------------

variable "default" {
  description = <<-EOT
    The tenant's default cross-tenant access settings, owned in full: the four B2B
    sides (collaboration and direct connect, inbound and outbound), the inbound trust
    settings (whether MFA and device claims from any partner are accepted), and the
    automatic user consent settings. A default has nothing to inherit from, so every
    block is required; a block this module did not send would be whatever the portal
    last said.
  EOT

  type = object({
    b2b_collaboration_inbound = object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    })
    b2b_collaboration_outbound = object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    })
    b2b_direct_connect_inbound = object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    })
    b2b_direct_connect_outbound = object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    })
    inbound_trust = object({
      mfa_accepted                  = bool
      compliant_device_accepted     = bool
      hybrid_joined_device_accepted = bool
    })
    automatic_user_consent = object({
      inbound_allowed  = bool
      outbound_allowed = bool
    })
  })

  validation {
    condition = alltrue([
      for s in [var.default.b2b_collaboration_inbound, var.default.b2b_collaboration_outbound, var.default.b2b_direct_connect_inbound, var.default.b2b_direct_connect_outbound] :
      contains(["allowed", "blocked"], s.users.access) && contains(["allowed", "blocked"], s.applications.access)
    ])
    error_message = "Every access value on the default policy must be allowed or blocked."
  }

  validation {
    condition = alltrue([
      for s in [var.default.b2b_collaboration_inbound, var.default.b2b_collaboration_outbound, var.default.b2b_direct_connect_inbound, var.default.b2b_direct_connect_outbound] :
      (s.users.all ? length(s.users.groups) + length(s.users.user_principal_names) + length(s.users.external) == 0 : length(s.users.groups) + length(s.users.user_principal_names) + length(s.users.external) > 0)
      && (s.applications.all ? !s.applications.office_365 && length(s.applications.names) + length(s.applications.app_ids) == 0 : (s.applications.office_365 || length(s.applications.names) + length(s.applications.app_ids) > 0))
    ])
    error_message = "Every side of the default policy names its targets: either the all sentinel alone, or at least one named target; never both and never none."
  }

  validation {
    condition = (
      length(var.default.b2b_collaboration_inbound.users.groups) + length(var.default.b2b_collaboration_inbound.users.user_principal_names) == 0
      && length(var.default.b2b_direct_connect_inbound.users.groups) + length(var.default.b2b_direct_connect_inbound.users.user_principal_names) == 0
      && length(var.default.b2b_collaboration_outbound.users.external) == 0
      && length(var.default.b2b_direct_connect_outbound.users.external) == 0
    )
    error_message = "An inbound side names the partner's people (external) and an outbound side names this tenant's (groups, user_principal_names); the default policy has them the other way round."
  }

  validation {
    condition = alltrue(flatten([
      for s in [var.default.b2b_collaboration_inbound, var.default.b2b_collaboration_outbound, var.default.b2b_direct_connect_inbound, var.default.b2b_direct_connect_outbound] : concat(
        [for e in s.users.external : can(regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", e.id)) && contains(["user", "group"], e.type) && length(trimspace(e.label)) > 0],
        [for a in s.applications.app_ids : can(regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", a.id)) && length(trimspace(a.label)) > 0],
      )
    ]))
    error_message = "external entries carry a lower-case GUID, a type of user or group, and a label; app_ids entries carry a lower-case GUID and a label."
  }
}

variable "partners" {
  description = <<-EOT
    Partner tenants keyed by tenant id (the only GUID a cell carries for this stack: a
    partner tenant has no name form). Each carries a name, so a reviewer knows whose
    tenant that is, and the same blocks as the default. A block left null inherits
    from the default and is sent as an explicit null so the policy says so.
    inbound_user_sync_allowed, when set, writes the partner's identity synchronization
    policy (whether users the partner synchronizes into this tenant are accepted).

    The partner record itself is created once, outside this module, with one Graph
    call (POST policies/crossTenantAccessPolicy/partners with the tenantId): the
    provider cannot own that record because the collection answers a create with no
    id. The module refuses to plan a partner whose record does not exist, with the
    call to make in the message.
  EOT

  type = map(object({
    name = string
    b2b_collaboration_inbound = optional(object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    }))
    b2b_collaboration_outbound = optional(object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    }))
    b2b_direct_connect_inbound = optional(object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    }))
    b2b_direct_connect_outbound = optional(object({
      users = object({
        access               = string
        all                  = optional(bool, false)
        groups               = optional(list(string), [])
        user_principal_names = optional(list(string), [])
        external             = optional(list(object({ id = string, label = string, type = optional(string, "group") })), [])
      })
      applications = object({
        access     = string
        all        = optional(bool, false)
        office_365 = optional(bool, false)
        names      = optional(list(string), [])
        app_ids    = optional(list(object({ id = string, label = string })), [])
      })
    }))
    inbound_trust = optional(object({
      mfa_accepted                  = bool
      compliant_device_accepted     = bool
      hybrid_joined_device_accepted = bool
    }))
    automatic_user_consent = optional(object({
      inbound_allowed  = bool
      outbound_allowed = bool
    }))
    inbound_user_sync_allowed = optional(bool)
  }))
  default = {}

  validation {
    condition     = alltrue([for id in keys(var.partners) : can(regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", id))])
    error_message = "partners is keyed by the partner tenant id, a lower-case GUID."
  }

  validation {
    condition     = alltrue([for p in var.partners : length(trimspace(p.name)) > 0]) && length(distinct([for p in var.partners : p.name])) == length(var.partners)
    error_message = "Every partner carries a name, and no two partners share one."
  }

  validation {
    condition = alltrue(flatten([
      for p in var.partners : [
        for s in [p.b2b_collaboration_inbound, p.b2b_collaboration_outbound, p.b2b_direct_connect_inbound, p.b2b_direct_connect_outbound] :
        s == null ? true : (
          contains(["allowed", "blocked"], s.users.access) && contains(["allowed", "blocked"], s.applications.access)
          && (s.users.all ? length(s.users.groups) + length(s.users.user_principal_names) + length(s.users.external) == 0 : length(s.users.groups) + length(s.users.user_principal_names) + length(s.users.external) > 0)
          && (s.applications.all ? !s.applications.office_365 && length(s.applications.names) + length(s.applications.app_ids) == 0 : (s.applications.office_365 || length(s.applications.names) + length(s.applications.app_ids) > 0))
        )
      ]
    ]))
    error_message = "Every declared side of a partner has access values of allowed or blocked and names its targets: the all sentinel alone, or at least one named target; never both and never none."
  }

  validation {
    condition = alltrue(flatten([
      for p in var.partners : [
        p.b2b_collaboration_inbound == null ? true : length(p.b2b_collaboration_inbound.users.groups) + length(p.b2b_collaboration_inbound.users.user_principal_names) == 0,
        p.b2b_direct_connect_inbound == null ? true : length(p.b2b_direct_connect_inbound.users.groups) + length(p.b2b_direct_connect_inbound.users.user_principal_names) == 0,
        p.b2b_collaboration_outbound == null ? true : length(p.b2b_collaboration_outbound.users.external) == 0,
        p.b2b_direct_connect_outbound == null ? true : length(p.b2b_direct_connect_outbound.users.external) == 0,
      ]
    ]))
    error_message = "An inbound side names the partner's people (external) and an outbound side names this tenant's (groups, user_principal_names); a partner has them the other way round."
  }

  validation {
    condition = alltrue(flatten([
      for p in var.partners : [
        for s in [p.b2b_collaboration_inbound, p.b2b_collaboration_outbound, p.b2b_direct_connect_inbound, p.b2b_direct_connect_outbound] :
        s == null ? [true] : concat(
          [for e in s.users.external : can(regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", e.id)) && contains(["user", "group"], e.type) && length(trimspace(e.label)) > 0],
          [for a in s.applications.app_ids : can(regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", a.id)) && length(trimspace(a.label)) > 0],
        )
      ]
    ]))
    error_message = "external entries carry a lower-case GUID, a type of user or group, and a label; app_ids entries carry a lower-case GUID and a label."
  }
}
