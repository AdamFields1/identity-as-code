# ---------------------------------------------------------------------------
# Tenant identity. Consumed by the Terragrunt-generated provider blocks, never by
# resources directly. Credentials are not variables: the providers use OIDC
# (use_oidc) so no secret touches disk or state.
# ---------------------------------------------------------------------------

variable "tenant_id" {
  description = "Entra tenant ID (GUID). Not a secret; a tenant ID is discoverable from any of its domains."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", var.tenant_id))
    error_message = "tenant_id must be a GUID."
  }
}

# Consumed by the Terragrunt-generated provider block (tenants/azure/root.hcl), which tflint
# does not see when it lints the stack alone; the stack declares it under the
# contract that root states, and a cell never sets it.
# tflint-ignore: terraform_unused_declarations
variable "subscription_id" {
  description = "Azure subscription ID for the azurerm provider. Unused by this Entra-only stack but required by the generated provider block."
  type        = string
  default     = null

  validation {
    condition     = var.subscription_id == null || can(regex("^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", var.subscription_id))
    error_message = "subscription_id must be a GUID when set."
  }
}

# ---------------------------------------------------------------------------
# The policy. Same shapes as modules/entra/cross-tenant-access, which also
# holds the refusals; the stack adds the one check that spans the two maps.
# ---------------------------------------------------------------------------

variable "default" {
  description = "The tenant's default cross-tenant access settings, owned in full. See modules/entra/cross-tenant-access."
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
}

variable "partners" {
  description = "Partner tenants keyed by tenant id. See modules/entra/cross-tenant-access."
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
    condition     = !contains(keys(var.partners), lower(var.tenant_id))
    error_message = "A tenant cannot be its own partner: the partners map names this tenant's own id."
  }
}
