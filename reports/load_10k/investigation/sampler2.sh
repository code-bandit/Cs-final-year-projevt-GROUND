#!/bin/bash
echo "t_unix,rss_mb,vsz_mb,cpu_pct,threads,fds" > "$2"
while kill -0 "$1" 2>/dev/null; do
  read rss vsz cpu < <(ps -o rss=,vsz=,%cpu= -p "$1")
  th=$(ps -M -p "$1" | tail -n +2 | wc -l | tr -d ' ')
  fd=$(lsof -p "$1" -a -d 0-99999 2>/dev/null | wc -l | tr -d ' ')
  echo "$(perl -MTime::HiRes=time -e 'printf "%.2f", time'),$((rss/1024)),$((vsz/1024)),$cpu,$th,$fd" >> "$2"
  perl -e 'select(undef,undef,undef,0.2)'
done
echo "$(date +%s),EXITED" >> "$2"
