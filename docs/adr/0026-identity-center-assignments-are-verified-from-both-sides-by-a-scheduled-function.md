# ADR 0026: Identity Center assignments are verified from both sides by a scheduled function

Status: accepted
Date: 2026-11-29

## Context

The AWS access model in this repository is one artifact: a group named
`AWS-<PARTITION>-<accountId>-<PermissionSetName>` is assigned that
permission set in that account (ADR 0008). Entra owns the group, SCIM
provisions it into the identity store, and `modules/aws/account-assignment`
parses the name and writes the assignment. The plan checks everything the
plan can check: the name parses, the partition matches, the permission set
exists, the group exists.

What no plan can check is what the instance holds that the cell did not
say. An assignment made in the console to a group named `Finance Team`. A
permission set created by hand with a wider policy. A user, not a group,
assigned `PlatformAdmin` during an incident and never removed. A convention
group SCIM provisioned last week, whose assignment the cell has not been
applied for, so a person is in the right Entra group and still cannot sign
in. Each of these is invisible to `terraform plan`, because Terraform plans
what it manages and these are things it does not. On the Azure side this
repository already answers the same question for PIM settings and
eligibilities with Automation runbooks (ADR 0015): the governance that
cannot be a resource because it depends on live data, running on a
schedule, comparing what exists to what was declared, and producing its own
evidence. The AWS side had no equivalent, and the gap was on the account
assignments, the one place where a hand edit grants administrator.

Three ways to close it were considered.

**AWS Config or Security Hub rules.** Both can notice an assignment
change, neither knows the convention, and a custom Config rule is a Lambda
function with a Config wrapper around it and a per-evaluation price. The
rule this estate needs is "does this assignment agree with its group's
name", which is a few lines of logic and a read of two services.

**A step in the release train.** Add a job to `aws-release.yml` that lists
the instance after every apply and compares. It runs only when something is
released, and the hand edit that matters is the one made between releases.

**A scheduled function, as the runbooks are scheduled.** A Lambda function
in the account that administers the instance, as a role that can read the
instance and the identity store and write its own log, queue, and topic,
run daily, with the logic in a pure module that a test can feed an inventory
by hand. It is the runbook pattern in AWS's words, and it gives the
repository the one shape it did not have: a function stack.

## Decision

`functions/identity-center-drift` is the code and
`stacks/apps/aws/identity-center-drift` deploys it, from two new modules
and three that existed.

**The convention is checked from both sides.** `rules.py` takes an
inventory (the permission sets by name, every account assignment with its
principal, the identity store's groups) and reports what does not fit, with
a stable code each: an assignment to a user; an assignment to a group whose
name does not parse, names the other partition, or names a different
account or permission set than the one it is assigned (the name is the
assignment, and this one disagrees with it); a convention group of this
partition with no assignment for the account and permission set its name
says; a permission set the instance holds that the cell does not declare;
and one the cell declares that the instance lacks. A group assigned in the
wrong account counts twice, as an unexpected assignment where it is and a
missing one where its name says, because both statements are true and a
reader repairing it needs both.

**The code is pure where it can be and thin where it must call AWS.**
`rules.py` imports nothing but the standard library; `handler.py` collects
the inventory through boto3 paginators and imports boto3 inside the
functions that need it, so the module imports without the SDK and the
tests run with fake clients that serve pages of one. The tests cover every
finding code from both directions, pagination, a clean instance, the
embedded-metric record, the message text, the environment refusals, and
the handler end to end with a fake boto3.

**A run produces evidence three ways.** A structured log line with the
report, an embedded-metric record (namespace `IdentityAsCode/IdentityCenter`,
dimension `Function`, one metric per finding code and a total) that
CloudWatch turns into metrics without an agent, and an SNS message when
there are findings, or always when the cell says so. A run that raises is
not swallowed: the event lands in the function's dead-letter queue.

**The function module makes the operational decisions once.**
`modules/aws/scheduled-function` zips a source directory at plan time, so a
code change is a plan diff beside the policy change it goes with; runs one
invocation at a time; keeps failures in an encrypted queue named
`<name>-dlq`, so a role's policy can grant on it before it exists and the
role, the key, and the function fit in one plan; encrypts the environment
under the caller's key; writes JSON logs to a log group the caller created
under that key; traces; and lives outside any VPC, with the two checkov
checks that disagree skipped inline with the reason. It refuses a runtime
off the allowlist, an environment key that looks like a secret, and a
schedule that is not `rate()` or `cron()`.

**The report topic trusts one publisher.** `modules/aws/sns-topic` creates
the topic under the key, with a policy that lets the roles the caller names
publish and nothing else in the account, denies non-TLS requests, and
subscribes the cell's addresses, each of which confirms itself.

**The stack holds the names and the policy.** Every name derives from
`app_name` and `environment`. The role's policy is scoped to the instance,
its permission sets, account targets, the identity store, and the function's
own log group, queue, and topic, with no wildcard resource; the X-Ray grant,
which has no resource to scope to, comes from AWS's managed document rather
than being written here with one. The instance ARN, the identity store id,
and the partition's token in the convention are discovered, not typed, and
a partition outside COM and GOV is refused at plan.

**The cell lives where the instance is administered.** Under the account
that is the partition's Identity Center delegated administrator, as an app
cell (ADR 0017), applied in the wave after the account's baseline and
catalog by the release train with no job edit, because the AWS train reads
its waves from `cells.py`.

## Consequences

- **The release train and the function divide the work.** The train
  applies what the cell declares and `plan_gate` says whether the tenant
  matches; the function says what the instance holds that nobody declared.
  A finding is repaired by a pull request against the Identity Center cell
  or by a person removing what a person added. The function writes nothing.
- **`declared_permission_sets` is a second copy of a list.** The Identity
  Center cell declares the permission sets and this cell repeats their
  names, because the two cells are different state files in different
  accounts and a cross-cell dependency across the partition is more
  machinery than a list of four names. A name added to one and not the other
  is a finding on the next run, which is the point.
- **The package is built on the runner.** `archive_file` zips the source
  at plan time; the hash in the plan is what the apply deploys and what a
  reviewer compares. A code signing profile would add an account-level
  resource this stack does not own, and the skip says so.
- **The function reads with paginators and the instance grows.** A few
  hundred assignments is seconds; tens of thousands is minutes and a
  longer timeout, and the collector would then read assignments per account
  rather than per permission set. Nothing in `rules.py` would change.
- **What a first apply should confirm.** That the account the cell is
  addressed to is the instance's administrator, since the data source
  returns nothing otherwise and the plan says so; that the role's scoped
  resources are accepted by the Identity Center and identity store APIs,
  which document resource-level permissions for these actions; that the
  first run's embedded-metric line appears as metrics; and that the
  subscription confirmation mail reached the address the cell names.
