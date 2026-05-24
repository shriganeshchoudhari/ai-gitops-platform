# =============================================================================
# Dev Environment — Root Terraform Configuration
# Smaller node groups, single NAT gateway, public API endpoint
# =============================================================================

terraform {
  required_version = ">= 1.7.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 2.25" }
    helm = { source = "hashicorp/helm", version = "~> 2.12" }
    tls  = { source = "hashicorp/tls", version = "~> 4.0" }
  }
  backend "s3" {}
}

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile
  default_tags { tags = local.common_tags }
}

locals {
  environment  = "dev"
  cluster_name = "${var.project_name}-${local.environment}"
  common_tags = {
    Project     = var.project_name
    Environment = local.environment
    ManagedBy   = "terraform"
    Team        = "platform-engineering"
  }
}

module "vpc" {
  source             = "../../modules/vpc"
  cluster_name       = local.cluster_name
  vpc_cidr           = var.vpc_cidr
  availability_zones = var.availability_zones
  aws_region         = var.aws_region
  enable_nat_gateway = true   # Single NAT in dev to cut costs
  tags               = local.common_tags
}

module "security_groups" {
  source       = "../../modules/security-groups"
  cluster_name = local.cluster_name
  vpc_id       = module.vpc.vpc_id
  vpc_cidr     = var.vpc_cidr
  tags         = local.common_tags
}

module "eks" {
  source                 = "../../modules/eks"
  cluster_name           = local.cluster_name
  kubernetes_version     = var.kubernetes_version
  vpc_id                 = module.vpc.vpc_id
  public_subnet_ids      = module.vpc.public_subnet_ids
  private_subnet_ids     = module.vpc.private_subnet_ids
  endpoint_public_access = true   # Public in dev for convenience
  public_access_cidrs    = ["0.0.0.0/0"]

  node_groups = {
    general = {
      instance_types = ["t3.medium"]
      desired_size   = 2
      min_size       = 1
      max_size       = 4
      disk_size      = 30
      capacity_type  = "SPOT"   # Spot in dev to reduce cost
      labels = { role = "general" }
    }
  }
  tags = local.common_tags
}

module "iam" {
  source            = "../../modules/iam"
  cluster_name      = local.cluster_name
  oidc_provider_arn = module.eks.oidc_provider_arn
  oidc_issuer_url   = module.eks.cluster_oidc_issuer_url
  aws_account_id    = data.aws_caller_identity.current.account_id
  tags              = local.common_tags
}

module "s3" {
  source       = "../../modules/s3"
  cluster_name = local.cluster_name
  aws_region   = var.aws_region
  tags         = local.common_tags
}

data "aws_caller_identity" "current" {}

variable "project_name"       { type = string; default = "ai-gitops-platform" }
variable "aws_region"         { type = string; default = "us-east-1" }
variable "aws_profile"        { type = string; default = "default" }
variable "vpc_cidr"           { type = string; default = "10.1.0.0/16" }
variable "availability_zones" { type = list(string); default = ["us-east-1a", "us-east-1b"] }
variable "kubernetes_version" { type = string; default = "1.29" }
