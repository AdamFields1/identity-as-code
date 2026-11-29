# ADR 0025: An acquired organization is integrated in phases, and the B2B perimeter is the first cell

Status: accepted
Date: 2026-11-29

## Context

This repository already holds two tenants of one organization, corp and a
subsidiary, and the shapes that keep them apart and together: Conditional
Access and PIM per tenant, inbound collaboration confined to the subsidiary
(README, "Multi-Tenant Identity Architecture"), Okta federated to corp as its
upstream identity provider (ADR 0022), and a lifecycle engine that owns who
exists (ADR 0023). What it did not hold was the shape of the event that
creates a second tenant in the first place: an acquisition.

An acquired organization arrives with a directory of its own, an identity
provider of its own, applications its people cannot work without, and a
deadline by which the two companies are supposed to behave as one. The
first identity decision after the announcement is usually made in a portal
by whoever is asked first, and it is usually the same decision: open
inbound B2B collaboration to the whole acquired tenant, so the integration
team can get into the shared sites by Monday. From then on every user of
the acquired tenant is one invitation away from every application the
default allows, the acquired tenant's MFA is either trusted blindly or not
at all, and nobody can say, six months later, which of the two companies'
controls a given session passed through. The consolidation that was
supposed to follow is deferred, because the coexistence works well enough
and the next deadline is closer.

The repository's view is that this is a sequence of cells, not a portal
afternoon, and that the first of them is the one nobody writes down: the
cross-tenant access policy, the B2B perimeter. It decides, per partner
tenant and per direction, which of their people may reach which of our
applications and which of our people may go out to theirs, whether their
MFA and device claims are accepted in place of ours, whether users they
synchronize in are accepted, and whether consent flows automatically. Until
this change the repository had no shape for it, so the perimeter of the one
subsidiary it already had was a portal setting, and the acquisition story
began with a gap.

Two ways to carry the policy were considered, because the azuread provider
has no resource for it.

**Desired-state JSON and a script, as the authentication methods policy
is (ADR 0012).** The pattern exists and works. But that policy is one
singleton with method sub-objects whose collection semantics are hostile to
a provider; the cross-tenant access policy is one default plus a collection
of partner objects, each a plain PATCH target, which is exactly the shape a
Terraform resource is for, and the partner map is the kind of value a
reviewer should diff in a cell beside the other cells, with a plan.

**The Microsoft Graph provider.** `msgraph_update_resource` PATCHes an
existing Graph object and reads it back; it reads the same `ARM_*`
environment as azuread and needs no provider block. Two limits shaped the
module. The provider cannot own the partner record, because Graph answers
its creation with no id to track; and the provider reads lists
positionally, while Graph returns target lists in its own order, so a body
that is right as a set would plan an update on every run.

## Decision

An acquired organization is integrated in three phases, each a pull request
or a few, each leaving the estate in a state that can be held for as long
as the business needs, and the first of them is a cell in this repository.

**Phase one, coexistence: the perimeter.** Before any user of the acquired
tenant is invited anywhere, `tenants/azure/corp/entra-cross-tenant-access`
gains a partner entry for their tenant: the one group of theirs that may
come in (by object id with a label, because it is their id), the one or two
applications it may reach here, the one group of ours that may go out and
to what, whether their MFA is trusted (yes, so the integration team is not
prompted twice) and whether their device claims are (no, until their device
posture is this repository's), and nothing else, because everything not
said inherits a default that is deny in both directions. The acquired
organization keeps its directory, its identity provider, and its
applications; its people are guests here, scoped by that entry. The
detection `cross_tenant_access_setting_changed` watches the entry from the
other side.

**Phase two, convergence: the catalogs and the trust.** The acquired
applications that will survive are onboarded into the catalogs this
repository already has (`okta-applications`, `entra-enterprise-apps`, ADR
0020 and ADR 0021) as values, assigned to groups; the acquired identity
provider, if it stays for a while, becomes a second upstream identity
provider in the Okta federation cell with its own routing rule (ADR 0022);
the partner entry grows the synchronization flag so their users become
members here rather than guests, and the Conditional Access cells gain
nothing, because synchronized members are already in scope of every policy
that says All users. Each of those is a pull request against a cell that
exists.

**Phase three, consolidation: the directory.** The acquired workforce
becomes workers in this tenant's HCM feed, and the lifecycle engine (ADR
0023) provisions them: a second feed source is a second id namespace, the
way contingent workers already are, and every account name is issued
against this tenant's ledger and the reserved names of both companies'
downstream systems, so the collision that an acquisition produces (two
`jsmith`, two `payroll@`) is refused before the first morning rather than
discovered on it. The partner entry then shrinks to what remains of the
acquired tenant, and when nothing remains, the entry leaves the fragment
and a person deletes the record.

