# modules/aws/scheduled-function

Scheduled Lambda functions: the AWS form of the governance this repository
runs as Azure Automation runbooks, offered as a shape with the operational
decisions made. Code from this repository zipped at plan time, one
invocation at a time, failures kept in an encrypted dead-letter queue,
environment and logs under the caller's key, JSON logs, traces on, no VPC.

## Design notes

- **The package is the repository's.** `source_dir` is zipped by the
  `archive` provider at plan time under the root module's `.terraform`
  directory, and its hash is the function's `source_code_hash`, so a code
  change is a plan diff beside the policy change it goes with. No artifact
  bucket, no upload step.
- **The role and the key come from the caller.** The role is a
  `modules/aws/iam-service-role` role trusting `lambda`; the key is a
  `modules/aws/kms-key` key the role is a user of. The module takes their
  ARNs and never creates an identity or a key of its own.
- **The log group comes from the caller too.** `log_group_name` names an
  existing `modules/aws/log-group` group, so the retention and the key are
  decided where every other log group's are, and the function never creates
  an unencrypted group of its own on first invocation.
- **The dead-letter queue is `<name>-dlq`.** Named by convention so the
  role's policy can grant `sqs:SendMessage` on its ARN before the queue
  exists, which is what lets the role, the key, and the function be created
  in one plan without a cycle. Failed events are kept fourteen days.
- **Refused, not defaulted.** A runtime off the allowlist, an environment
  key that looks like a secret, a schedule that is not `rate()` or `cron()`,
  a role or key that is not an ARN.
- **Two checkov checks are skipped with the reason inline:** no VPC
  (`CKV_AWS_117`), because the function reaches AWS endpoints and nothing in
  a VPC; no code signing (`CKV_AWS_272`), because the package is built from
  this repository behind the release train's review and the plan carries
  its hash.

## Usage

```hcl
module "function" {
  source = "../../modules/aws/scheduled-function"

  functions = {
    drift = {
      name                = "identity-center-drift-prod"
      description         = "Checks Identity Center assignments against the group-name convention."
      source_dir          = "${path.module}/../../../../functions/identity-center-drift"
      handler             = "handler.lambda_handler"
      role_arn            = module.roles.roles["function"].arn
      kms_key_arn         = module.key.keys["app"].arn
      log_group_name      = module.log_group.log_groups["app"].name
      schedule_expression = "rate(1 day)"
      environment = {
        PARTITION_LABEL = "COM"
      }
    }
  }
}
```

## Inputs

| Name | Type | Description |
|------|------|-------------|
| `functions` | `map(object)` | Functions keyed by logical name: name, source directory, handler, runtime, size, the role, the key, the log group, environment, and schedule. |

## Outputs

| Name | Description |
|------|-------------|
| `functions` | Key to `{ name, arn, invoke_arn, dead_letter_queue_arn, dead_letter_queue_url, schedule_rule_arn, source_code_hash }`. |
| `dead_letter_queue_arn_pattern` | The ARN shape of the dead-letter queue, for a caller granting on it by name. |
