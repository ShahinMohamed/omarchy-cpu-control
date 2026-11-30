#!/bin/bash
omarchy pkg aur add ryzenadj
result=$?
if (( result == 0 )); then
  echo 'CPU support installed. Return to Thermal Control and click Refresh.'
else
  echo 'Installation did not complete. Check the messages above.'
fi
read -r -p 'Press Enter to close…'
exit "$result"
