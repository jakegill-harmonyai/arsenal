# From application registration to a saved record

**Case study, 20 December 2026.** A shift lead records an exception against a lot, closes the browser and returns to the same exception after a restart. The questions for [steps 1–3](../development/application-development.md#critical-path) are where the application gets its identity, which system commits the record and how the user retrieves it. Some references also provide code generation. Our initialization workflow ends when Registrar registers the application instance.

The comparisons below trace published guides and source code. They describe what each example demonstrates. We did not run the examples or test their behavior after a restart.

## Palantir Foundry Developer Console

In the [Developer Console workflow](https://www.palantir.com/docs/foundry/developer-console/create-application), the developer first creates a client-facing application in Foundry, selects an Ontology, object types and Action types, then generates a version of the Ontology SDK (OSDK). The selection also drives the generated API examples. The [TypeScript quickstart](https://www.palantir.com/docs/foundry/developer-console/how-to-bootstrapping-typescript) requires Node.js and a token. Its prefilled `npm create @osdk/app@latest` command identifies the application, Foundry instance, package and registry. Choose a name and framework, enter the generated directory, run `npm install`, then `npm run dev`.

For the lot example, a modeler could [define an exception object type and primary key](https://www.palantir.com/docs/foundry/object-link-types/create-object-type) and configure a [Create object rule](https://www.palantir.com/docs/foundry/action-types/rules). The frontend developer would wire Save to [`applyAction` and the detail page to `fetchOne` by primary key](https://www.palantir.com/docs/foundry/ontology-sdk/typescript-osdk). [Foundry applies the Action as one transaction](https://www.palantir.com/docs/foundry/object-edits/overview). The local command starts the frontend. In this workflow the schema lives in Foundry, and generating bindings leaves the application with no local database migration to run.

## C3 AI Studio

C3’s [8.12 alarm clock quickstart](https://docs.c3.ai/docs/uiComponentLibraryReact/8.12/topic/quickstart-alarm-clock) starts with an empty VS Code folder and a connection to a running single-node environment. The developer creates the `alarmClock` package manifest, runs `npm create vite@latest ui -- --template react-ts` inside the package and adds shadcn/ui components under `ui/`. A sibling `src/entity/Alarm.c3typ` defines the persisted fields. The package also contains seed records. The platform [maps the entity to database columns](https://docs.c3.ai/docs/platform/8.12/topic/di-data-model-create-entity). [Automatic schema migration depends on application mode](https://docs.c3.ai/docs/platform/8.12/topic/studio-app-modes) and is disabled in Development.

The [local preview](https://docs.c3.ai/docs/uiComponentLibraryReact/8.12/topic/quickstart-alarm-clock) makes the dependency visible. Running `npm run dev` in `ui/` shows the form, but the alarm request returns 404 because the local server lacks the C3 API. Once the package runs in the connected environment, Add assigns a UUID, calls `upsert` and reloads the list. The page also fetches alarms on mount. The [React API guide](https://docs.c3.ai/docs/uiComponentLibraryReact/8.12/topic/make-api-requests) documents the returned record and version. These examples leave the transaction boundary and a direct link to a single alarm unspecified.

## Full Stack FastAPI Template

[Version 0.12.0](https://github.com/fastapi/full-stack-fastapi-template/blob/0.12.0/README.md) starts with a fork or clone. The project includes React, TypeScript, shadcn/ui, a generated client, FastAPI and PostgreSQL. From the checkout root, the [full Compose workflow](https://github.com/fastapi/full-stack-fastapi-template/blob/0.12.0/development.md) runs `docker compose run --rm backend bash scripts/prestart.sh` followed by `docker compose watch`. The developer changes SQLModel definitions and [commits Alembic revisions](https://github.com/fastapi/full-stack-fastapi-template/blob/0.12.0/backend/README.md). The [prestart script](https://github.com/fastapi/full-stack-fastapi-template/blob/0.12.0/backend/scripts/prestart.sh) applies them before loading initial data.

The [Add Item form](https://raw.githubusercontent.com/fastapi/full-stack-fastapi-template/0.12.0/frontend/src/components/Items/AddItem.tsx) calls the typed client and invalidates the item list. The [create route](https://github.com/fastapi/full-stack-fastapi-template/blob/0.12.0/backend/app/api/routes/items.py) adds, commits, refreshes and returns the item. A separate GET reads it by UUID. The [browser test](https://raw.githubusercontent.com/fastapi/full-stack-fastapi-template/0.12.0/frontend/tests/items.spec.ts) checks that the title appears after submission. A fresh visit to the saved record would also exercise routing and the independent read.

## Rails

With Ruby and Rails installed, [`rails new store`](https://guides.rubyonrails.org/v8.1/getting_started.html) creates a project using SQLite by default. From `store/`, [`bin/rails generate scaffold post title:string body:text`](https://guides.rubyonrails.org/v8.1/command_line.html) generates a model, migration, routes, controller, views and tests. Run `bin/rails db:migrate`, then `bin/rails server` and visit `/posts`.

The [generated controller](https://github.com/rails/rails/blob/8-1-stable/railties/lib/rails/generators/rails/scaffold_controller/templates/controller.rb.tt) redirects a successful create to the saved post. The detail action looks it up using the ID in the URL. A failed validation redisplays the form. [Active Record wraps the save in a transaction](https://api.rubyonrails.org/v8.1/classes/ActiveRecord/Transactions/ClassMethods.html). The saved URL gives an FDE a way to check persistence independently of the original browser session.

## Implications for our platform

- **Initialization.** Take the registration step from Foundry. Registrar assigns a stable application ID, and the FDE can configure data access separately. Registration works before or after the application code exists.
- **Repository.** React is the frontend standard. The [existing products](https://github.com/jakegill-harmonyai/product-catalog) illustrate one way to organize source. FDEs choose the backend runtime and repository structure.
- **Transactions.** C3's preview illustrates why rendering a form alone proves little about storage. The FastAPI and Rails examples use different implementations to commit and retrieve a record. Use the same behavioral check across runtimes. Save a record, restart the application with its data retained and open the record by ID in a fresh browser.

The [registration and transaction plan](../development/application-registration.md) applies these lessons to Registrar and Analytics.
