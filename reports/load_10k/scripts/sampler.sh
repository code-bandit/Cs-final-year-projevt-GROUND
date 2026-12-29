#!/bin/bash
# usage: sampler.sh <pid> <out.csv>; samples the server 4x a second until it exits
echo "t_unix,rss_mb,cpu_pct,threads,tcp_conns_5099" > "$2"
while kill -0 "$1" 2>/dev/null; do
  read rss cpu < <(ps -o rss=,%cpu= -p "$1")
  th=$(ps -M -p "$1" | tail -n +2 | wc -l | tr -d ' ')
  cn=$(netstat -an -p tcp 2>/dev/null | grep -c '127.0.0.1.5099 .*ESTABLISHED')
  echo "$(perl -MTime::HiRes=time -e 'printf "%.2f", time'),$((rss/1024)),$cpu,$th,$cn" >> "$2"
  perl -e 'select(undef,undef,undef,0.25)'
done
echo "$(date +%s),EXITED" >> "$2"
