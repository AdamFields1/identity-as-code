output "topics" {
  description = "Map of logical key to { name, arn, publisher_role_arns, subscription_count }."
  value = {
    for k, t in aws_sns_topic.this : k => {
      name                = t.name
      arn                 = t.arn
      publisher_role_arns = local.publisher_arns[k]
      subscription_count  = length([for s in local.subscriptions : s if s.topic == k])
    }
  }
}
