#!/usr/bin/env bash
# Firewall idle-timeout probe for long-lived Modbus TCP sessions.
#
#   cli (SCADA master)  --  fw (Linux, iptables + conntrack)  --  plc (Modbus server)
#   192.0.2.10/24          192.0.2.1 | 198.51.100.1              198.51.100.20/24
#
# Three network namespaces on one Linux host, documentation addresses only (RFC 5737).
# The firewall's established-TCP idle timer is scaled down to FW_IDLE seconds (a production
# firewall is typically on the order of an hour) so each scenario runs in about two minutes.
# Needs root. Linux conntrack stands in for a commercial stateful firewall.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${OUT:-$HERE/results}
FW_IDLE=${FW_IDLE:-20}
PROBE="python3 -u $HERE/modbus_probe.py"
mkdir -p "$OUT"

modprobe nf_conntrack 2>/dev/null || true

cleanup() {
  for n in cli fw plc; do ip netns del "$n" 2>/dev/null || true; done
}

setup() {
  local loose=$1
  cleanup
  for n in cli fw plc; do ip netns add "$n"; ip -n "$n" link set lo up; done
  ip link add c0 type veth peer name f0
  ip link add f1 type veth peer name p0
  ip link set c0 netns cli; ip link set f0 netns fw
  ip link set f1 netns fw;  ip link set p0 netns plc
  ip -n cli addr add 192.0.2.10/24 dev c0;   ip -n cli link set c0 up
  ip -n fw  addr add 192.0.2.1/24 dev f0;    ip -n fw  link set f0 up
  ip -n fw  addr add 198.51.100.1/24 dev f1; ip -n fw  link set f1 up
  ip -n plc addr add 198.51.100.20/24 dev p0; ip -n plc link set p0 up
  ip -n cli route add default via 192.0.2.1
  ip -n plc route add default via 198.51.100.1

  local fw="ip netns exec fw"
  $fw sysctl -qw net.ipv4.ip_forward=1
  # Stateful policy: only the master may open sessions to TCP 502 on the PLC.
  $fw iptables -P FORWARD DROP
  $fw iptables -A FORWARD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
  $fw iptables -A FORWARD -m conntrack --ctstate INVALID -j DROP
  $fw iptables -A FORWARD -s 192.0.2.10 -d 198.51.100.20 -p tcp --dport 502 \
      -m conntrack --ctstate NEW -j ACCEPT
  $fw iptables -A FORWARD -j DROP
  $fw sysctl -qw net.netfilter.nf_conntrack_tcp_timeout_established="$FW_IDLE"
  # loose=0: a mid-stream packet with no conntrack entry is INVALID (what commercial
  # firewalls do by default). loose=1 is the Linux default: conntrack re-adopts it.
  $fw sysctl -qw net.netfilter.nf_conntrack_tcp_loose="$loose"
  local got_idle got_loose
  got_idle=$($fw sysctl -n net.netfilter.nf_conntrack_tcp_timeout_established)
  got_loose=$($fw sysctl -n net.netfilter.nf_conntrack_tcp_loose)
  if [[ "$got_idle" != "$FW_IDLE" || "$got_loose" != "$loose" ]]; then
    echo "fw sysctls did not apply (idle=$got_idle loose=$got_loose)" >&2; exit 1
  fi
}

# run NAME LOOSE "SERVER ARGS" "CLIENT ARGS"
run() {
  local name=$1 loose=$2 sargs=$3 cargs=$4
  echo "=== $name (fw idle ${FW_IDLE}s, tcp_loose=$loose) server[$sargs] client[$cargs]"
  setup "$loose"
  printf '{"scenario":"%s","fw_idle_s":%s,"tcp_loose":%s,"server_args":"%s","client_args":"%s"}\n' \
    "$name" "$FW_IDLE" "$loose" "$sargs" "$cargs" > "$OUT/$name.meta.json"
  # shellcheck disable=SC2086
  ip netns exec plc $PROBE server --bind 198.51.100.20 $sargs > "$OUT/$name.server.jsonl" 2>&1 &
  local spid=$!
  sleep 1
  # shellcheck disable=SC2086
  ip netns exec cli $PROBE client --host 198.51.100.20 $cargs > "$OUT/$name.client.jsonl" 2>&1 || true
  sleep 1
  ip netns exec plc ss -tno state established '( sport = :502 )' > "$OUT/$name.plc_sockets.txt" || true
  ip netns exec fw iptables -L FORWARD -v -n -x > "$OUT/$name.fw_counters.txt"
  kill "$spid" 2>/dev/null || true
  wait "$spid" 2>/dev/null || true
  cleanup
}

uname -r > "$OUT/kernel.txt"
trap cleanup EXIT

SLOW="--interval 30 --duration 130"
KA="--ka-idle 10 --ka-intvl 5 --ka-cnt 3"

run s1_fast_poll              0 ""                                   "--interval 2 --duration 60"
run s2_slow_poll              0 ""                                   "$SLOW"
run s3_client_keepalive       0 ""                                   "$SLOW $KA"
run s4_slow_poll_conn_limit   0 "--max-conns 1"                      "$SLOW"
run s5_server_keepalive_limit 0 "--max-conns 1 $KA"                  "$SLOW"
run s6_server_ka_above_timer  0 "--max-conns 1 --ka-idle 25 --ka-intvl 5 --ka-cnt 3" "$SLOW"
run s7_linux_default_loose    1 ""                                   "$SLOW"

python3 "$HERE/summarize.py" "$OUT"
