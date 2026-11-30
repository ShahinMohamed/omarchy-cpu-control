# CPU Control

Omarchy bar widget for live CPU temperature, manual limits, and named power presets on RyzenAdj-supported hardware. The plugin ID is `shahin.thermal`.

## Install

~~~sh
omarchy plugin add git@github.com:ShahinMohamed/omarchy-cpu-control.git --enable
omarchy pkg aur add ryzenadj
~~~

Access to this repository is needed to clone it. CPU tuning requires RyzenAdj and prompts through polkit.

## Use

Select Manual, Balanced, Performance, Extreme, or a saved custom preset.
Selecting only loads settings; Apply makes a manual change.
Customize opens all preset fields in RyzenAdj units (mW, mA, °C, seconds).
Save custom stores your configuration without applying it. Saved customs
persist across reboots; no settings apply at login. Built-ins remain intact.

Apply reports unsupported, unreadable and mismatched fields. Firmware can ignore or override accepted settings. These power and
current presets can increase heat. They do not perform undervolting.

Restore uses all readable limits captured before the first preset change
in this boot, preserving the earlier manual CPU recovery limits too.
Fields without readback cannot be restored by the plugin; reboot normally
restores firmware defaults.

Custom presets: ~/.local/state/omarchy-thermal/presets.json
Recovery: ~/.local/state/omarchy-thermal/session.json (current boot only)

## Verify

~~~sh
python3 -B -m unittest -v
omarchy plugin validate .
~~~
