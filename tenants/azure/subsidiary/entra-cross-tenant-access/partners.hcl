# Entra subsidiary tenant: the B2B perimeter's partners.
#
# A fragment of ./terragrunt.hcl, included there as "partners": one inputs
# attribute holding partners and nothing else. The header comment in
# terragrunt.hcl describes the whole cell.
#
# One partner: corp. The corp group that collaborates with the subsidiary
# may reach the subsidiary's Office 365; the subsidiary's whole workforce
# may go out to corp's applications, which is where the catalogs live; and
# corp's MFA and device claims are trusted, because corp's Conditional
# Access is this repository's. The subsidiary accepts no synchronization
# inbound: the subsidiary synchronizes its users into corp, not the reverse,
# and the flag for that direction lives in corp's cell.

inputs = {
  partners = {
    "11111111-1111-1111-1111-111111111111" = {
      name = "Corp tenant"
      b2b_collaboration_inbound = {
        users = {
          access   = "allowed"
          external = [{ id = "66666666-6666-6666-6666-666666666666", label = "B2B Subsidiary Collaborators, corp's group", type = "group" }]
        }
        applications = { access = "allowed", office_365 = true }
      }
      b2b_collaboration_outbound = {
        users        = { access = "allowed", all = true }
        applications = { access = "allowed", all = true }
      }
      inbound_trust = {
        mfa_accepted                  = true
        compliant_device_accepted     = true
        hybrid_joined_device_accepted = true
      }
      automatic_user_consent = { inbound_allowed = true, outbound_allowed = true }
    }
  }
}
