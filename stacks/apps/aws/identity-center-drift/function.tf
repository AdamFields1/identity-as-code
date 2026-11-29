# ---------------------------------------------------------------------------
# The function. Its code is functions/identity-center-drift in this
# repository, zipped at plan time; its environment is everything the code
# needs and nothing a cell typed: the instance and the identity store were
# discovered, the partition label derived, the declared permission sets
# are the cell's list, and the topic is the one created above.
# ---------------------------------------------------------------------------

module "function" {
  source = "../../../../modules/aws/scheduled-function"

  functions = {
    drift = {
      name                = local.function_name
      description         = "Checks Identity Center assignments against the AWS-<PARTITION>-<accountId>-<PermissionSetName> convention, from both sides."
      source_dir          = "${path.module}/../../../../functions/identity-center-drift"
      handler             = "handler.lambda_handler"
      runtime             = "python3.12"
      memory_mb           = 256
      timeout_seconds     = 300
      role_arn            = module.roles.roles["function"].arn
      kms_key_arn         = module.key.keys["app"].arn
      log_group_name      = module.log_group.log_groups["app"].name
      schedule_expression = var.schedule_expression
      tags                = local.tags

      environment = {
        INSTANCE_ARN             = local.instance_arn
        IDENTITY_STORE_ID        = local.identity_store_id
        PARTITION_LABEL          = coalesce(local.partition_label, "UNSUPPORTED")
        DECLARED_PERMISSION_SETS = jsonencode(var.declared_permission_sets)
        REPORT_TOPIC_ARN         = module.topic.topics["reports"].arn
        REPORT_ALWAYS            = var.report_always ? "true" : "false"
      }
    }
  }
}
