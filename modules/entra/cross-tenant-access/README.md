# modules/entra/cross-tenant-access

Manages the tenant's cross-tenant access policy: the default settings and every
declared partner tenant, owned in full, through the Microsoft Graph provider.
This is the B2B perimeter: which other tenants' users may reach which
applications here, which of this tenant's users may go out to which partners,
whether a partner's MFA and device claims are trusted, and whether users a
partner synchronizes in are accepted.

## Design notes

- **No azuread resource exists for this, so Graph is written directly.**
  `msgraph_update_resource` PATCHes `policies/crossTenantAccessPolicy/default`
  and `policies/crossTenantAccessPolicy/partners/{tenantId}`. The provider
  reads the same `ARM_*` environment as azuread and needs no provider block;
  the identity needs `Policy.Read.All` to plan and
  `Policy.ReadWrite.CrossTenantAccess` to apply, plus `Group.Read.All`,
  `User.Read.All`, and `Application.Read.All` for the name lookups.
- **Owned in full.** Every side the cell declares is the whole side: the
  targets listed are the targets the policy has. On the default policy every
  block is required, because a default has nothing to inherit from. On a
  partner, a block left `null` is sent as JSON `null`, which Graph reads as
  "inherit from the default", so inheritance is a word in the cell rather
  than an omission a reader has to notice.
- **Names for what lives here, labelled ids for what does not.** Outbound
  sides name this tenant's groups, users, and service principals, resolved
  with the plural data sources (`azuread_groups`, `azuread_users`,
  `azuread_service_principals`) one name each, so no group's membership is
  walked. Inbound sides name the partner's people by object id with a label,
  because those ids belong to the other tenant. The partner tenant id is the
  map key and the only other GUID a cell holds; it has no name form.
- **The partner record is created by a person, once.** Graph answers the
  create of a partner with no id, so the provider cannot track the record as
  its own. The module reads the live partner collection, refuses to plan a
  partner whose record is missing with the one call to make in the message,
  and owns the record's settings from then on. Removing a partner is the
  same in reverse: the entry leaves the cell, then a person deletes the
  record. The same is true of a partner's identity synchronization object,
  which the module PATCHes when `inbound_user_sync_allowed` is set.
- **Set semantics, not list semantics.** Graph returns target lists in its
  own order and the provider compares lists positionally, so a correct body
  would otherwise plan an update on every run. The module sorts every target
  list it sends, ignores the body on read, and decides for itself when to
  write: a `terraform_data` per object carries a hash of the desired body
  and, when the live object differs from the desired one as a set, the
  current time; a change to either replaces the update resource, whose
  destroy is a no-op and whose create is the PATCH. A portal edit is a diff
  on the next plan and is reverted on apply. A reordering by Graph is nothing.
  The `default_drift` and `partner_drift` outputs say which it was.
- **Refused, not defaulted.** An access value outside `allowed` and
  `blocked`; a side with the `all` sentinel and named targets, or with
  neither; local groups or UPNs on an inbound side, or external ids on an
  outbound one; an external or application id that is not a lower-case GUID
  or has no label; a partner key that is not a GUID; a partner without a
  name or two with the same one. Each is a message at plan.

## Usage

```hcl
module "cross_tenant_access" {
  source = "../../modules/entra/cross-tenant-access"

  default = {
    b2b_collaboration_inbound   = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    b2b_collaboration_outbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    b2b_direct_connect_inbound  = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    b2b_direct_connect_outbound = { users = { access = "blocked", all = true }, applications = { access = "blocked", all = true } }
    inbound_trust               = { mfa_accepted = false, compliant_device_accepted = false, hybrid_joined_device_accepted = false }
    automatic_user_consent      = { inbound_allowed = false, outbound_allowed = false }
  }

  partners = {
    "33333333-3333-3333-3333-333333333333" = {
      name = "Acquired Co (coexistence)"
      b2b_collaboration_inbound = {
        users        = { access = "allowed", external = [{ id = "55555555-5555-5555-5555-555555555555", label = "ACQ Integration Team, their tenant", type = "group" }] }
        applications = { access = "allowed", office_365 = true, names = ["Example Payroll"] }
      }
      b2b_collaboration_outbound = {
        users        = { access = "allowed", groups = ["ACQ Integration Team"] }
        applications = { access = "allowed", office_365 = true }
      }
      inbound_trust = { mfa_accepted = true, compliant_device_accepted = false, hybrid_joined_device_accepted = false }
    }
  }
}
```

## Inputs

| Name | Type | Description |
|------|------|-------------|
| `default` | `object` | The four B2B sides, inbound trust, and automatic user consent; every block required. |
| `partners` | `map(object)` | Partner tenants keyed by tenant id: a name, the same blocks (null inherits), and `inbound_user_sync_allowed`. |

## Outputs

| Name | Description |
|------|-------------|
| `default_drift` | Whether the live default differed from the declared one at plan time. |
| `partner_drift` | Partner tenant id to the same question. |
| `partners` | Partner tenant id to `{ name, record_exists }`. |
| `group_ids` | Group display name to object id for every group named. |
| `application_ids` | Service principal display name to application id for every application named. |
