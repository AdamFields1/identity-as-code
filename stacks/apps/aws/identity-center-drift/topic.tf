# ---------------------------------------------------------------------------
# The report topic. Only the function's role may publish, so a report on
# this topic came from this function; the recipients are the cell's.
# ---------------------------------------------------------------------------

module "topic" {
  source = "../../../../modules/aws/sns-topic"

  topics = {
    reports = {
      name                 = local.topic_name
      display_name         = "Identity Center drift (${var.environment})"
      kms_key_arn          = module.key.keys["app"].arn
      publisher_role_names = [module.roles.roles["function"].name]
      email_subscriptions  = var.report_emails
      tags                 = local.tags
    }
  }
}
