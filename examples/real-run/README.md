# A run on a real model

The input is [`cart-discounts.md`](../cart-discounts.md), a made-up cart with quantities and discounts. The artifacts are exactly what the agents
returned: nothing was corrected by hand, so the weak places are here too. Start with `report.md`.

```bash
qa-agent-pipeline run examples/cart-discounts.md --provider claude
```

A model answers differently every time, so your run will not be word for word the same. The run was made with the default orchestrator (`code`).
The generated tests were not executed. For an offline run that is always the same see [`sample-run`](../sample-run/README.md).
