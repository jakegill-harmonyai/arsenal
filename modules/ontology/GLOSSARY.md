# Factory quality

The factory tracks production lots, the inspections performed on them and the work that follows failed checks.

## Language

**Production lot** is a traceable batch of parts produced against a manufacturing order.

**Inspection** is one examination of a production lot at a particular stage and time. Setup and final inspections of the same lot are separate events.

**Check** is one assessment of a characteristic against a tolerance during an inspection. Several checks can fail in one inspection.

**Work order** is a task to rework or reinspect parts following a failed check. A single check can lead to several work orders.

**Site** is the plant where a production cell operates at a given time. Moving a cell leaves earlier inspections attributed to their original site.

**Failures by site** is a dataset that groups failed inspections, failed checks and failed checks with open work by site. A check with multiple open work orders counts once in the last measure.

**Gauge** is a measuring instrument identified across inspections.

**Object type** defines the identity and characteristics of a business entity or event, such as an inspection.

**Property** describes one characteristic of an object. Completion time is a property of an inspection.

**Dataset** is a collection of records with a defined grain and columns. Several applications can use the same dataset.

**Measure** is a calculation at a defined grain. Failed inspections and failed checks count different things even when both appear in one row per site.

**Link type** is a named relationship between two object types. Its cardinality describes how many objects on either side can be related to one object on the other side.

**Link** is one pair of objects related by a link type. Both directions describe the same fact.

**Inspected with** means that at least one reading for a production lot was taken with a given gauge. Repeated readings establish the same link.

**Ontology revision** is one immutable selection of business definitions and their output mappings. An inspection can be recorded without changing that selection.

**Ontology change set** is a proposal against one ontology revision. An engineer can review its effects on existing applications before accepting it.

**Output mapping** identifies which pipeline result supplies an object type or link type. A source mapping identifies how raw inputs supply a pipeline.

## Source data

**Source definition** describes who is responsible for a raw table, how to identify a record, and what the timestamps and corrections mean.

**Event time** is when a business event occurred, such as the completion of an inspection.

**Effective interval** is the time during which a fact holds. It includes the start and excludes the end. An open end means the fact continues to apply.

**Source modification time** is when the source recorded a change to a fact.

**Delivery time** is when a complete extraction became available to the platform.

**Complete through** is the instant through which the producer confirms that a specific extraction covers the business activity it represents. A quiet shift can be fully covered even when it has no inspections.

## Coordinated delivery

**Extraction group** is a set of sources whose snapshots must become available together. An order and its lots may need the same export even when the shift calendar is updated separately.

**Extraction** is one coordinated export of every source in a group. It identifies the exact snapshots that belong together.

**Export manifest** is the producer's declaration of which files form one complete export.
