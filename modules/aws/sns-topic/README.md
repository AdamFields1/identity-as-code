# modules/aws/sns-topic

SNS topics for reports: encrypted under a customer managed key, publishable
by the roles the caller names and by nothing else in the account, TLS only,
with optional email subscriptions.

## Design notes

- **Publishers are named, and everyone else is denied.** The topic policy
  grants `sns:Publish` to the roles in `publisher_role_names` and denies it
  to every principal whose `aws:PrincipalArn` is not one of them. The Deny
  is the statement that matters: inside one account an identity policy
  alone can grant `sns:Publish` to a topic whose policy says nothing about
  the caller, so without it a role with `sns:Publish` on `*` could post a
  clean report. AWS services are not publishers either; a topic an alarm or
  a bucket must publish to is a different shape.
- **A customer managed key is required.** Publishers encrypt under their own
  role, so every publisher must be a user of the key
  (`modules/aws/kms-key`, `user_role_names`); the module takes the key's
  ARN and refuses a topic without one.
- **TLS only.** Every request not over a secure transport is denied.
- **Email subscriptions confirm themselves.** Terraform creates the
  subscription; the recipient's click completes it.

## Usage

```hcl
module "topic" {
  source = "../../modules/aws/sns-topic"

  topics = {
    reports = {
      name                 = "identity-center-drift-prod-reports"
      display_name         = "Identity Center drift"
      kms_key_arn          = module.key.keys["app"].arn
      publisher_role_names = [module.roles.roles["function"].name]
      email_subscriptions  = ["identity-team@example.com"]
    }
  }
}
```

## Inputs

| Name | Type | Description |
|------|------|-------------|
| `topics` | `map(object)` | Topics keyed by logical name: name, display name, key, publisher roles, email subscriptions, tags. |

## Outputs

| Name | Description |
|------|-------------|
| `topics` | Key to `{ name, arn, publisher_role_arns, subscription_count }`. |
