#!/bin/bash
# debugging aid: look inside one machine. usage: dbg.sh MACHINE
vx machine exec "$1" --timeout 15s -- sh -c '
echo "-- proc"; ls /proc | head -4; cat /proc/uptime
echo "-- ps"; ps | head -8; echo "rc=$?"
echo "-- dmesg lines: $(dmesg | wc -l)"; dmesg | tail -14
echo "-- log"; cat /mem.log /chatter.log 2>/dev/null | tail -5
echo "-- python"; python3 -c "print(6*7)"; echo "rc=$?"
' 2>&1 | cut -c1-250
