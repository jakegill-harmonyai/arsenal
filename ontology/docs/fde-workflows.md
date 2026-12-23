# FDE workflows

## Pipeline Changeover

A manufacturer moves from Dynamics to SAP. Production Planning still needs the same production orders, with the same order numbers and quantities.

1. Connect SAP and run the replacement pipeline while applications keep using Dynamics.
2. Compare the two runs by order number. Investigate missing orders and spot-check changed quantities. For example, if 52 becomes 5,200, confirm the units before switching.
3. Review the affected applications and refresh schedules. Resolve any conflicts, then activate the replacement.
4. Check Production Planning and the next refresh. If the results are wrong, review and restore the previous mapping.
