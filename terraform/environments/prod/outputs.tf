output "cluster_name" {
  description = "EKS cluster name"
  value       = module.eks.cluster_name
}

output "cluster_endpoint" {
  description = "EKS cluster API endpoint"
  value       = module.eks.cluster_endpoint
  sensitive   = true
}

output "cluster_oidc_issuer_url" {
  description = "OIDC issuer URL for IRSA"
  value       = module.eks.cluster_oidc_issuer_url
}

output "vpc_id" {
  description = "VPC ID"
  value       = module.vpc.vpc_id
}

output "private_subnet_ids" {
  description = "Private subnet IDs"
  value       = module.vpc.private_subnet_ids
}

output "public_subnet_ids" {
  description = "Public subnet IDs"
  value       = module.vpc.public_subnet_ids
}

output "terraform_state_bucket" {
  description = "S3 bucket for Terraform state"
  value       = module.s3.terraform_state_bucket
}

output "artifacts_bucket" {
  description = "S3 bucket for CI artifacts"
  value       = module.s3.artifacts_bucket
}

output "aiops_engine_role_arn" {
  description = "IAM role ARN for AIOps Engine (IRSA)"
  value       = module.iam.aiops_engine_role_arn
}

output "payment_service_role_arn" {
  description = "IAM role ARN for Payment Service (IRSA)"
  value       = module.iam.payment_service_role_arn
}

output "kubectl_config_command" {
  description = "Command to configure kubectl for this cluster"
  value       = "aws eks update-kubeconfig --region ${var.aws_region} --name ${module.eks.cluster_name} --profile ${var.aws_profile}"
}
