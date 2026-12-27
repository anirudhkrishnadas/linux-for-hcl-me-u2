#!/bin/sh
# Nothing on the WiFi may start a conversation with the tablet; answers to its own requests come through.
# Started by start.sh. Uses the old iptables interface, because the kernel is an old one (2.6.34).
I=iptables-legacy

# begin with open doors and empty lists, so running this twice does no harm
$I -P INPUT ACCEPT
$I -F INPUT
$I -P FORWARD DROP
$I -P OUTPUT ACCEPT
$I -F OUTPUT

# First, port 5037 is closed even inside the tablet: it is the USB service's own, and no helper has any business there.
# Let in: the tablet talking to itself, answers to its own requests, and the router's DHCP answers (port 68).
# Everything else is dropped. If one of the rules fails, the door is closed all the same.
$I -A INPUT -i lo -p tcp --dport 5037 -j DROP &&
  $I -A INPUT -i lo -j ACCEPT &&
  $I -A INPUT -m state --state ESTABLISHED,RELATED -j ACCEPT &&
  $I -A INPUT -p udp --dport 68 -j ACCEPT &&
  $I -P INPUT DROP &&
  echo "firewall on" || {
    $I -P INPUT DROP
    echo "firewall INCOMPLETE"
  }

# IPv6 has no rules here, so it is switched off
[ -d /proc/sys/net/ipv6 ] && for i in all default; do
  echo 1 >/proc/sys/net/ipv6/conf/$i/disable_ipv6
done
