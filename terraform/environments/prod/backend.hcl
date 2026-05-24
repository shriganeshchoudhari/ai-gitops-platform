# S3 backend configuration
# Usage: terraform init -backend-config=backend.hcl

bucket         = "ai-gitops-platform-terraform-state-prod"
key            = "prod/terraform.tfstate"
region         = "us-east-1"
encrypt        = true
dynamodb_table = "ai-gitops-platform-terraform-locks"
profile        = "ai-gitops-platform-prod"
