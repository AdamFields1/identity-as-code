# ---------------------------------------------------------------------------
# The log group, created here rather than by Lambda on first invocation so
# it carries the key and the retention from the start. The name is the one
# Lambda would have chosen, /aws/lambda/<function>, and the function module
# is told to write to it in JSON.
# ---------------------------------------------------------------------------

module "log_group" {
  source = "../../../../modules/aws/log-group"

  log_groups = {
    app = {
      name              = local.log_group_name
      retention_in_days = var.log_retention_days
      kms_key_arn       = module.key.keys["app"].arn
      tags              = local.tags
    }
  }
}
