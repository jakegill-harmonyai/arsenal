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
