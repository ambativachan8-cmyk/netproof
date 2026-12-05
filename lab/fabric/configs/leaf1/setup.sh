#!/bin/sh
# Data plane of leaf1 (Linux kernel objects; FRR runs the EVPN control plane over them).
# Adapted from dbono711/clab-frr-evpn-vxlan (MIT), evpn_ibgp_over_ospf_symmetric_irb.
set -e
VTEP=10.255.1.11

# management network must not carry routed traffic (D12)
ip route del default dev eth0 2>/dev/null || true

# tenant VRFs (kernel routing tables 10 and 20)
ip link add RED type vrf table 10
ip link add BLUE type vrf table 20
ip link set RED up
ip link set BLUE up

# l2vni <vni> <access-port> <vrf> [anycast-mac]: a bridge with a VXLAN port and an access port
l2vni() {
  ip link add br$1 type bridge
  if [ -n "$4" ]; then ip link set br$1 address $4; fi
  ip link add vni$1 type vxlan id $1 local $VTEP dstport 4789 nolearning
  ip link set vni$1 master br$1 addrgenmode none
  ip link set vni$1 type bridge_slave neigh_suppress on learning off
  ip link set $2 master br$1
  ip link set br$1 master $3
  ip link set br$1 up
  ip link set vni$1 up
  ip link set $2 up
}
# l3vni <vni> <vrf>: the VXLAN device that carries routed traffic of one tenant
l3vni() {
  ip link add br$1 type bridge
  ip link add vni$1 type vxlan id $1 local $VTEP dstport 4789 nolearning
  ip link set vni$1 master br$1 addrgenmode none
  ip link set br$1 master $2
  ip link set br$1 up
  ip link set vni$1 up
}

l2vni 10 eth3 RED aa:bb:cc:00:00:10     # RED, stretched: same anycast MAC on both leaves
l2vni 20 eth4 BLUE
l3vni 1000 RED
l3vni 2000 BLUE
