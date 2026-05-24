# =============================================================================
# Terraform Module: Security Groups
# Groups: cluster-nodes, bastion, rds, redis, endpoints
# =============================================================================

# Node-to-node + node-to-control-plane communication
resource "aws_security_group" "nodes" {
  name        = "${var.cluster_name}-nodes-sg"
  description = "Security group for EKS worker nodes"
  vpc_id      = var.vpc_id
  tags        = merge(var.tags, { Name = "${var.cluster_name}-nodes-sg" })
}

resource "aws_security_group_rule" "nodes_ingress_self" {
  type                     = "ingress"
  from_port                = 0
  to_port                  = 65535
  protocol                 = "-1"
  source_security_group_id = aws_security_group.nodes.id
  security_group_id        = aws_security_group.nodes.id
  description              = "Allow all traffic between nodes"
}

resource "aws_security_group_rule" "nodes_ingress_cluster" {
  type                     = "ingress"
  from_port                = 1025
  to_port                  = 65535
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.cluster_control_plane.id
  security_group_id        = aws_security_group.nodes.id
  description              = "Allow control plane to reach nodes"
}

resource "aws_security_group_rule" "nodes_ingress_https" {
  type                     = "ingress"
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.cluster_control_plane.id
  security_group_id        = aws_security_group.nodes.id
  description              = "Allow HTTPS from control plane"
}

resource "aws_security_group_rule" "nodes_egress_all" {
  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  cidr_blocks       = ["0.0.0.0/0"]
  security_group_id = aws_security_group.nodes.id
  description       = "Allow all outbound traffic from nodes"
}

# Control Plane Security Group
resource "aws_security_group" "cluster_control_plane" {
  name        = "${var.cluster_name}-control-plane-sg"
  description = "Security group for EKS control plane"
  vpc_id      = var.vpc_id
  tags        = merge(var.tags, { Name = "${var.cluster_name}-control-plane-sg" })
}

resource "aws_security_group_rule" "cluster_ingress_nodes" {
  type                     = "ingress"
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.nodes.id
  security_group_id        = aws_security_group.cluster_control_plane.id
  description              = "Allow nodes to reach API server"
}

# VPC Interface Endpoints Security Group
resource "aws_security_group" "vpc_endpoints" {
  name        = "${var.cluster_name}-vpc-endpoints-sg"
  description = "Security group for VPC interface endpoints"
  vpc_id      = var.vpc_id
  tags        = merge(var.tags, { Name = "${var.cluster_name}-vpc-endpoints-sg" })
}

resource "aws_security_group_rule" "endpoints_ingress_vpc" {
  type              = "ingress"
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
  cidr_blocks       = [var.vpc_cidr]
  security_group_id = aws_security_group.vpc_endpoints.id
  description       = "Allow HTTPS from VPC to endpoints"
}

variable "cluster_name" { type = string }
variable "vpc_id"        { type = string }
variable "vpc_cidr"      { type = string }
variable "tags"          { type = map(string); default = {} }

output "nodes_sg_id"           { value = aws_security_group.nodes.id }
output "control_plane_sg_id"   { value = aws_security_group.cluster_control_plane.id }
output "vpc_endpoints_sg_id"   { value = aws_security_group.vpc_endpoints.id }
