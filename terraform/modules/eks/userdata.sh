#!/bin/bash
# =============================================================================
# EKS Node Bootstrap Script
# Configures: node labels, taints, max-pods, containerd, sysctl hardening
# =============================================================================
set -ex

/etc/eks/bootstrap.sh '${cluster_name}' \
  --kubelet-extra-args \
    '--node-labels=node.kubernetes.io/lifecycle=normal,${node_labels} \
     --register-with-taints=${node_taints} \
     --max-pods=110 \
     --kube-reserved=cpu=250m,memory=1Gi,ephemeral-storage=1Gi \
     --system-reserved=cpu=250m,memory=512Mi,ephemeral-storage=1Gi \
     --eviction-hard=memory.available<500Mi,nodefs.available<10%'

# Kernel hardening — disable source routing, enable TCP SYN cookies
cat >> /etc/sysctl.d/99-eks-hardening.conf << 'EOF'
net.ipv4.conf.all.accept_source_route = 0
net.ipv4.conf.default.accept_source_route = 0
net.ipv4.tcp_syncookies = 1
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.ip_forward = 1
net.ipv6.conf.all.disable_ipv6 = 1
fs.inotify.max_user_watches = 524288
fs.inotify.max_user_instances = 512
EOF
sysctl --system

# Install SSM agent for secure remote access (no bastion required)
if ! systemctl is-active --quiet amazon-ssm-agent; then
  yum install -y amazon-ssm-agent
  systemctl enable amazon-ssm-agent
  systemctl start amazon-ssm-agent
fi
