# Ontology pipeline SDK

Python 3.13, Polars and Pydantic. The development group adds the Iceberg schema reader for offline type generation.

```sh
uv sync --locked
uv run --locked pytest
uv run --locked pyright
```

## Author a pipeline

1. Describe each source table in an input file such as `contracts/raw.json`. `ontology propose-input raw.orders contracts/raw.json` writes the entry from a loaded table for you to review. Run `ontology-inputs contracts/raw.json` from the authoring project to generate `raw.py`. Aliases map physical fields to Python attributes. Unknown types and ambiguous names fail generation.
2. Write a transform returning a Polars `LazyFrame`. Bind each required `Input[T]` parameter by name in `@transform`. Use `source.bind(frame)` to test it. Binding checks types and column names. In-memory frames also get required-field checks.
3. Run `ontology-types project:project --output contracts/steps.py` to infer the columns of every step that another step reads. The target can also be one transform or pipeline. Steps are resolved in dependency order, so a chain of new steps in one module needs no existing `steps.py`. This imports the project and calls its transforms with schema-only inputs. Keep imports and transforms free of external effects. Never collect or write in a transform.
4. Pass the upstream transform itself as a named input to the next step. Use its generated column class for autocomplete. Inferred columns have unknown nullability and no Iceberg field IDs. A changed upstream schema fails planning until the consuming types are regenerated.
5. Select a final step with `Output(id="lines", source=normalize_lines, key=("source_line_id",))`. Put it in `Pipeline(id="orders", outputs=[...])`. Inspect `pipeline.plan().dependencies` and `pipeline.plan().steps`. Planning builds a topological order and checks each reachable step against empty typed inputs.

## Review a contract

For a new output, `plan.propose("lines", version=1, nullable=("item_no", "allocated_quantity"))` returns a candidate. Review its key, grain, required fields and optional `units`. Save the reviewed `model_dump_json(indent=2)` as a separate versioned pin. Load it with `Contract.load(path)` and declare `Output.pinned(source=normalize_lines, contract=pin)`. All three generators support `--check`.

## Compose pipelines

Run `ontology-datasets contracts` to turn each reviewed contract in that folder into a typed `Dataset` in `datasets.py`. The producer builds its result with the keyword-only `Materials.select(...)`. Another pipeline binds `materials=datasets.materials` and receives `Input[Materials]`, with the contract's types and required fields.

`Project(pipelines=[...])` holds every pipeline of a deployment. It rejects a dataset with two producers, a reader without a producer and a cycle. `project.upstream()` returns the run order. A reader accepts a producer that adds columns. It rejects a changed key, type or unit, a removed column and a required column that became optional.

## Continue the previous result

A pipeline can read what it returned last time. Bind `previous=datasets.materials.previous` in the pipeline that produces `materials`. No other pipeline may read it. The first run receives an empty frame, so write the transform to handle both cases. Locally, leave `previous.materials` out of the fixtures for a first run.

Use `retain(current, previous, on=["item_no"], present="is_listed")` to keep rows the source no longer holds. They stay with `is_listed` set to false. An empty read changes nothing, because it cannot show that every row is gone. Bind `refreshed_at` for the time of the refresh. The runner supplies it and saves it with the run, so a replay gives the same rows. A previous result whose contract no longer matches stops the run until its history is restarted.

## Run parameters

Declare a value chosen per run with `planning_day = Parameter("planning_day", date)` and bind it like an input. The transform receives a plain `date`. Parameters can be `date`, UTC `datetime`, `int` or `str`. Planning uses a stand-in value, so a parameter must not change the output's columns. Pass `parameters={"planning_day": day}` to `preview`, `validate` and `candidate`.

A pipeline with a parameter cannot refresh on its own, because nobody is there to choose the value. If the usual choice is the current day, declare `Parameter("planning_day", date, default="today")`. The service then uses the UTC day on which the run was submitted, and you can still choose another day for one run.

`plan()` rejects incompatible schemas. `pipeline.validate({source.id: frame})` runs in-memory fixtures and checks required fields and composite key uniqueness before returning any result. Local plans can inspect multiple named outputs. There is no publication, database write or automatic pin replacement.

## Ask a language model

Name the model in reviewed code and bind it like any other input. `ask` puts one question per row inside an ordinary transform.

```python
claude = Model("anthropic/claude-sonnet-5.5")


class PackagingItem(BaseModel):
    label: Literal["carton", "tin", "case"]
    count: PositiveInt | None = Field(description="How many it holds, only as its words state.")


@transform(id="label_packaging", items=select_packaging, model=claude)
def label_packaging(items: Input[steps.SelectPackaging], model: Model) -> pl.LazyFrame:
    """Read what each packaging item is."""
    c = items.cols
    about = pl.struct(c.name.expr, c.description.expr)
    reading = pl.col("reading").struct
    return items.frame.with_columns(reading=model.ask(PROMPT, about, PackagingItem)).select(
        c.item_no.expr,
        reading.field("answer").struct.field("label"),
        reading.field("error"),
    )
```

The model reads the struct as JSON with the names you give it. Its answer becomes a typed struct. An answer that breaks the type, such as a count of zero, is null with the reason in `error`, and the other rows carry on. A null row is not asked. Equal rows are asked once.

To pick one of several named options, use a decision model and `choose`. It returns the probability of each option. Call it inside `map_batches` or `map_elements`, where one choice can depend on the ones before it.

```python
weighed = model.choose(
    PROMPT, {"name": "Choc Mint"}, {"mint": "Mint.", "chocolate": "Chocolate.", "new": "None of these."}
)
```

An unusable answer is an empty dictionary.

A provider can be down, or your account may not allow it. Name fallbacks from other providers:

```python
matcher = Model("vendor/matcher-1", fallback_models=["other/decider-2", "third/chooser-1"])
```

The runner tries them in order. It leaves a model that failed alone for the rest of the run. Only list models of the same kind, because every one must answer the same prompt. A question that was already answered keeps its answer when you change the list.

The image never calls the model. It hands each batch to its runner, which holds the key, saves every answer and reuses it when the model, prompt, answer type and row are all unchanged. A later refresh therefore asks only about new or changed rows. Locally, pass `ask=` to `preview`, `validate` or `candidate` with a function that answers a batch.

A step can hold lists and structs, for example several flavors read from one product. A published column cannot.

## Local previews

`preview(step, fixtures, limit=10)` computes only that step and its ancestors. Supply the exact upstream frames keyed by logical input ID. The row limit applies after aggregation. `pipeline.candidate(fixtures)` checks the plan and all output rows and retains up to 25 sample rows from each input and materialized step. Use it for bounded local runs. `pipeline.validate(fixtures)` keeps the ordinary lazy execution path without intermediate capture.

## Run on the Ontology service

A project becomes a container image whose entry point is `python -m industrialize.ontology.pipelines.execute`. The service's `ontology install` command asks the image for its [definitions](../../../README.md#pipelines-written-in-python), and the worker runs one pipeline at a time. In a deployed spoke, [Kubernetes runs the image](../../../README.md#pipelines-written-in-python). That runner is not built yet, and local development uses Docker. The image receives only the rows it reads. It has no network and no credentials. Each pipeline has one output.

The SDK uses the service's own data model, [`ontology.model`](../../api/src/ontology/model.py), so a definition that the SDK accepts means the same to the service. Polars supplies the physical types and checks rows. Published columns must be strings, integers, decimals, booleans or UTC instants.
