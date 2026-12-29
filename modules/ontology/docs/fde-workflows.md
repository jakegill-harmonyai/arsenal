# FDE workflows

## Pipeline Changeover

A manufacturer moves from Dynamics to SAP. Production Planning still needs the same production orders, with the same order numbers and quantities.

1. Connect SAP and run the replacement pipeline while applications keep using Dynamics.
2. Compare the two runs by order number. Investigate missing orders and spot-check changed quantities. For example, if 52 becomes 5,200, confirm the units before switching.
3. Review the affected applications and refresh schedules. Resolve any conflicts, then activate the replacement.
4. Check Production Planning and the next refresh. If the results are wrong, review and restore the previous mapping.

## Verify report freshness

The inspection file arrived ten minutes ago, but the shift supervisor says it only covers work through 05:00.

1. Check the cutoff on the snapshot used by the published report. Compare it with the reporting window the team needs.
2. If the cutoff is missing, ask the source owner to confirm coverage for that exact export. If it is too old, request an updated export.
3. Refresh the report with the confirmed coverage and check readiness again. Other workflows, such as lot selection, can remain available throughout.

## Keep related exports together

A quality report assigns inspections to plants using a second file of production cells. The two files must describe the same shift.

1. Put inspections and cells in one [extraction group](consistent-ingestion.md). Ask the producer to confirm that both files came from the same export.
2. Submit both files together. If one fails, the last complete pair stays available. Correct the export and resubmit the pair.
3. Check that the report lists the same extraction ID for both inputs. Follow that ID to see which files supplied the report.

## Correct a late production order

The ERP cancels order B2 at revision 5. An older update arrives in the next export.

1. Send the cancellation with its order number and revision. Check the committed position under **Pipelines → Connections**, in the connection that delivers the order.
2. Deliver the next export normally. The worker records the older revision and keeps B2 cancelled. The delivery history shows how many changes applied.
3. Check the affected report. Replay its run to verify that a full rebuild from the same inputs gives the same result.
