# Scheduled Lambda functions, keyed by the caller's logical name.
#
# A scheduled function is the AWS form of what this repository runs as
# Azure Automation runbooks (ADR 0010): the governance that cannot be a
# Terraform resource because it depends on live data, on a schedule, as a
# least-privilege identity, producing its own evidence. The module offers
# the function as a shape with the operational decisions already made:
#
#   - The code is this repository's. The deployment package is zipped from a
#     source directory at plan time, and its hash is the function's, so a
#     code change is a plan diff a reviewer reads beside the policy change
#     it goes with. No artifact bucket, no upload step, no version to pin.
#   - One at a time. Reserved concurrency is 1: a scheduled check that runs
#     twice at once produces two reports of the same thing or a race on
#     whatever it touches.
#   - Failures are kept. A dead-letter queue, encrypted with the caller's
#     key, keeps a failed invocation's event for fourteen days, so a run
#     that raised is a message a person can read rather than a missing line
#     in a log. The queue is named "<name>-dlq" so the role's policy can
#     grant sqs:SendMessage on it before it exists.
#   - Everything at rest is under the caller's key: the environment
#     variables and the queue here, the log group in modules/aws/log-group,
#     which the caller names so this module never creates an unencrypted
#     group of its own.
#   - Logs are JSON, traces are on, and nothing is in a VPC: the function
#     talks to AWS APIs over their public endpoints, and a function that
#     needs a VPC is a different shape with a different review.
#
# What the module refuses: a runtime off the allowlist, an environment
# variable whose key looks like a secret (a secret is read at run time by
# the role, never written into a function's configuration), a schedule that
# is not rate() or cron(), and a role or key that is not an ARN.

data "aws_partition" "current" {}

data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

locals {
  partition  = data.aws_partition.current.partition
  dns_suffix = data.aws_partition.current.dns_suffix
  account_id = data.aws_caller_identity.current.account_id
  region     = data.aws_region.current.region
}

# ---------------------------------------------------------------------------
# The package. Built under the root module's .terraform directory, which
# git ignores, so a plan on a workstation leaves no zip in the tree.
# ---------------------------------------------------------------------------

data "archive_file" "package" {
  for_each = var.functions

  type        = "zip"
  source_dir  = each.value.source_dir
  output_path = "${path.root}/.terraform/archives/${each.value.name}.zip"
  excludes    = ["__pycache__", "tests", ".pytest_cache"]
}

# ---------------------------------------------------------------------------
# The dead-letter queue. Encrypted with the caller's key; SQS uses the
# sender's permissions (the function's role, a user of the key) to encrypt,
# so no service grant is needed on the key policy.
# ---------------------------------------------------------------------------

resource "aws_sqs_queue" "dead_letter" {
  for_each = var.functions

  name                              = "${each.value.name}-dlq"
  message_retention_seconds         = 1209600
  kms_master_key_id                 = each.value.kms_key_arn
  kms_data_key_reuse_period_seconds = 300
  tags                              = each.value.tags
}

# ---------------------------------------------------------------------------
# The function.
# ---------------------------------------------------------------------------

resource "aws_lambda_function" "this" {
  # checkov:skip=CKV_AWS_117:The function talks to AWS service endpoints and
  # to nothing in a VPC; placing it in one would add NAT or endpoints for no
  # resource it reaches. A function that needs a VPC is a different shape.
  # checkov:skip=CKV_AWS_272:The package is built from this repository at plan
  # time and deployed by the release train behind its review; a code signing
  # profile is an account-level resource this module does not own, and the
  # source_code_hash in the plan is the integrity check a reviewer reads.
  for_each = var.functions

  function_name = each.value.name
  description   = each.value.description
  role          = each.value.role_arn

  filename         = data.archive_file.package[each.key].output_path
  source_code_hash = data.archive_file.package[each.key].output_base64sha256
  handler          = each.value.handler
  runtime          = each.value.runtime
  architectures    = [each.value.architecture]
  memory_size      = each.value.memory_mb
  timeout          = each.value.timeout_seconds

  reserved_concurrent_executions = 1
  kms_key_arn                    = each.value.kms_key_arn

  environment {
    variables = each.value.environment
  }

  dead_letter_config {
    target_arn = aws_sqs_queue.dead_letter[each.key].arn
  }

  tracing_config {
    mode = "Active"
  }

  logging_config {
    log_format = "JSON"
    log_group  = each.value.log_group_name
  }

  tags = each.value.tags
}

# ---------------------------------------------------------------------------
# The schedule. One rule per function, named after it; the permission lets
# EventBridge of this account, through that rule only, invoke the function.
# ---------------------------------------------------------------------------

resource "aws_cloudwatch_event_rule" "schedule" {
  for_each = var.functions

  name                = each.value.name
  description         = "Runs ${each.value.name} on ${each.value.schedule_expression}."
  schedule_expression = each.value.schedule_expression
  tags                = each.value.tags
}

resource "aws_cloudwatch_event_target" "schedule" {
  for_each = var.functions

  rule = aws_cloudwatch_event_rule.schedule[each.key].name
  arn  = aws_lambda_function.this[each.key].arn
}

resource "aws_lambda_permission" "schedule" {
  for_each = var.functions

  statement_id   = "AllowScheduleInvoke"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.this[each.key].function_name
  principal      = "events.${local.dns_suffix}"
  source_arn     = aws_cloudwatch_event_rule.schedule[each.key].arn
  source_account = local.account_id
}
