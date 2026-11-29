# Refusals and body shapes, proven against mocked providers: no tenant, no
# network. Run from the module directory with `terraform test`.
#
# The azuread mocks answer every name lookup with one placeholder id, which
# is all the module asks of them. The msgraph mock answers both reads (the
# default and the partner collection) from one object: its top level stands
# in for the default policy and its `value` list for the partners, with the
# subsidiary's record present and nothing else, so the "missing partner
# record" refusal has something to refuse.

mock_provider "azuread" {
  mock_data "azuread_groups" {
    defaults = { object_ids = ["bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"] }
  }
  mock_data "azuread_users" {
    defaults = { object_ids = ["cccccccc-cccc-cccc-cccc-cccccccccccc"] }
  }
  mock_data "azuread_service_principals" {
    defaults = { client_ids = ["dddddddd-dddd-dddd-dddd-dddddddddddd"] }
  }
}

mock_provider "msgraph" {
  mock_data "msgraph_resource" {
    defaults = {
      output = {
        all = {
          b2bCollaborationInbound = {
            usersAndGroups = { accessType = "blocked", targets = [{ target = "AllUsers", targetType = "user" }] }
            applications   = { accessType = "blocked", targets = [{ target = "AllApplications", targetType = "application" }] }
          }
          inboundTrust = { isMfaAccepted = false, isCompliantDeviceAccepted = false, isHybridAzureADJoinedDeviceAccepted = false }
          value = [
            {
              tenantId                 = "22222222-2222-2222-2222-222222222222"
              b2bCollaborationInbound  = null
              b2bCollaborationOutbound = null
            }
          ]
        }
      }
    }
  }
}

variables {
  default = {
    b2b_collaboration_inbound   = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    b2b_collaboration_outbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    b2b_direct_connect_inbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    b2b_direct_connect_outbound = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    inbound_trust               = { mfa_accepted = false, compliant_device_accepted = false, hybrid_joined_device_accepted = false }
    automatic_user_consent      = { inbound_allowed = false, outbound_allowed = false }
  }
  partners = {
    "22222222-2222-2222-2222-222222222222" = {
      name = "Subsidiary"
      b2b_collaboration_inbound = {
        users = {
          access = "allowed"
          external = [
            { id = "ffffffff-ffff-ffff-ffff-ffffffffffff", label = "their second group", type = "group" },
            { id = "44444444-4444-4444-4444-444444444444", label = "their first group", type = "group" },
          ]
        }
        applications = { access = "allowed", office_365 = true, names = ["Example Payroll"] }
      }
      b2b_collaboration_outbound = {
        users        = { access = "allowed", groups = ["B2B Subsidiary Collaborators"], user_principal_names = ["akhan@example.com"] }
        applications = { access = "allowed", all = true }
      }
      inbound_trust             = { mfa_accepted = true, compliant_device_accepted = true, hybrid_joined_device_accepted = true }
      inbound_user_sync_allowed = true
    }
  }
}

# ---------------------------------------------------------------------------
# The accepted shape.
# ---------------------------------------------------------------------------

