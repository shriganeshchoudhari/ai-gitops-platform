variable "project_name" {
  description = "Project name used as prefix for all resources"
  type        = string
  default     = "ai-gitops-platform"
}

variable "aws_region" {
  description = "AWS region"
  type        = string
  default     = "us-east-1"
}

variable "aws_profile" {
  description = "AWS CLI profile name"
  type        = string
  default     = "default"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "availability_zones" {
  description = "List of availability zones"
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b", "us-east-1c"]
}

variable "kubernetes_version" {
  description = "Kubernetes version"
  type        = string
  default     = "1.29"
}

variable "allowed_cidr_blocks" {
  description = "CIDRs allowed to access the Kubernetes API server"
  type        = list(string)
  default     = []
}

variable "cost_center" {
  description = "Cost center tag for billing"
  type        = string
  default     = "platform-engineering"
}