**The module owns the policy in full, through Graph, and works around the
provider's two limits honestly.** `modules/entra/cross-tenant-access`
PATCHes the default and every declared partner; every block of the default
is required and a partner block left null is sent as JSON null, which Graph
reads as inherit, so the policy says what the cell says. Outbound sides
name this tenant's groups, users, and applications and the module resolves
them with the plural data sources one name each; inbound sides name the
partner's people by labelled id. The partner record is created once by a
person with one Graph call, and the module reads the live collection and
refuses to plan a partner whose record is missing, with that call in the
error; it never creates or deletes a record. Target lists are sorted on the
way out, the body is ignored on read, and a `terraform_data` per object
carries a hash of the desired body and, when the live object differs from
the desired one as a set, the current time, so a change to either replaces
the update resource and PATCHes: a portal edit is a diff on the next plan
and is reverted on apply, and a reordering by Graph is nothing.

**Both tenants get a cell, and each names the other.** Corp's default is
deny in both directions with the subsidiary and the acquired organization
as partners; the subsidiary's default is the same with corp as its only
partner, because inbound collaboration from outside the organization is
confined to corp and the acquired organization reaches the subsidiary, if
it ever needs to, through corp. The subsidiary accepts no synchronization
inbound; it synchronizes its users into corp, and that flag lives in corp's
cell.

## Consequences

- **The first acquisition pull request is small and reviewable.** One
  partner entry with a name, two groups, two applications, and two
  booleans, against a default that is already deny. A reviewer who has
  never opened the cross-tenant access blade can read it, and the plan
  shows one PATCH.
- **Two steps per partner, and the plan says so.** The record is created
  by a person and the entry by a pull request; the plan is red with the
  Graph call in the error until the record exists. This is the same split
  as the Okta federation bootstrap (ADR 0022): a value the other side
  mints, crossed once by a person, and everything after it declared.
- **Drift is detected as a set and repaired on apply.** The `default_drift`
  and `partner_drift` outputs say whether the tenant had moved, and the
  apply after a drifted plan writes the declared body. The cost is one
  Graph read of the default and one of the partner collection per plan,
  and a `terraform_data` per object whose input carries a timestamp only
  while drift exists.
- **Inbound targets are ids with labels, and that is the honest shape.**
  A partner's group id cannot be resolved from here, so the cell carries
  it with a label, and the lint's placeholder rule holds for it as for any
  id. When the partner is the subsidiary, the label and the group's display
  name in the subsidiary's own cells are the reviewer's cross-check.
- **Tenant restrictions and the redemption identity provider
  configuration are out of scope.** Both live on the same policy object;
  neither is part of the acquisition story this record tells, and a shape
  for either is a later change to the same module.
- **What a first apply should confirm.** That the plan identity's Graph
  permissions cover the three lookups and the policy read, and the apply
  identity's cover `Policy.ReadWrite.CrossTenantAccess`; that the second
  plan after the first apply reads no change, which is the set comparison
  working against a live Graph that reorders targets; that a target added
  in the portal shows as `partner_drift = true` and a replace of the update
  resource, and is gone after apply; and that a partner's identity
  synchronization object exists before `inbound_user_sync_allowed` is set,
  since the PATCH has nothing to patch otherwise.
