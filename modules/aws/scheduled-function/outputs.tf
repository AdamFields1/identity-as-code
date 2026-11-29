output "functions" {
  description = "Map of logical key to { name, arn, invoke_arn, dead_letter_queue_arn, dead_letter_queue_url, schedule_rule_arn, source_code_hash }."
  value = {
    for k, f in aws_lambda_function.this : k => {
      name                  = f.function_name
      arn                   = f.arn
      invoke_arn            = f.invoke_arn
      dead_letter_queue_arn = aws_sqs_queue.dead_letter[k].arn
      dead_letter_queue_url = aws_sqs_queue.dead_letter[k].url
      schedule_rule_arn     = aws_cloudwatch_event_rule.schedule[k].arn
      source_code_hash      = f.source_code_hash
    }
  }
}

output "dead_letter_queue_arn_pattern" {
  description = "How the dead-letter queue ARN is built, arn:<partition>:sqs:<region>:<account>:<name>-dlq, so a caller can grant sqs:SendMessage before the queue exists."
  value       = "arn:${local.partition}:sqs:${local.region}:${local.account_id}:<name>-dlq"
}
