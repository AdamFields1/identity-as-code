output "function_name" {
  description = "Name of the function: <app>-<env>."
  value       = module.function.functions["drift"].name
}

output "function_arn" {
  description = "ARN of the function."
  value       = module.function.functions["drift"].arn
}

output "role_arn" {
  description = "ARN of the role the function runs as."
  value       = module.roles.roles["function"].arn
}

output "report_topic_arn" {
  description = "ARN of the report topic. Subscribe something other than email to it by hand; only the function's role can publish."
  value       = module.topic.topics["reports"].arn
}

output "dead_letter_queue_url" {
  description = "URL of the dead-letter queue a failed invocation's event lands in, for reading what went wrong."
  value       = module.function.functions["drift"].dead_letter_queue_url
}

output "log_group_name" {
  description = "Name of the function's log group, where the structured report and the embedded-metric record are written on every run."
  value       = module.log_group.log_groups["app"].name
}

output "kms_key_arn" {
  description = "ARN of the key everything this stack writes is encrypted with."
  value       = module.key.keys["app"].arn
}

output "schedule_expression" {
  description = "When the function runs."
  value       = var.schedule_expression
}

output "partition_label" {
  description = "The token of this partition in the group naming convention (COM or GOV), as the function was told it."
  value       = local.partition_label

  precondition {
    condition     = local.partition_label != null
    error_message = "Partition \"${local.partition}\" has no token in the AWS-<PARTITION>-... naming convention. Only aws (COM) and aws-us-gov (GOV) are supported, which is what modules/aws/account-assignment supports too."
  }
}

output "source_code_hash" {
  description = "Hash of the deployed package, the integrity check a reviewer compares with the plan."
  value       = module.function.functions["drift"].source_code_hash
}