run "plans_sorted_bodies_and_explicit_inheritance" {
  command = plan

  assert {
    condition     = msgraph_update_resource.default.body.b2bCollaborationInbound.usersAndGroups.targets[0].target == "AllUsers"
    error_message = "the default's blocked inbound side carries the AllUsers sentinel"
  }

  assert {
    condition     = msgraph_update_resource.default.body.b2bCollaborationInbound.usersAndGroups.targets[0].targetType == "user"
    error_message = "the AllUsers sentinel carries targetType user, which is Graph's shape"
  }

  assert {
    condition     = msgraph_update_resource.partner["22222222-2222-2222-2222-222222222222"].body.b2bCollaborationInbound.usersAndGroups.targets[0].target == "44444444-4444-4444-4444-444444444444"
    error_message = "external targets are sorted, so the cell's order is cosmetic"
  }

  assert {
    condition     = length(msgraph_update_resource.partner["22222222-2222-2222-2222-222222222222"].body.b2bCollaborationOutbound.usersAndGroups.targets) == 2
    error_message = "an outbound side resolves the group and the user to two targets"
  }

  assert {
    condition = contains([
      for t in msgraph_update_resource.partner["22222222-2222-2222-2222-222222222222"].body.b2bCollaborationOutbound.usersAndGroups.targets : "${t.targetType}:${t.target}"
    ], "group:bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    error_message = "a group named by display name becomes a group target with the resolved object id"
  }

  assert {
    condition = [
      for t in msgraph_update_resource.partner["22222222-2222-2222-2222-222222222222"].body.b2bCollaborationInbound.applications.targets : t.target
    ] == ["Office365", "dddddddd-dddd-dddd-dddd-dddddddddddd"]
    error_message = "application targets are the sentinel and the resolved application id, sorted"
  }

  assert {
    condition     = msgraph_update_resource.partner["22222222-2222-2222-2222-222222222222"].body.b2bDirectConnectInbound == null
    error_message = "a side the partner does not declare is sent as null, which is inherit"
  }

  assert {
    condition     = msgraph_update_resource.partner["22222222-2222-2222-2222-222222222222"].body.automaticUserConsentSettings == null
    error_message = "consent the partner does not declare is sent as null"
  }

  assert {
    condition     = msgraph_update_resource.partner["22222222-2222-2222-2222-222222222222"].body.inboundTrust.isMfaAccepted == true
    error_message = "inbound trust is written in Graph's attribute names"
  }

  assert {
    condition     = length(msgraph_update_resource.identity_sync) == 1 && msgraph_update_resource.identity_sync["22222222-2222-2222-2222-222222222222"].body.userSyncInbound.isSyncAllowed == true
    error_message = "inbound_user_sync_allowed writes the partner's identity synchronization flag"
  }

  assert {
    condition     = output.partners["22222222-2222-2222-2222-222222222222"].record_exists == true
    error_message = "the partner record the mock holds is reported as existing"
  }

  assert {
    condition     = output.default_drift == true
    error_message = "the mocked live default lacks three of the declared blocks, so the default drifts and the trigger carries a timestamp"
  }
}

# ---------------------------------------------------------------------------
# Refusals. Each run changes one thing and expects the named variable or
# resource to fail.
# ---------------------------------------------------------------------------

run "refuses_an_access_value_outside_allowed_and_blocked" {
  command = plan

  variables {
    default = {
      b2b_collaboration_inbound   = { users = { access = "maybe", all = true }, applications = { access = "blocked", all = true } }
      b2b_collaboration_outbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_inbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_outbound = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      inbound_trust               = { mfa_accepted = false, compliant_device_accepted = false, hybrid_joined_device_accepted = false }
      automatic_user_consent      = { inbound_allowed = false, outbound_allowed = false }
    }
  }

  expect_failures = [var.default]
}

run "refuses_the_all_sentinel_beside_named_targets" {
  command = plan

  variables {
    default = {
      b2b_collaboration_inbound   = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true, office_365 = true } }
      b2b_collaboration_outbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_inbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_outbound = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      inbound_trust               = { mfa_accepted = false, compliant_device_accepted = false, hybrid_joined_device_accepted = false }
      automatic_user_consent      = { inbound_allowed = false, outbound_allowed = false }
    }
  }

  expect_failures = [var.default]
}

run "refuses_a_side_with_no_target_at_all" {
  command = plan

  variables {
    default = {
      b2b_collaboration_inbound   = { users = { access = "blocked" }, applications = { access = "blocked", all = true } }
      b2b_collaboration_outbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_inbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_outbound = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      inbound_trust               = { mfa_accepted = false, compliant_device_accepted = false, hybrid_joined_device_accepted = false }
      automatic_user_consent      = { inbound_allowed = false, outbound_allowed = false }
    }
  }

  expect_failures = [var.default]
}

run "refuses_local_groups_on_an_inbound_side" {
  command = plan

  variables {
    default = {
      b2b_collaboration_inbound   = { users = { access = "allowed", groups = ["Some Local Group"] }, applications = { access = "blocked", all = true } }
      b2b_collaboration_outbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_inbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      b2b_direct_connect_outbound = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
      inbound_trust               = { mfa_accepted = false, compliant_device_accepted = false, hybrid_joined_device_accepted = false }
      automatic_user_consent      = { inbound_allowed = false, outbound_allowed = false }
    }
  }

  expect_failures = [var.default]
}

run "refuses_a_partner_key_that_is_not_a_guid" {
  command = plan

  variables {
    partners = {
      "subsidiary" = {
        name                       = "Subsidiary"
        b2b_collaboration_outbound = { users = { access = "allowed", all = true }, applications = { access = "allowed", all = true } }
      }
    }
  }

  expect_failures = [var.partners]
}

run "refuses_two_partners_with_one_name" {
  command = plan

  variables {
    partners = {
      "22222222-2222-2222-2222-222222222222" = { name = "Twin" }
      "33333333-3333-3333-3333-333333333333" = { name = "Twin" }
    }
  }

  expect_failures = [var.partners]
}

run "refuses_an_external_id_without_a_label" {
  command = plan

  variables {
    partners = {
      "22222222-2222-2222-2222-222222222222" = {
        name = "Subsidiary"
        b2b_collaboration_inbound = {
          users        = { access = "allowed", external = [{ id = "44444444-4444-4444-4444-444444444444", label = " " }] }
          applications = { access = "allowed", all = true }
        }
      }
    }
  }

  expect_failures = [var.partners]
}

run "refuses_a_partner_whose_record_does_not_exist" {
  command = plan

  variables {
    partners = {
      "33333333-3333-3333-3333-333333333333" = {
        name                       = "Acquired Co"
        b2b_collaboration_outbound = { users = { access = "allowed", all = true }, applications = { access = "allowed", all = true } }
      }
    }
  }

  expect_failures = [msgraph_update_resource.partner]
}
