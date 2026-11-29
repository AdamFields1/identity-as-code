# Entra corp tenant: the B2B perimeter's partners.
#
# A fragment of ./terragrunt.hcl, included there as "partners": one inputs
# attribute holding partners and nothing else. Values only, as the cell is;
# the header comment in terragrunt.hcl describes the whole cell.
#
# Each entry is one tenant this tenant has a relationship with, keyed by its
# tenant id, named so a reviewer knows whose it is, and carrying only the
# sides it owns; a side it does not carry inherits the default (deny). An
# inbound side names the PARTNER's people by object id with a label, because
# those ids are theirs and nothing here can resolve them; an outbound side
# names OUR groups by display name.
#
# The record for each partner was created once by a person (stack README,
# "Two steps for a new partner"); the plan refuses an entry whose record is
# missing and says which call to make.

inputs = {
  partners = {
    # The subsidiary: the same organization in a second tenant (docs/adr/0017,
    # the subsidiary cells). Their whole workforce may reach the two SAML
    # applications corp onboards and Office 365; a corp group may go out to
    # anything of theirs; their MFA and device claims are trusted, because the
    # subsidiary's Conditional Access is this repository's; consent flows both
    # ways; and the users they synchronize into corp are accepted.
    "22222222-2222-2222-2222-222222222222" = {
      name = "Subsidiary tenant"
      b2b_collaboration_inbound = {
        users = {
          access   = "allowed"
          external = [{ id = "44444444-4444-4444-4444-444444444444", label = "SUB All Workforce, the subsidiary's group", type = "group" }]
        }
        applications = {
          access     = "allowed"
          office_365 = true
          names      = ["Google Workspace", "Example Payroll"]
        }
      }
      b2b_collaboration_outbound = {
        users        = { access = "allowed", groups = ["B2B Subsidiary Collaborators"] }
        applications = { access = "allowed", all = true }
      }
      inbound_trust = {
        mfa_accepted                  = true
        compliant_device_accepted     = true
        hybrid_joined_device_accepted = true
      }
      automatic_user_consent    = { inbound_allowed = true, outbound_allowed = true }
      inbound_user_sync_allowed = true
    }

    # The acquired organization, coexistence phase (docs/adr/0025). One of
    # their groups may reach one application and Office 365 here; one of our
    # groups may go out to their Office 365; their MFA is trusted so the
    # integration team is not prompted twice, their devices are not, because
    # their device posture is not yet this repository's. Consent inherits
    # the default (off), direct connect inherits the default (blocked), and
    # there is no synchronization yet: that is the consolidation phase, and
    # it is a later pull request.
    "33333333-3333-3333-3333-333333333333" = {
      name = "Acquired Co (coexistence)"
      b2b_collaboration_inbound = {
        users = {
          access   = "allowed"
          external = [{ id = "55555555-5555-5555-5555-555555555555", label = "ACQ Integration Team, their tenant", type = "group" }]
        }
        applications = {
          access     = "allowed"
          office_365 = true
          names      = ["Example Payroll"]
        }
      }
      b2b_collaboration_outbound = {
        users        = { access = "allowed", groups = ["ACQ Integration Team"] }
        applications = { access = "allowed", office_365 = true }
      }
      inbound_trust = {
        mfa_accepted                  = true
        compliant_device_accepted     = false
        hybrid_joined_device_accepted = false
      }
    }
  }
}
