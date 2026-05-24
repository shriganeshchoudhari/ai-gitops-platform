# =============================================================================
# Production Environment — Root Terraform Configuration
# =============================================================================

terraform {
  required_version = ">= 1.7.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.25"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.12"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
  }

  backend "s3" {
    # Values provided via backend.hcl at init time
    # terraform init -backend-config=backend.hcl
  }
}

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile

  default_tags {
    tags = local.common_tags
  }
}

provider "kubernetes" {
  host                   = module.eks.cluster_endpoint
  cluster_ca_certificate = base64decode(module.eks.cluster_certificate_authority_data)

  exec {
    api_version = "client.authentication.k8s.io/v1beta1"
    command     = "aws"
    args = [
      "eks",
      "get-token",
      "--cluster-name",
      module.eks.cluster_name,
      "--region",
      var.aws_region,
    ]
  }
}

provider "helm" {
  kubernetes {
    host                   = module.eks.cluster_endpoint
    cluster_ca_certificate = base64decode(module.eks.cluster_certificate_authority_data)

    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "aws"
      args = [
        "eks",
        "get-token",
        "--cluster-name",
        module.eks.cluster_name,
        "--region",
        var.aws_region,
      ]
    }
  }
}

# -----------------------------------------------------------------------------
# Locals
# -----------------------------------------------------------------------------
locals {
  environment  = "prod"
  cluster_name = "${var.project_name}-${local.environment}"

  common_tags = {
    Project     = var.project_name
    Environment = local.environment
    ManagedBy   = "terraform"
    Team        = "platform-engineering"
    CostCenter  = var.cost_center
  }
}

# -----------------------------------------------------------------------------
# VPC Module
# -----------------------------------------------------------------------------
module "vpc" {
  source = "../../modules/vpc"

  cluster_name       = local.cluster_name
  vpc_cidr           = var.vpc_cidr
  availability_zones = var.availability_zones
  aws_region         = var.aws_region
  enable_nat_gateway = true
  tags               = local.common_tags
}

# -----------------------------------------------------------------------------
# Security Groups Module
# -----------------------------------------------------------------------------
module "security_groups" {
  source = "../../modules/security-groups"

  cluster_name = local.cluster_name
  vpc_id       = module.vpc.vpc_id
  vpc_cidr     = var.vpc_cidr
  tags         = local.common_tags
}

# -----------------------------------------------------------------------------
# EKS Module
# -----------------------------------------------------------------------------
module "eks" {
  source = "../../modules/eks"

  cluster_name           = local.cluster_name
  kubernetes_version     = var.kubernetes_version
  vpc_id                 = module.vpc.vpc_id
  public_subnet_ids      = module.vpc.public_subnet_ids
  private_subnet_ids     = module.vpc.private_subnet_ids
  endpoint_public_access = false  # Private cluster in prod
  public_access_cidrs    = var.allowed_cidr_blocks

  node_groups = {
    system = {
      instance_types = ["m6i.xlarge"]
      desired_size   = 2
      min_size       = 2
      max_size       = 4
      disk_size      = 50
      capacity_type  = "ON_DEMAND"
      labels = {
        role = "system"
      }
      taints = [{
        key    = "CriticalAddonsOnly"
        value  = "true"
        effect = "NO_SCHEDULE"
      }]
    }

    application = {
      instance_types = ["m6i.2xlarge"]
      desired_size   = 3
      min_size       = 3
      max_size       = 10
      disk_size      = 100
      capacity_type  = "ON_DEMAND"
      labels = {
        role = "application"
      }
    }

    spot = {
      instance_types = ["m6i.xlarge", "m5.xlarge", "m5a.xlarge"]
      desired_size   = 2
      min_size       = 0
      max_size       = 20
      disk_size      = 100
      capacity_type  = "SPOT"
      labels = {
        role         = "spot"
        "spot/fault" = "tolerant"
      }
    }
  }

  tags = local.common_tags
}

# -----------------------------------------------------------------------------
# IAM Module (IRSA roles for platform components)
# -----------------------------------------------------------------------------
module "iam" {
  source = "../../modules/iam"

  cluster_name      = local.cluster_name
  oidc_provider_arn = module.eks.oidc_provider_arn
  oidc_issuer_url   = module.eks.cluster_oidc_issuer_url
  aws_account_id    = data.aws_caller_identity.current.account_id
  tags              = local.common_tags
}

# -----------------------------------------------------------------------------
# S3 Module (Terraform state, artifacts, logs)
# -----------------------------------------------------------------------------
module "s3" {
  source = "../../modules/s3"

  cluster_name = local.cluster_name
  aws_region   = var.aws_region
  tags         = local.common_tags
}

# -----------------------------------------------------------------------------
# Data Sources
# -----------------------------------------------------------------------------
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
