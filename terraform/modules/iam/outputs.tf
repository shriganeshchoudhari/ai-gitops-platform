output "external_secrets_role_arn" { value = aws_iam_role.external_secrets.arn }
output "load_balancer_controller_role_arn" { value = aws_iam_role.load_balancer_controller.arn }
output "cluster_autoscaler_role_arn" { value = aws_iam_role.cluster_autoscaler.arn }
output "aiops_engine_role_arn" { value = aws_iam_role.aiops_engine.arn }
output "payment_service_role_arn" { value = aws_iam_role.payment_service.arn }
