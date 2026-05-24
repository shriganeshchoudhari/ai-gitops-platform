variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "cluster_name" {
  description = "Name of the EKS cluster (used for resource naming and K8s tags)"
  type        = string
}

variable "aws_region" {
  description = "AWS region where resources are deployed"
  type        = string
}

variable "availability_zones" {
  description = "List of availability zones for subnet distribution"
  type        = list(string)
}

variable "enable_nat_gateway" {
  description = "Whether to create NAT Gateways for private subnet egress"
  type        = bool
  default     = true
}

variable "endpoints_security_group_id" {
  description = "Security group ID for VPC interface endpoints"
  type        = string
  default     = ""
}

variable "tags" {
  description = "Common resource tags applied to all resources"
  type        = map(string)
  default     = {}
}
