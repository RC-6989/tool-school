# Tool School

Tool School is a testing toolkit for developers building AI assistants that call APIs. It checks whether the assistant chose the right action, supplied the values the user requested and asked for clarification when information was missing.

[Try the call tester](https://rohitchavali.com/tool-school) · [Run locally](#quickstart) · [Test your model](#compare-two-sets-of-model-outputs) · [Add an API](docs/data.md#add-a-service)

[![Tool School flags a proposed $250 refund for an order where the customer requested $25.](docs/assets/call-tester.png)](https://rohitchavali.com/tool-school)

## How it works

A customer asks for a **$25 refund**. The assistant sends `issue_refund` with the correct order and payment method, but sets `amount_usd` to `250`. Both amounts are valid for this order. An integration test that only checks for a successful API response would miss the extra $225.

Tool School runs the call against a local simulation and compares it with a reviewed answer. The report identifies the field that differs and shows what the service would have returned. No money moves and no customer account is needed.

In the [browser demo](https://rohitchavali.com/tool-school), change `250` to `25` and select **Run test**. To try an assistant you already use, select **Copy prompt for a model**, send the prompt to the model, then paste its JSON response into the editor. Scoring runs in your browser.

## Quickstart

Use Python 3.9 or later and a POSIX shell. The demo needs only the Python standard library.

```sh
git clone https://github.com/RC-6989/tool-school.git
cd tool-school
sh scripts/demo.sh support
```

Open **`runs/support/fixture-heldout.html`** in a browser. The file works offline. **Compare runs** shows two responses to each of eight customer requests. **Scorecard** groups errors by cause. The directory also contains the raw JSON and a Markdown report.

The included [sample responses](samples/support/predictions.json) are scripted. Their scores illustrate the report. No model accuracy or fine-tuning improvement has been measured.

## Compare two sets of model outputs

Use the same requests to compare model versions, prompts or fine-tuning runs. After the quickstart, export the messages for each case. The export omits reference answers and mock results.

```sh
python3 -m tool_school --work runs/support export > runs/support/prompts.json
```

Collect both responses for each ID in `runs/support/responses.json`. Use `base` for the original system and `adapter` for the candidate. Store the raw text as strings so malformed output remains visible to the evaluator. This example shows one of the eight required entries.

```json
{
  "orders-6": {
    "base": "{\"tool\":\"issue_refund\",\"arguments\":{}}",
    "adapter": "{\"abstain\":\"clarify\"}"
  }
}
```

```sh
python3 -m tool_school --work runs/support evaluate --external --predictions runs/support/responses.json
python3 -m tool_school --work runs/support report --external --html
```

Open `runs/support/external-heldout.html`. The evaluator rejects missing, extra or duplicate IDs. It counts malformed answers as failures. Replay time measures local lookup, so record inference latency separately when collecting external outputs.

## Testing on an unfamiliar API

If training and test examples share the same endpoints, a model can reuse patterns it saw during training. Tool School keeps all functions from one service together. At test time the model receives the new service’s tool definitions and a user request.

| Dataset | Training | Validation | Final test |
| --- | --- | --- | --- |
| `sh scripts/demo.sh support` | Transit, cinema, weather, parcel (24) | Library (6) | Orders (8) |
| `sh scripts/demo.sh` | Transit, library, parcel (18) | Weather (6) | Cinema (6) |

The support demo adds the [orders API](samples/support/services/orders.json) to the five original services. Both datasets use synthetic requests and AI-reviewed answers. The samples are small enough to inspect individually. They cannot establish performance on production traffic or rule out prior exposure during pretraining.

### Build a dataset

Each [service file](services/cinema.json) describes its functions, allowed arguments, example requests and local responses. The [data guide](docs/data.md) explains how to add a service and record approvals. These commands reproduce the five-service cinema experiment.

```sh
python3 -m tool_school import services
python3 -m tool_school generate --seed 42
python3 -m tool_school inspect
python3 -m tool_school review samples/approvals.json
python3 -m tool_school split --seed 42
python3 -m tool_school check
python3 -m tool_school evaluate --fixture
python3 -m tool_school report --fixture --html
```

The default workspace is `runs/demo/`. Place `--work runs/my-experiment` before each subcommand to use another directory. Use a fresh workspace when changing services, seeds or training settings. The CLI verifies review receipts and the split manifest before training or evaluation.

### Fine-tune a model

The optional [training workflow](docs/model.md#running-a-real-experiment) uses Transformers and PEFT to train a LoRA adapter for Qwen2.5-0.5B-Instruct. It compares the same model with the adapter disabled and enabled, using identical prompts and decoding settings.

After preparing `runs/demo/` and following the [installation and model setup instructions](docs/model.md), run the following commands with the pinned checkpoint cached locally. The [configuration](configs/default.json) defaults to CPU and offline loading.

```sh
python3 -m tool_school train --config configs/default.json
python3 -m tool_school evaluate --split validation
python3 -m tool_school report --split validation
# Finalize the configuration before evaluating the test service.
python3 -m tool_school evaluate
python3 -m tool_school report --html
```

Keep the Git revision, environment, service snapshot, reviewed examples, manifest and adapter metadata with the results. The [model card](docs/model.md) covers memory requirements, hyperparameters and timing.

## Verify the evaluator

```sh
python3 -S -m unittest discover -s tests -v
python3 -m tool_school --work runs/support probe > runs/support/probe.json
```

The [argument-swap test](docs/probe.md) changes one field in each eligible call to another value the mock service accepts. In the original five-service dataset, all 20 altered calls executed and all 20 failed the task check. The support dataset includes six additional calls. The probe tests the scoring rules independently of any model.

See the [architecture and metric definitions](docs/architecture.md), [contribution guide](CONTRIBUTING.md) and [MIT license](LICENSE). The [Hugging Face Agents Course](https://huggingface.co/learn/agents-course/bonus-unit1/fine-tuning) provides background on fine-tuning for tool use.
