---
name: application-development
description: Plan a customer application, adapt an existing product or register a fork.
---

1. Read the application's own instructions. Identify the customer task, the fact that must survive a restart and the acceptance test. Work in the application's checkout.
2. Follow [the customer repository guide](../../docs/development/customer-applications.md). Keep workflow validation, transaction migrations and publication specifications with the owner. Use synthetic data for tests.
3. Check [registration](../../modules/registrar/README.md). Preserve the instance ID on an upgrade. Start a fork with its own ID and independent Contract. Record the parent release for review.
4. For a hosted frontend, follow [Shell integration](../shell-integration/SKILL.md). For published data, follow [Ontology integration](../ontology-integration/SKILL.md).
5. Demonstrate a successful save and reopen, an invalid transition rejected by the API and the expected result after retry. Verify any downstream result through the consuming application's own Contract.
