---
name: shell-integration
description: Add a hosted route, build a web module or diagnose navigation and cleanup.
---

1. Read [the lifecycle interface](../../modules/shell/apps/sdk/index.ts) and [the inspection adapter](../../modules/shell/apps/web/examples/inspections/index.tsx). Use the supplied location, navigation, API base and abort signal. Set the dirty guard before leaving a draft.
2. Implement the mount and disposer in the application. Release subscriptions, portals, styles and the React root on exit. Keep the host independent of application code.
3. Verify the hosted release ID, version, page keys and assets against the [build guide](../../modules/shell/README.md#add-a-product). In a spoke, Shipyard supplies the workspace selection. The integration fixture only affects disposable tests.
4. Exercise a cold deep link, Back, dirty navigation, mount failure and switching applications. Run `make test-shell` for host changes and `make test-integration` for changes across core modules.
